"""Time, in one place, so a test can move it forward by 20 minutes."""

import time
from datetime import UTC, datetime

_last_stamp = 0


def seconds():
    return time.time()


def now():
    """Whole seconds since 1970. Claims expire on this clock."""
    return int(seconds())


def iso(at=None):
    """A UTC time as text, like 2026-12-17T16:05:09.120Z. Sorts in time order."""
    moment = datetime.fromtimestamp(seconds() if at is None else at, UTC)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse(text):
    """The opposite of iso(), in seconds."""
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.timestamp()


def stamp():
    """Like iso() but to the microsecond, and always later than the stamp before it.

    Audit rows written together keep their order because of this.
    """
    global _last_stamp
    _last_stamp = max(int(seconds() * 1_000_000), _last_stamp + 1)
    moment = datetime.fromtimestamp(_last_stamp // 1_000_000, UTC)
    return f"{moment:%Y-%m-%dT%H:%M:%S}.{_last_stamp % 1_000_000:06d}Z"
