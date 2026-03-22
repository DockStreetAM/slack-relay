"""Tests for the event matcher and thread tracker."""

from slack_relay.config import Route, RouteCondition, WebhookTarget
from slack_relay.matcher import matches_route
from slack_relay.threads import ThreadTracker


def _route(condition_type: str, **kwargs) -> Route:
    return Route(
        name="test",
        description="test route",
        condition=RouteCondition(type=condition_type, **kwargs),
        webhook=WebhookTarget(url="https://example.com/hook"),
    )


class TestAppMention:
    def test_matches_app_mention(self):
        route = _route("app_mention")
        tracker = ThreadTracker()
        event = {"type": "app_mention", "text": "<@U123> hello", "channel": "C001", "ts": "1.0"}
        assert matches_route(event, "app_mention", route, tracker) is True

    def test_rejects_message(self):
        route = _route("app_mention")
        tracker = ThreadTracker()
        event = {"type": "message", "text": "hello", "channel": "C001"}
        assert matches_route(event, "message", route, tracker) is False


class TestBotThreadReply:
    def test_matches_reply_in_tracked_thread(self):
        tracker = ThreadTracker()
        tracker.track("C001", "1.0", "U_BOT")
        route = _route("bot_thread_reply", bot_user_ids=["U_BOT"])
        event = {"type": "message", "text": "follow up", "channel": "C001", "thread_ts": "1.0"}
        assert matches_route(event, "message", route, tracker) is True

    def test_rejects_untracked_thread(self):
        tracker = ThreadTracker()
        route = _route("bot_thread_reply", bot_user_ids=["U_BOT"])
        event = {"type": "message", "text": "hello", "channel": "C001", "thread_ts": "1.0"}
        assert matches_route(event, "message", route, tracker) is False

    def test_rejects_non_thread_message(self):
        tracker = ThreadTracker()
        tracker.track("C001", "1.0", "U_BOT")
        route = _route("bot_thread_reply", bot_user_ids=["U_BOT"])
        event = {"type": "message", "text": "not threaded", "channel": "C001"}
        assert matches_route(event, "message", route, tracker) is False

    def test_rejects_bot_message_in_thread(self):
        tracker = ThreadTracker()
        tracker.track("C001", "1.0", "U_BOT")
        route = _route("bot_thread_reply", bot_user_ids=["U_BOT"])
        event = {
            "type": "message",
            "subtype": "bot_message",
            "text": "bot reply",
            "channel": "C001",
            "thread_ts": "1.0",
        }
        assert matches_route(event, "message", route, tracker) is False

    def test_rejects_wrong_bot(self):
        tracker = ThreadTracker()
        tracker.track("C001", "1.0", "U_OTHER_BOT")
        route = _route("bot_thread_reply", bot_user_ids=["U_BOT"])
        event = {"type": "message", "text": "reply", "channel": "C001", "thread_ts": "1.0"}
        assert matches_route(event, "message", route, tracker) is False


class TestMessageContains:
    def test_matches_pattern(self):
        route = _route("message_contains", pattern=r"new client onboarding")
        tracker = ThreadTracker()
        event = {"type": "message", "text": "Starting new client onboarding for Smith family"}
        assert matches_route(event, "message", route, tracker) is True

    def test_rejects_no_match(self):
        route = _route("message_contains", pattern=r"new client onboarding")
        tracker = ThreadTracker()
        event = {"type": "message", "text": "Just a regular message"}
        assert matches_route(event, "message", route, tracker) is False

    def test_case_insensitive(self):
        route = _route("message_contains", pattern=r"URGENT")
        tracker = ThreadTracker()
        event = {"type": "message", "text": "this is urgent please help"}
        assert matches_route(event, "message", route, tracker) is True


class TestDisabledRoute:
    def test_disabled_route_never_matches(self):
        route = _route("app_mention")
        route.enabled = False
        tracker = ThreadTracker()
        event = {"type": "app_mention", "text": "<@U123> hello"}
        assert matches_route(event, "app_mention", route, tracker) is False


class TestThreadTracker:
    def test_track_and_check(self):
        tracker = ThreadTracker()
        tracker.track("C001", "1.0", "U_BOT")
        assert tracker.is_bot_thread("C001", "1.0") is True
        assert tracker.is_bot_thread("C001", "2.0") is False
        assert tracker.is_bot_thread("C002", "1.0") is False

    def test_capacity_eviction(self):
        from slack_relay import threads
        original = threads.MAX_THREADS
        threads.MAX_THREADS = 2
        try:
            tracker = ThreadTracker()
            tracker.track("C001", "1.0", "U_BOT")
            tracker.track("C001", "2.0", "U_BOT")
            tracker.track("C001", "3.0", "U_BOT")
            assert tracker.size == 2
            assert tracker.is_bot_thread("C001", "1.0") is False
            assert tracker.is_bot_thread("C001", "3.0") is True
        finally:
            threads.MAX_THREADS = original

    def test_multiple_bots_in_thread(self):
        tracker = ThreadTracker()
        tracker.track("C001", "1.0", "U_BOT1")
        tracker.track("C001", "1.0", "U_BOT2")
        assert tracker.is_bot_thread("C001", "1.0", ["U_BOT1"]) is True
        assert tracker.is_bot_thread("C001", "1.0", ["U_BOT2"]) is True
        assert tracker.is_bot_thread("C001", "1.0", ["U_BOT3"]) is False

    def test_size(self):
        tracker = ThreadTracker()
        assert tracker.size == 0
        tracker.track("C001", "1.0", "U_BOT")
        assert tracker.size == 1
        tracker.track("C001", "2.0", "U_BOT")
        assert tracker.size == 2
