"""Integration tests for the FastAPI app."""

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def routes_yaml(tmp_path: Path) -> Path:
    config = tmp_path / "routes.yaml"
    config.write_text("""
routes:
  - name: test-mentions
    description: test
    condition:
      type: app_mention
    webhook:
      url: https://example.com/hook

  - name: test-threads
    description: test
    condition:
      type: bot_thread_reply
      bot_user_ids:
        - U_BOT
    webhook:
      url: https://example.com/hook
""")
    return config


@pytest.fixture
def client(routes_yaml: Path, monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "")
    monkeypatch.setenv("RELAY_API_KEY", "")

    import slack_relay.main as main_mod
    from slack_relay.config import load_routes

    main_mod._routes = load_routes(routes_yaml)
    main_mod._tracker = main_mod.ThreadTracker()
    main_mod._stats = {
        "events_received": 0,
        "events_forwarded": 0,
        "events_dropped": 0,
    }

    return TestClient(main_mod.app)


class TestHealth:
    def test_health(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["service"] == "slack-relay"
        assert data["routes"] == 2


class TestSlackEvents:
    def test_url_verification(self, client):
        resp = client.post("/slack/events", json={
            "type": "url_verification",
            "challenge": "abc123",
        })
        assert resp.status_code == 200
        assert resp.json()["challenge"] == "abc123"

    @patch("slack_relay.forwarder.forward_event", new_callable=AsyncMock, return_value=True)
    def test_app_mention_forwarded(self, mock_forward, client):
        resp = client.post("/slack/events", json={
            "type": "event_callback",
            "event": {
                "type": "app_mention",
                "text": "<@U_BOT> hello",
                "channel": "C001",
                "ts": "1.0",
            },
        })
        assert resp.status_code == 200
        assert mock_forward.called

    @patch("slack_relay.forwarder.forward_event", new_callable=AsyncMock, return_value=True)
    def test_regular_message_dropped(self, mock_forward, client):
        resp = client.post("/slack/events", json={
            "type": "event_callback",
            "event": {
                "type": "message",
                "text": "just chatting",
                "channel": "C001",
                "ts": "2.0",
            },
        })
        assert resp.status_code == 200
        assert not mock_forward.called


class TestTrackThread:
    @patch("slack_relay.forwarder.forward_event", new_callable=AsyncMock, return_value=True)
    def test_track_then_reply_forwarded(self, mock_forward, client):
        resp = client.post("/track-thread", json={
            "channel_id": "C001",
            "thread_ts": "1.0",
            "bot_user_id": "U_BOT",
        })
        assert resp.status_code == 200

        resp = client.post("/slack/events", json={
            "type": "event_callback",
            "event": {
                "type": "message",
                "text": "follow up",
                "channel": "C001",
                "thread_ts": "1.0",
                "ts": "1.1",
            },
        })
        assert resp.status_code == 200
        assert mock_forward.called


class TestStats:
    def test_stats_endpoint(self, client):
        resp = client.get("/stats")
        assert resp.status_code == 200
        data = resp.json()
        assert "events_received" in data
        assert "routes" in data
