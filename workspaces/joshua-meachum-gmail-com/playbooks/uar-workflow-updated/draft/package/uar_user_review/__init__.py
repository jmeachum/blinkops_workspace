"""Run Python entry points for the per-user UAR run ("UAR Workflow - Updated").

The logic lives in the ``uar_review`` lib; these functions only take values from Blink's ``context`` and the
outputs of earlier steps, call the lib, print the result as JSON (the step's output) and return it.

Outputs meant for Blink actions:
- ``*_sql``: queries for Get Records (SQL Query); values are quoted here, never in the YAML.
- ``form_json``: the "New Web Form from JSON" schema as a string (``web_form_inputs``).
- ``table_html``: the numbered permission details for the email body (the form labels are short ``#n`` labels).
- ``records`` / ``review_records`` / ``updates``: lists for Create or Update Records (In Bulk).

Workflow inputs used: ``campaign_key``, ``identity_key``, ``review_window_hours`` (default 160), and the
optional ``user_override_email`` / ``manager_override_email`` (send the forms to someone else).
"""

from __future__ import annotations

import json
from typing import Any

from uar_review import review as rv
from uar_review.util import get, plain, rows

__all__ = ["after_manager", "after_user", "form_sent", "manager_form", "queries", "recipients", "rows", "sql_text",
           "start", "summary"]

DEFAULT_WINDOW_HOURS = 160
MANAGER_ATTEMPTS = 3  # a Keep without justification is asked again, at most this many forms per run


def _emit(result: dict) -> dict:
    print(json.dumps(result))
    return result


def sql_text(value: Any) -> str:
    """A SQL string literal: single quotes doubled."""
    return "'" + str(value).replace("'", "''") + "'"


def _review_key(context) -> str:
    ck, ik = get(context.inputs, "campaign_key", ""), get(context.inputs, "identity_key", "")
    if not ck or not ik:
        raise ValueError("inputs campaign_key and identity_key are required")
    return f"{str(ck).strip()}|{str(ik).strip().lower()}"


def queries(context) -> dict:
    """SQL for this person's review row and review items."""
    rk = sql_text(_review_key(context))
    return _emit({"review_key": _review_key(context),
                  "review_sql": f"SELECT * FROM uar_reviews WHERE review_key = {rk}",
                  "items_sql": f"SELECT * FROM uar_review_items WHERE review_key = {rk}"})


def _with_json(form: dict) -> dict:
    return {**form, "form_json": json.dumps(form["form"])}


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
        form = {"form": {}, "field_map": {}, "count": 0, "header": "", "description": "", "table_html": ""}
    user_email, manager_email = recipients(context, identity_key, manager_key)
    return _emit({"review_key": review_key, "stage": stage, "user_email": user_email,
                  "manager_email": manager_email, "review": review, "items": items,
                  "manager_attempts": list(range(1, MANAGER_ATTEMPTS + 1)), **_with_json(form)})


def recipients(context, user_email: str, manager_email: str) -> tuple[str, str]:
    """Who gets the forms: the optional user_override_email / manager_override_email inputs win when set.
    Records stay keyed by identity_key; only the email recipients change."""
    def pick(name: str, default: str) -> str:
        return str(get(context.inputs, name, "") or "").strip() or default
    return pick("user_override_email", user_email), pick("manager_override_email", manager_email)


def manager_form(context, items: Any) -> dict:
    """The manager form for the items as they stand now (used again when a justification is missing)."""
    campaign_key, _, identity_key = _review_key(context).partition("|")
    return _emit(_with_json(rv.manager_form(rows(items), identity_key, campaign_key)))


def form_sent(context, review: Any, stage: str, attempt: Any = 1) -> dict:
    """Review row update when a form goes out (status, expiry, attempts), as ``records`` for a bulk upsert.
    ``review`` is the row read at the start of the stage; ``attempt`` is the form's number in this run (the
    manager loop item), so a form sent again counts as another attempt."""
    hours = float(get(context.inputs, "review_window_hours", DEFAULT_WINDOW_HOURS) or DEFAULT_WINDOW_HOURS)
    execution_id = str(get(context.metadata, "execution_id", ""))
    row = rv.form_sent(plain(review) or {"review_key": _review_key(context)}, stage, window_hours=hours,
                       execution_id=execution_id, attempt=int(attempt or 1))
    return _emit({**row, "records": [row]})


def after_user(context, items: Any, response: Any, field_map: Any, timed_out: Any = False) -> dict:
    """An empty or missing response (the form timed out) records No Response."""
    out = rv.apply_user_review(rows(items), response, plain(field_map), _review_key(context),
                               timed_out=_truthy(timed_out))
    return _emit({**out, "review_records": [out["review"]], "has_updates": bool(out["updates"])})


def after_manager(context, items: Any, response: Any, field_map: Any, timed_out: Any = False,
                  attempt: Any = 1) -> dict:
    out = rv.apply_manager_review(rows(items), response, plain(field_map), _review_key(context),
                                  timed_out=_truthy(timed_out), attempt=int(attempt or 1),
                                  max_attempts=MANAGER_ATTEMPTS)
    return _emit({**out, "review_records": [out["review"]], "has_updates": bool(out["updates"])})


def summary(context, review_rows: Any, item_rows: Any) -> dict:
    """End-of-run summary from the review row and items read again after both stages; ``text`` is printed."""
    review_key = _review_key(context)
    items = [i for i in rows(item_rows) if i.get("review_key", review_key) == review_key]
    review = next((r for r in rows(review_rows) if r.get("review_key") == review_key), {"review_key": review_key})
    return _emit(rv.review_summary(review, items))


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes", "timeout", "timed_out")
