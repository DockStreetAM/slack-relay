"""In-memory thread tracker with capacity-based eviction.

Tracks which Slack threads have bot participation so we can route
thread replies without fetching thread history from Slack on every message.

Thread tracking is populated two ways:
1. Inbound: when an app_mention event is received, the thread is recorded
2. Outbound: external services can POST /track-thread to register
   threads where a bot posted proactively
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Max tracked threads (memory bound — each entry is ~200 bytes)
MAX_THREADS = 10_000


@dataclass
class ThreadEntry:
    channel_id: str
    thread_ts: str
    bot_user_ids: set[str]
    last_activity: float = field(default_factory=time.time)


class ThreadTracker:
    """Track bot-active threads. Evicts oldest when capacity exceeded."""

    def __init__(self) -> None:
        self._threads: dict[str, ThreadEntry] = {}

    def _key(self, channel_id: str, thread_ts: str) -> str:
        return f"{channel_id}:{thread_ts}"

    def track(self, channel_id: str, thread_ts: str, bot_user_id: str) -> None:
        """Record that a bot is active in a thread."""
        key = self._key(channel_id, thread_ts)
        if key in self._threads:
            entry = self._threads[key]
            entry.bot_user_ids.add(bot_user_id)
            entry.last_activity = time.time()
        else:
            self._threads[key] = ThreadEntry(
                channel_id=channel_id,
                thread_ts=thread_ts,
                bot_user_ids={bot_user_id},
            )

        if len(self._threads) > MAX_THREADS:
            self._evict()

    def is_bot_thread(self, channel_id: str, thread_ts: str, bot_user_ids: list[str] | None = None) -> bool:
        """Check if a thread has bot participation.

        If bot_user_ids is provided, checks if ANY of those specific bots
        are in the thread. Otherwise checks for any bot.
        """
        key = self._key(channel_id, thread_ts)
        entry = self._threads.get(key)
        if entry is None:
            return False

        if bot_user_ids:
            return bool(entry.bot_user_ids & set(bot_user_ids))
        return True

    def _evict(self) -> None:
        """Remove oldest entries until at capacity."""
        by_age = sorted(self._threads.items(), key=lambda kv: kv[1].last_activity)
        to_remove = len(self._threads) - MAX_THREADS
        for k, _ in by_age[:to_remove]:
            del self._threads[k]
        logger.info("Evicted %d threads — %d remaining", to_remove, len(self._threads))

    @property
    def size(self) -> int:
        return len(self._threads)
