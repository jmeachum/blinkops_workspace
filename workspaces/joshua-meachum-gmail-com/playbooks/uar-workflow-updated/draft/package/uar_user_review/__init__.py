"""Run Python entry points for the per-user UAR run ("UAR Workflow - Updated").

The logic lives in the ``uar_review`` lib; these functions only take values from Blink's ``context`` and the
outputs of earlier steps, call the lib, print the result as JSON (the step's output) and return it.

Workflow inputs used: ``campaign_key``, ``identity_key``, ``review_window_hours`` (default 160).
"""

from __future__ import annotations

import json
from typing import Any

from uar_review import review as rv
from uar_review.util import get, plain

DEFAULT_WINDOW_HOURS = 160


def rows(output: Any) -> list[dict]:
    """Records from a Tables step output: a list, or a dict holding one under results/records/data."""
    v = plain(output)
    if isinstance(v, dict):
        for k in ("results", "records", "data", "items"):
            if isinstance(v.get(k), list):
                return v[k]
        return [v] if v else []
    return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []


def _emit(result: dict) -> dict:
    print(json.dumps(result))
    return result


def _review_key(context) -> str:
    ck, ik = get(context.inputs, "campaign_key", ""), get(context.inputs, "identity_key", "")
    if not ck or not ik:
        raise ValueError("inputs campaign_key and identity_key are required")
    return f"{ck}|{str(ik).lower()}"


def start(context, review_rows: Any, item_rows: Any) -> dict:
    """Which stage this review is in, and the form to send for it."""
    review_key = _review_key(context)
    items = [i for i in rows(item_rows) if i.get("review_key", review_key) == review_key]
    review = next((r for r in rows(review_rows) if r.get("review_key") == review_key), {"review_key": review_key})
    stage = rv.next_stage(items) if items else "complete"
    campaign_key, _, identity_key = review_key.partition("|")
    manager_key = review.get("manager_key") or next((i.get("manager_key") for i in items if i.get("manager_key")), "")
    if stage == "user":
        form = rv.user_form(items, identity_key, campaign_key)
    elif stage == "manager":
        form = rv.manager_form(items, identity_key, campaign_key)
    else:
        form = {"form": {}, "field_map": {}, "count": 0, "header": "", "description": ""}
    return _emit({"review_key": review_key, "stage": stage, "user_email": identity_key,
                  "manager_email": manager_key, "review": review, "items": items, **form})


def form_sent(context, review: Any, stage: str) -> dict:
    """Review row update when a form goes out (status, expiry, attempts)."""
    hours = float(get(context.inputs, "review_window_hours", DEFAULT_WINDOW_HOURS) or DEFAULT_WINDOW_HOURS)
    execution_id = str(get(context.metadata, "execution_id", ""))
    return _emit(rv.form_sent(plain(review), stage, window_hours=hours, execution_id=execution_id))


def after_user(context, items: Any, response: Any, field_map: Any, timed_out: Any = False) -> dict:
    return _emit(rv.apply_user_review(rows(items), response, plain(field_map), _review_key(context),
                                      timed_out=_truthy(timed_out)))


def after_manager(context, items: Any, response: Any, field_map: Any, timed_out: Any = False,
                  attempt: Any = 1) -> dict:
    return _emit(rv.apply_manager_review(rows(items), response, plain(field_map), _review_key(context),
                                         timed_out=_truthy(timed_out), attempt=int(attempt or 1)))


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes", "timeout", "timed_out")
