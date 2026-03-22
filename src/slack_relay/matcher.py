"""Event matching engine.

Given a Slack event and a route, determines whether the route matches.
Each route condition type maps to a matcher function.
"""

from __future__ import annotations

import logging
from typing import Any

from .config import Route, RouteCondition
from .threads import ThreadTracker

logger = logging.getLogger(__name__)


def matches_route(
    event: dict[str, Any],
    event_type: str,
    route: Route,
    tracker: ThreadTracker,
) -> bool:
    """Check if a Slack event matches a route's condition."""
    if not route.enabled:
        return False

    condition = route.condition

    if condition.type == "app_mention":
        return event_type == "app_mention"

    if condition.type == "bot_thread_reply":
        return _match_bot_thread_reply(event, event_type, condition, tracker)

    if condition.type == "message_contains":
        return _match_message_contains(event, event_type, condition)

    if condition.type == "block_action":
        return event_type == "block_action"

    if condition.type == "any_message":
        return event_type == "message"

    logger.warning("Unknown condition type: %s", condition.type)
    return False


def _match_bot_thread_reply(
    event: dict[str, Any],
    event_type: str,
    condition: RouteCondition,
    tracker: ThreadTracker,
) -> bool:
    """Match messages that are replies in bot-active threads.

    Excludes bot messages (subtype == "bot_message") to avoid loops.
    """
    if event_type != "message":
        return False

    thread_ts = event.get("thread_ts")
    if not thread_ts:
        return False

    if event.get("subtype") == "bot_message" or event.get("bot_id"):
        return False

    channel = event.get("channel", "")
    return tracker.is_bot_thread(channel, thread_ts, condition.bot_user_ids or None)


def _match_message_contains(
    event: dict[str, Any],
    event_type: str,
    condition: RouteCondition,
) -> bool:
    """Match messages where text matches a regex pattern."""
    if event_type != "message":
        return False
    text = event.get("text", "")
    pattern = condition.compiled_pattern
    if pattern is None:
        return False
    return bool(pattern.search(text))
