"""Webhook forwarder — async HTTP POST to target webhooks.

Fire-and-forget with logging. Failures never block event processing.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import WebhookTarget

logger = logging.getLogger(__name__)

_client: httpx.AsyncClient | None = None


async def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=10.0)
    return _client


async def forward_event(
    target: WebhookTarget,
    payload: dict[str, Any],
    route_name: str,
) -> bool:
    """Forward a Slack event payload to a webhook. Returns True on success."""
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if target.secret:
        headers["X-Webhook-Secret"] = target.secret

    client = await _get_client()
    try:
        resp = await client.post(target.url, json=payload, headers=headers)
        if resp.status_code < 400:
            logger.info("Forwarded to %s (route=%s, status=%d)", target.url, route_name, resp.status_code)
            return True
        logger.warning("Webhook %s returned %d (route=%s)", target.url, resp.status_code, route_name)
        return False
    except httpx.HTTPError as e:
        logger.warning("Webhook %s failed (route=%s): %s", target.url, route_name, e)
        return False


async def close() -> None:
    """Shut down the shared HTTP client."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
