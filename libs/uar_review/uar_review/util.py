"""Small helpers shared by the transform and the review logic."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any


def plain(v: Any) -> Any:
    """A Blink context value (or the test Namespace) as plain dicts and lists; a JSON string is parsed."""
    if isinstance(v, str):
        s = v.strip()
        if s[:1] in ("{", "["):
            try:
                return plain(json.loads(s))
            except ValueError:
                return v
        return v
    if v is None or isinstance(v, (int, float, bool)):
        return v
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    return {k: plain(v[k]) for k in v}


def rows(output: Any) -> list[dict]:
    """Records from a Tables step output: a list, or a dict holding one under results/records/data/items."""
    v = plain(output)
    if isinstance(v, dict):
        for k in ("results", "records", "data", "items"):
            if isinstance(v.get(k), list):
                return [r for r in v[k] if isinstance(r, dict)]
        return [v] if v else []
    return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []


def get(ns: Any, name: str, default: Any = None) -> Any:
    """ns[name] for a dict, a Blink context object or a Namespace; default when missing."""
    try:
        val = ns[name]
    except (KeyError, TypeError, AttributeError, IndexError):
        return default
    return default if val is None else val


def iso(ts: Any = None) -> str:
    """ISO 8601 UTC time from epoch seconds or ms, an ISO string, a datetime, or now."""
    if ts is None or ts == "":
        return datetime.now(UTC).isoformat()
    if isinstance(ts, datetime):
        return (ts if ts.tzinfo else ts.replace(tzinfo=UTC)).astimezone(UTC).isoformat()
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts, UTC).isoformat()
    return str(ts)


def parse_time(ts: Any) -> datetime | None:
    if not ts:
        return None
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts, UTC)
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def add_hours(ts: str, hours: float) -> str:
    return ((parse_time(ts) or datetime.now(UTC)) + timedelta(hours=hours)).isoformat()


def quarter_key(ts: Any = None) -> str:
    """Campaign key for the quarter of a time: 2026-12-10 -> "2026-Q4"."""
    dt = parse_time(iso(ts)) or datetime.now(UTC)
    return f"{dt.year}-Q{(dt.month - 1) // 3 + 1}"


def quarter_start(campaign_key: str, fallback: str) -> str:
    """First instant of the quarter a "YYYY-Qn" key names; fallback for any other key."""
    m = re.fullmatch(r"(\d{4})-Q([1-4])", campaign_key or "")
    if not m:
        return fallback
    return datetime(int(m.group(1)), 3 * int(m.group(2)) - 2, 1, tzinfo=UTC).isoformat()


def chunks(items: list, size: int = 1000) -> list[list]:
    """Blink bulk table actions take at most 1,000 records per call."""
    return [items[i:i + size] for i in range(0, len(items), size)]
