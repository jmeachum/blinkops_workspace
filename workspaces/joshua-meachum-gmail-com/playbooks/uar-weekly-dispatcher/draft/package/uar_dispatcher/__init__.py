"""Run Python entry points for "UAR Weekly Dispatcher". Logic is in the ``uar_review`` lib.

``refresh`` output for the workflow:
- ``by_table``: {table: [batch, ...]}, each batch at most 1,000 records, for one bulk-upsert loop per table.
- ``open_sql`` / ``reviews_sql``: Get Records (SQL Query) for this campaign's open items and review rows.
"""

from __future__ import annotations

import json
from typing import Any

from uar_review import review, schema, transform
from uar_review.util import chunks, get, iso, quarter_key, rows


def _emit(result: Any) -> Any:
    print(json.dumps(result))
    return result


def sql_text(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def campaign_key(context) -> str:
    """The input override, else the quarter of the run's start time."""
    return str(get(context.inputs, "campaign_key", "") or "").strip() or quarter_key(
        iso(get(context.metadata, "start_time")))


def refresh(context, collected: Any) -> dict:
    """Records for the five UAR tables, batched per table, and the SQL for the selection step."""
    key = campaign_key(context)
    out = transform.build(collected, key, get(context.metadata, "start_time"))
    ck = sql_text(key)
    return _emit({
        "campaign_key": key,
        "summary": out["summary"],
        "by_table": {t: chunks(out["tables"][t]) for t in schema.WRITE_ORDER},
        "open_sql": ("SELECT DISTINCT review_key FROM uar_review_items "
                     f"WHERE campaign_key = {ck} AND final_decision = 'Pending'"),
        "reviews_sql": ("SELECT review_key, status, form_expires_at FROM uar_reviews "
                        f"WHERE campaign_key = {ck}"),
    })


def select(context, open_rows: Any, review_rows: Any) -> dict:
    """Reviews to start this week: open items, minus reviews whose form is still waiting for an answer."""
    selected = review.select_reviews(rows(open_rows), rows(review_rows), get(context.metadata, "start_time"))
    return _emit({"campaign_key": campaign_key(context), "count": len(selected), "reviews": selected})
