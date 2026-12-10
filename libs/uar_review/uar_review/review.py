"""One person's review: which stage it is in, the web forms, and what an answer (or a timeout) changes.

Stages, driven by the person's items in ``uar_review_items``:
- ``user``:     some item has ``user_decision`` Pending or No Response -> the user form lists those items.
- ``manager``:  some over-privileged item the user kept is not decided by the manager -> the manager form.
- ``complete``: nothing left to ask.

A form that times out records ``No Response`` and the run stops; the weekly dispatcher starts it again.
The manager is asked only about over-privileged items the user kept, and must justify each one they keep;
a Keep without a justification is sent back (up to ``max_attempts`` times in one run).

Forms use the JSON schema of Blink's "New Web Form from JSON" action. Field keys are ``p001``/``m001``; the
``field_map`` returned with each form maps them back to ``item_key``.
"""

from __future__ import annotations

from html import escape
from typing import Any

from .util import add_hours, iso, parse_time, plain

OPEN = ("Pending", "No Response")
CHOICES = ("Keep", "Revoke")
_RISK_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
_KEEP_BY_DEFAULT = ("MEDIUM", "LOW")


def default_decision(item: dict) -> str:
    """The choice a form is prefilled with: Keep for MEDIUM or LOW risk, Revoke for anything higher (HIGH,
    over-privileged, or no risk level). The reviewer can still change it."""
    keep = not item.get("over_privileged") and str(item.get("risk_level") or "").upper() in _KEEP_BY_DEFAULT
    return "Keep" if keep else "Revoke"


def user_open(items: list[dict]) -> list[dict]:
    return [i for i in items if (i.get("user_decision") or "Pending") in OPEN]


def manager_open(items: list[dict]) -> list[dict]:
    return [i for i in items
            if i.get("manager_review_required") and (i.get("manager_decision") or "Pending") in OPEN]


def items_open(items: list[dict]) -> int:
    return sum((i.get("final_decision") or "Pending") == "Pending" for i in items)


def next_stage(items: list[dict]) -> str:
    if user_open(items):
        return "user"
    if manager_open(items):
        return "manager"
    return "complete"


def _sorted(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda i: (not i.get("over_privileged"), _RISK_ORDER.get(i.get("risk_level"), 3),
                                        i.get("system", ""), i.get("permission_name", "")))


def item_label(i: dict, n: int | None = None) -> str:
    """Short form label: ``#3 ⚠ HIGH · AWS · AmazonEC2FullAccess``. The details go in ``details_html``."""
    parts = [f"#{n}" if n is not None else "", "⚠" if i.get("over_privileged") else "",
             " · ".join(str(x) for x in (i.get("risk_level"), i.get("system"), i.get("permission_name")) if x)]
    return " ".join(p for p in parts if p)


_CELL = "border:1px solid #d0d7de;padding:6px 8px;text-align:left;vertical-align:top"


def details_html(numbered: list[tuple[int, dict]], reason: bool = False) -> str:
    """The numbered permissions as an HTML table for the email, matching the ``#n`` form labels.
    ``reason`` adds the over-privileged reason column (manager email)."""
    cols = ["#", "Risk", "System", "Permission", "Scope", "Type", "Granted via"] + (["Why flagged"] if reason else [])
    head = "".join(f'<th style="{_CELL};background:#f6f8fa">{c}</th>' for c in cols)
    body = []
    for n, i in numbered:
        cells = [f"{n}{' ⚠' if i.get('over_privileged') else ''}", i.get("risk_level"), i.get("system"),
                 i.get("permission_name"), i.get("scope"), i.get("permission_type"), i.get("granted_via")]
        if reason:
            cells.append(i.get("over_privileged_reason"))
        body.append("<tr>" + "".join(f'<td style="{_CELL}">{escape(str(c or ""))}</td>' for c in cells) + "</tr>")
    return (f'<table style="border-collapse:collapse;font-size:13px"><thead><tr>{head}</tr></thead>'
            f"<tbody>{''.join(body)}</tbody></table>")


def _field(display_name: str, ftype: str, index: int, required: bool, options: list[str] | None = None,
           placeholder: str = "", default: str = "") -> dict:
    return {
        "required": required,
        "type": ftype,
        "default": default,
        "placeholder": placeholder,
        "options": options or [],
        "display_name": display_name,
        "options_type": "static" if options else "",
        "allow_free_text": False,
        "free_text_regex": "",
        "index": index,
        "filtering_field": "",
        "enforce_connection_types": None,
    }


def user_form(items: list[dict], user_name: str = "", campaign_key: str = "") -> dict:
    """A required Keep/Revoke field for every open item, over-privileged and riskiest first."""
    form, field_map, numbered = {}, {}, []
    for n, it in enumerate(_sorted(user_open(items)), 1):
        key = f"p{n:03d}"
        form[key] = _field(item_label(it, n), "single-select", n, True, list(CHOICES),
                           placeholder="Keep or Revoke", default=default_decision(it))
        field_map[key] = it["item_key"]
        numbered.append((n, it))
    flagged = sum(1 for it in user_open(items) if it.get("over_privileged"))
    return {
        "form": form,
        "field_map": field_map,
        "count": len(field_map),
        "header": f"Access review {campaign_key}: {user_name}".strip(),
        "description": (f"Decide for each permission whether you still need it. {flagged} marked ⚠ are flagged "
                        "as over-privileged: if you keep them, your manager reviews them. Each answer is "
                        "prefilled (Revoke for HIGH risk, Keep for MEDIUM or LOW): check and change them."),
        "table_html": details_html(numbered),
    }


def manager_form(items: list[dict], user_name: str = "", campaign_key: str = "") -> dict:
    """For each over-privileged item the user kept: Keep/Revoke plus a justification (needed to keep)."""
    form, field_map, numbered = {}, {}, []
    for n, it in enumerate(_sorted(manager_open(items)), 1):
        key = f"m{n:03d}"
        form[key] = _field(item_label(it, n), "single-select", 2 * n - 1, True, list(CHOICES),
                           placeholder="Keep or Revoke", default=default_decision(it))
        form[f"{key}_justification"] = _field(f"#{n} justification (required to keep)", "text", 2 * n, False,
                                              placeholder=it.get("over_privileged_reason") or "Why is this needed?")
        field_map[key] = it["item_key"]
        numbered.append((n, it))
    return {
        "form": form,
        "field_map": field_map,
        "count": len(field_map),
        "header": f"Manager access review {campaign_key}: {user_name}".strip(),
        "description": ("These permissions are flagged as over-privileged and the user asked to keep them. "
                        "Keep or revoke each one; a justification is required to keep it. Each answer is "
                        "prefilled with Revoke."),
        "table_html": details_html(numbered, reason=True),
    }


def answers(response: Any, field_map: dict) -> dict:
    """The submitted values keyed by form field, from whatever shape the web form response takes."""
    keys = set(field_map)

    def find(o: Any) -> dict | None:
        if isinstance(o, dict):
            if keys & set(o):
                return o
            for v in o.values():
                if (found := find(v)) is not None:
                    return found
        elif isinstance(o, list):
            if o and all(isinstance(x, dict) and "name" in x and "value" in x for x in o):
                d = {x["name"]: x["value"] for x in o}
                if keys & set(d):
                    return d
            for v in o:
                if (found := find(v)) is not None:
                    return found
        return None

    return find(plain(response)) or {}


def _choice(v: Any) -> str | None:
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        v = v.get("value") or v.get("label")
    s = str(v or "").strip().lower()
    return next((c for c in CHOICES if c.lower() == s), None)


def _text(v: Any) -> str:
    if isinstance(v, list):
        v = " ".join(str(x) for x in v)
    return str(v or "").strip()


def _merge(items: list[dict], updates: list[dict]) -> list[dict]:
    by_key = {u["item_key"]: u for u in updates}
    return [{**i, **by_key.get(i["item_key"], {})} for i in items]


def apply_user_review(items: list[dict], response: Any, field_map: dict, review_key: str, now: Any = None,
                      timed_out: bool = False) -> dict:
    """Record the user's answers; unanswered items become No Response. Returns item updates (uniform
    columns, for a bulk upsert keyed by item_key), the review row update, the next stage and whether to stop."""
    now = iso(now)
    got = {} if timed_out else answers(response, field_map)
    by_key = {i["item_key"]: i for i in items}
    updates = []
    for fkey, ikey in field_map.items():
        it = by_key.get(ikey)
        if it is None:
            continue
        choice = _choice(got.get(fkey))
        if choice:
            review = bool(it.get("over_privileged")) and choice == "Keep"
            upd = {"user_decision": choice, "manager_review_required": review,
                   "manager_decision": "Pending" if review else "Not Required",
                   "final_decision": "Pending" if review else choice,
                   "remediation_status": "Pending" if (not review and choice == "Revoke") else "Not Required"}
        else:
            upd = {"user_decision": "No Response", "manager_review_required": False,
                   "manager_decision": it.get("manager_decision") or "Pending", "final_decision": "Pending",
                   "remediation_status": "Not Required"}
        updates.append({"item_key": ikey, "user_decided_at": now, **upd})
    new_items = _merge(items, updates)
    responded = any(_choice(got.get(k)) for k in field_map)
    stage = next_stage(new_items)
    if not responded:
        status = "User No Response"
    else:
        status = {"user": "User No Response", "manager": "Awaiting Manager", "complete": "Complete"}[stage]
    review = {"review_key": review_key, "status": status, "items_open": items_open(new_items)}
    if responded:
        review["user_responded_at"] = now
    return {"items": new_items, "updates": updates, "review": review, "stage": stage,
            "stop": stage != "manager" or not responded}


def apply_manager_review(items: list[dict], response: Any, field_map: dict, review_key: str, now: Any = None,
                         timed_out: bool = False, attempt: int = 1, max_attempts: int = 3) -> dict:
    """Record the manager's answers. Keep without a justification is not recorded: those items are returned
    in ``missing_justification`` and ``resend`` is true until ``max_attempts``, after which they are
    No Response. A timeout or an empty response makes every item No Response."""
    now = iso(now)
    got = {} if timed_out else answers(response, field_map)
    by_key = {i["item_key"]: i for i in items}
    updates, missing = [], []
    for fkey, ikey in field_map.items():
        it = by_key.get(ikey)
        if it is None:
            continue
        choice = _choice(got.get(fkey))
        why = _text(got.get(f"{fkey}_justification"))
        if choice == "Revoke":
            upd = {"manager_decision": "Revoke", "manager_justification": why, "final_decision": "Revoke",
                   "remediation_status": "Pending"}
        elif choice == "Keep" and why:
            upd = {"manager_decision": "Keep", "manager_justification": why, "final_decision": "Keep",
                   "remediation_status": "Not Required"}
        elif choice == "Keep" and attempt < max_attempts:
            missing.append(ikey)
            continue
        else:
            upd = {"manager_decision": "No Response", "manager_justification": it.get("manager_justification") or "",
                   "final_decision": "Pending", "remediation_status": "Not Required"}
        updates.append({"item_key": ikey, "manager_decided_at": now, **upd})
    new_items = _merge(items, updates)
    responded = any(_choice(got.get(k)) for k in field_map)
    resend = bool(missing)
    stage = next_stage(new_items)
    if stage == "complete":
        status = "Complete"
    elif resend:
        status = "Awaiting Manager"
    else:
        status = "Manager No Response"
    review = {"review_key": review_key, "status": status, "items_open": items_open(new_items)}
    if responded:
        review["manager_responded_at"] = now
    return {"items": new_items, "updates": updates, "review": review, "stage": stage, "resend": resend,
            "missing_justification": missing, "stop": not resend}


def form_sent(review: dict, stage: str, now: Any = None, window_hours: float = 160,
              execution_id: str = "", attempt: int = 1) -> dict:
    """The review row update when a form goes out: status, expiry and attempt count.

    ``review`` is the row as read at the start of the stage. ``attempt`` is the form's number within this run
    (the manager form is sent again when a justification is missing), so the stored count is the count before
    this run plus ``attempt``, not plus one each time from the same stale row."""
    now = iso(now)
    who = "user" if stage == "user" else "manager"
    return {
        "review_key": review["review_key"],
        "status": "Awaiting User" if who == "user" else "Awaiting Manager",
        "form_expires_at": add_hours(now, window_hours),
        f"{who}_form_sent_at": now,
        f"{who}_attempts": int(review.get(f"{who}_attempts") or 0) + max(int(attempt or 1), 1),
        "last_execution_id": execution_id,
    }


def _fmt_counts(d: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in d.items()) or "none"


def review_summary(review: dict, items: list[dict]) -> dict:
    """End-of-run summary from the review row and items as stored: status, counts per decision, and the
    over-privileged items with the manager's decision. ``text`` is ready to print."""
    review = review or {}
    def count(field: str) -> dict:
        out: dict = {}
        for i in items:
            v = i.get(field) or "Pending"
            out[v] = out.get(v, 0) + 1
        return dict(sorted(out.items()))
    flagged = [i for i in _sorted(items) if i.get("over_privileged")]
    user, manager, final = count("user_decision"), count("manager_decision"), count("final_decision")
    to_revoke = sum(1 for i in items
                    if i.get("final_decision") == "Revoke" and i.get("remediation_status") == "Pending")
    lines = [
        f"USER ACCESS REVIEW {review.get('review_key', '')}",
        f"Status: {review.get('status') or 'unknown'}   Open items: {items_open(items)} of {len(items)}",
        f"User attempts: {int(review.get('user_attempts') or 0)}   "
        f"Manager attempts: {int(review.get('manager_attempts') or 0)}",
        f"User decisions: {_fmt_counts(user)}",
        f"Manager decisions: {_fmt_counts(manager)}",
        f"Final decisions: {_fmt_counts(final)}",
        f"Awaiting revocation: {to_revoke}",
    ]
    if flagged:
        lines.append(f"Over-privileged items ({len(flagged)}):")
        for n, i in enumerate(flagged, 1):
            why = f" - justification: {i['manager_justification']}" if i.get("manager_justification") else ""
            lines.append(f"  #{n} {i.get('system', '')} · {i.get('permission_name', '')}: user "
                         f"{i.get('user_decision') or 'Pending'}, manager {i.get('manager_decision') or 'Pending'}, "
                         f"final {i.get('final_decision') or 'Pending'}{why}")
    return {"review_key": review.get("review_key", ""), "status": review.get("status") or "",
            "items_total": len(items), "items_open": items_open(items), "user_decisions": user,
            "manager_decisions": manager, "final_decisions": final, "awaiting_revocation": to_revoke,
            "text": "\n".join(lines)}



def select_reviews(open_rows: Any, review_rows: Any, now: Any = None) -> list[dict]:
    """Reviews the dispatcher should (re)start: those with an open item (final_decision Pending), minus
    those whose form is still waiting for an answer (status Awaiting * and not yet expired)."""
    t = parse_time(iso(now))
    open_keys = sorted({r["review_key"] for r in plain(open_rows) or [] if r.get("review_key")})
    active = set()
    for r in plain(review_rows) or []:
        exp = parse_time(r.get("form_expires_at"))
        if (r.get("status") or "").startswith("Awaiting") and exp and t and exp > t:
            active.add(r.get("review_key"))
    out = []
    for key in open_keys:
        if key in active:
            continue
        campaign_key, _, identity_key = key.partition("|")
        out.append({"review_key": key, "campaign_key": campaign_key, "identity_key": identity_key})
    return out
