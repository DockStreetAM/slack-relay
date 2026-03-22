"""Slack Event Relay — receives Slack events, forwards matching ones to webhooks.

Sits between the Slack Events API and your webhook consumers (n8n, Zapier, etc.).
Slack sends ALL events here. Only events matching routes in routes.yaml are forwarded.

Endpoints:
    POST /slack/events         — Slack Events API (app_mention, message.channels, etc.)
    POST /slack/interactivity  — Slack interactive payloads (block_action buttons)
    POST /track-thread         — Register a bot-active thread externally
    GET  /health               — Health check
    GET  /stats                — Routing statistics
    POST /reload               — Hot-reload routes.yaml

Environment variables:
    ROUTES_PATH            — Path to routes.yaml (default: routes.yaml)
    SLACK_SIGNING_SECRET   — Slack app signing secret for request verification
    RELAY_API_KEY          — API key for /track-thread and /reload endpoints
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, Request, Response
from pydantic import BaseModel

from . import forwarder
from .config import Route, load_routes
from .matcher import matches_route
from .threads import ThreadTracker

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

# --- State ---
_routes: list[Route] = []
_tracker = ThreadTracker()
_stats: dict[str, int] = {
    "events_received": 0,
    "events_forwarded": 0,
    "events_dropped": 0,
}


def _signing_secret() -> str:
    return os.environ.get("SLACK_SIGNING_SECRET", "")


def _api_key() -> str:
    return os.environ.get("RELAY_API_KEY", "")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _routes
    _routes = load_routes()
    logger.info("Slack relay started with %d routes", len(_routes))
    yield
    await forwarder.close()


app = FastAPI(title="Slack Relay", lifespan=lifespan)


# --- Slack signature verification ---

def _verify_slack_signature(body: bytes, timestamp: str, signature: str) -> bool:
    """Verify Slack request signature (v0 HMAC-SHA256)."""
    secret = _signing_secret()
    if not secret:
        logger.warning("SLACK_SIGNING_SECRET not set — skipping verification")
        return True

    try:
        if abs(time.time() - float(timestamp)) > 300:
            return False
    except (ValueError, TypeError):
        return False

    sig_basestring = f"v0:{timestamp}:{body.decode('utf-8')}"
    my_sig = "v0=" + hmac.new(
        secret.encode(),
        sig_basestring.encode(),
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(my_sig, signature)


# --- Endpoints ---

@app.post("/slack/events")
async def slack_events(
    request: Request,
    x_slack_request_timestamp: str = Header("", alias="X-Slack-Request-Timestamp"),
    x_slack_signature: str = Header("", alias="X-Slack-Signature"),
):
    """Receive Slack Events API callbacks."""
    body = await request.body()

    if not _verify_slack_signature(body, x_slack_request_timestamp, x_slack_signature):
        return Response(status_code=401, content="Invalid signature")

    payload = await request.json()

    # Slack URL verification challenge
    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge", "")}

    if payload.get("type") == "event_callback":
        event = payload.get("event", {})
        event_type = event.get("type", "")

        _stats["events_received"] += 1

        # Auto-track threads from app_mention events
        if event_type == "app_mention":
            _track_mention_thread(event)

        matched = await _process_event(event, event_type, payload)
        if not matched:
            _stats["events_dropped"] += 1
            logger.debug("Dropped %s event (no route matched)", event_type)

    return Response(status_code=200)


@app.post("/slack/interactivity")
async def slack_interactivity(request: Request):
    """Receive Slack interactive payloads (block_action, etc.)."""
    form = await request.form()
    payload_str = form.get("payload", "{}")
    payload = json.loads(payload_str) if isinstance(payload_str, str) else {}

    event_type = payload.get("type", "")
    _stats["events_received"] += 1

    await _process_event(payload, event_type, payload)

    return Response(status_code=200)


class TrackThreadRequest(BaseModel):
    channel_id: str
    thread_ts: str
    bot_user_id: str


@app.post("/track-thread")
async def track_thread(req: TrackThreadRequest, x_api_key: str = Header("", alias="X-API-Key")):
    """Register a bot-active thread (called by external services after proactive posts)."""
    key = _api_key()
    if key and x_api_key != key:
        return Response(status_code=401, content="Invalid API key")

    _tracker.track(req.channel_id, req.thread_ts, req.bot_user_id)
    logger.info("Tracked thread %s:%s for bot %s", req.channel_id, req.thread_ts, req.bot_user_id)
    return {"ok": True}


@app.get("/health")
async def health():
    return {
        "service": "slack-relay",
        "routes": len(_routes),
        "tracked_threads": _tracker.size,
    }


@app.get("/stats")
async def stats():
    return {
        **_stats,
        "routes": [
            {"name": r.name, "enabled": r.enabled, "type": r.condition.type}
            for r in _routes
        ],
        "tracked_threads": _tracker.size,
    }


@app.post("/reload")
async def reload_routes(x_api_key: str = Header("", alias="X-API-Key")):
    """Hot-reload routes.yaml without restart."""
    key = _api_key()
    if key and x_api_key != key:
        return Response(status_code=401, content="Invalid API key")

    global _routes
    _routes = load_routes()
    return {"ok": True, "routes": len(_routes)}


# --- Internal ---

def _track_mention_thread(event: dict[str, Any]) -> None:
    """When a bot is @mentioned, track the thread for future replies."""
    channel = event.get("channel", "")
    thread_ts = event.get("thread_ts") or event.get("ts", "")
    if channel and thread_ts:
        mentions = re.findall(r"<@(U[A-Z0-9]+)>", event.get("text", ""))
        for uid in mentions:
            _tracker.track(channel, thread_ts, uid)


async def _process_event(
    event: dict[str, Any],
    event_type: str,
    full_payload: dict[str, Any],
) -> bool:
    """Check all routes, forward to matching webhooks. Returns True if any matched."""
    tasks = []
    for route in _routes:
        if matches_route(event, event_type, route, _tracker):
            tasks.append(forwarder.forward_event(route.webhook, full_payload, route.name))

    if not tasks:
        return False

    results = await asyncio.gather(*tasks, return_exceptions=True)
    forwarded = sum(1 for r in results if r is True)
    _stats["events_forwarded"] += forwarded
    return True
