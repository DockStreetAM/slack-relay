"""Route configuration loader.

Routes are defined in a YAML file (default: routes.yaml).
Each route specifies a condition to match against incoming Slack events
and a webhook URL to forward matching events to.

Condition types:
  - app_mention:        Slack app_mention event
  - bot_thread_reply:   Message in a thread where a tracked bot has posted
                        Requires: bot_user_ids (list of Slack user IDs)
  - message_contains:   Message text matches a regex pattern
                        Requires: pattern (regex string, case-insensitive)
  - block_action:       Slack interactive block_action payload
  - any_message:        All channel messages (use sparingly)
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

ROUTES_PATH = Path(os.environ.get("ROUTES_PATH", "routes.yaml"))


@dataclass
class WebhookTarget:
    url: str
    secret_env: str = ""  # env var name containing the secret header value

    @property
    def secret(self) -> str:
        if self.secret_env:
            return os.environ.get(self.secret_env, "")
        return ""


@dataclass
class RouteCondition:
    type: str
    bot_user_ids: list[str] = field(default_factory=list)
    pattern: str = ""
    _compiled_re: re.Pattern | None = field(default=None, repr=False)

    @property
    def compiled_pattern(self) -> re.Pattern | None:
        if self.pattern and self._compiled_re is None:
            self._compiled_re = re.compile(self.pattern, re.IGNORECASE)
        return self._compiled_re


@dataclass
class Route:
    name: str
    description: str
    condition: RouteCondition
    webhook: WebhookTarget
    enabled: bool = True


def load_routes(path: Path | None = None) -> list[Route]:
    """Load routes from YAML config file."""
    path = path or ROUTES_PATH
    if not path.exists():
        logger.warning("Routes config not found at %s — no routes loaded", path)
        return []

    with open(path) as f:
        data = yaml.safe_load(f)

    routes: list[Route] = []
    for entry in data.get("routes", []):
        cond_data = entry.get("condition", {})
        condition = RouteCondition(
            type=cond_data.get("type", ""),
            bot_user_ids=cond_data.get("bot_user_ids", []),
            pattern=cond_data.get("pattern", ""),
        )
        webhook_data = entry.get("webhook", {})
        webhook = WebhookTarget(
            url=webhook_data.get("url", ""),
            secret_env=webhook_data.get("secret_env", ""),
        )
        route = Route(
            name=entry.get("name", "unnamed"),
            description=entry.get("description", ""),
            condition=condition,
            webhook=webhook,
            enabled=entry.get("enabled", True),
        )
        routes.append(route)

    logger.info("Loaded %d routes from %s", len(routes), path)
    return routes
