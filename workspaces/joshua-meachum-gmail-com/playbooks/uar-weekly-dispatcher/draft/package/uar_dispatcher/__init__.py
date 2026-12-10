"""Run Python entry points for "UAR Weekly Dispatcher". Logic is in the ``uar_review`` lib."""

from __future__ import annotations

import json
from typing import Any

from uar_review import review, transform
from uar_review.util import get, iso, quarter_key, rows


def _emit(result: Any) -> Any:
    print(json.dumps(result))
    return result


def campaign_key(context) -> str:
    """The input override, else the quarter of the run's start time."""
    return str(get(context.inputs, "campaign_key", "") or "").strip() or quarter_key(
        iso(get(context.metadata, "start_time")))


def refresh(context, collected: Any) -> dict:
    """Records for the five UAR tables and their upsert batches (at most 1,000 records each)."""
    return _emit(transform.build(collected, campaign_key(context), get(context.metadata, "start_time")))


def select(context, open_rows: Any, review_rows: Any) -> dict:
    """Reviews to start this week: open items, minus reviews whose form is still waiting for an answer."""
    selected = review.select_reviews(rows(open_rows), rows(review_rows), get(context.metadata, "start_time"))
    return _emit({"campaign_key": campaign_key(context), "count": len(selected), "reviews": selected})
