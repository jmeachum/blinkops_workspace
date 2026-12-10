"""User Access Review: turn AWS, GitHub and Entra ID access data into table records.

The workflow's collector step (S1) outputs one document with an ``aws``, a ``github`` and an ``entra`` block
(see ``draft/uar_mock_data.json``). ``main(context)`` flattens it into one record per permission, in the shape of
the UAR table described by ``TABLE_FIELDS``, and prints::

    {"user": {...}, "manager": {...}, "summary": {...}, "records": [...]}

Each record carries the review fields: ``user_decision`` and ``manager_decision`` (Pending, Keep, Revoke) and
``manager_justification``, which ``justification_required`` marks as needed for over-privileged access.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

DECISIONS = ["Pending", "Keep", "Revoke"]
SYSTEMS = ["AWS", "GitHub", "Entra ID"]
RISK_LEVELS = ["HIGH", "MEDIUM", "LOW"]
PERMISSION_TYPES = [
    "AWS IAM Group Policy",
    "AWS IAM Inline Policy",
    "AWS IAM User Policy",
    "AWS Identity Center Permission Set",
    "GitHub Org Role",
    "GitHub Team",
    "GitHub Repository",
    "Entra Group",
    "Entra Directory Role",
    "Entra App Role",
]

# The UAR table. `type` uses the field types of Blink's table API (text, long-text, number, checkbox,
# single-select, date, ...). `set_by` says who fills the field: the transform, or the review later on.
TABLE_FIELDS: list[dict[str, Any]] = [
    {"name": "record_id", "display_name": "Record ID", "type": "text", "unique": True, "set_by": "transform",
     "description": "Unique key per review and permission; use it as the Unique Key for bulk create-or-update."},
    {"name": "review_id", "display_name": "Review ID", "type": "text", "set_by": "transform",
     "description": "Blink execution id of the review run."},
    {"name": "review_date", "display_name": "Review Date", "type": "date", "set_by": "transform"},
    {"name": "user_email", "display_name": "User Email", "type": "text", "set_by": "transform"},
    {"name": "user_display_name", "display_name": "User", "type": "text", "set_by": "transform"},
    {"name": "user_job_title", "display_name": "Job Title", "type": "text", "set_by": "transform"},
    {"name": "user_department", "display_name": "Department", "type": "text", "set_by": "transform"},
    {"name": "manager_email", "display_name": "Manager Email", "type": "text", "set_by": "transform"},
    {"name": "manager_display_name", "display_name": "Manager", "type": "text", "set_by": "transform"},
    {"name": "system", "display_name": "System", "type": "single-select", "options": SYSTEMS, "set_by": "transform"},
    {"name": "scope", "display_name": "Scope", "type": "text", "set_by": "transform",
     "description": "AWS account, GitHub organization or Entra tenant the permission applies to."},
    {"name": "permission_type", "display_name": "Permission Type", "type": "single-select",
     "options": PERMISSION_TYPES, "set_by": "transform"},
    {"name": "permission_name", "display_name": "Permission", "type": "text", "set_by": "transform"},
    {"name": "permission_identifier", "display_name": "Permission Identifier", "type": "text", "set_by": "transform",
     "description": "ARN, id or slug of the permission in its system."},
    {"name": "access_level", "display_name": "Access Level", "type": "text", "set_by": "transform"},
    {"name": "granted_via", "display_name": "Granted Via", "type": "text", "set_by": "transform"},
    {"name": "risk_level", "display_name": "Risk Level", "type": "single-select", "options": RISK_LEVELS,
     "set_by": "transform"},
    {"name": "over_privileged", "display_name": "Over-Privileged", "type": "checkbox", "set_by": "transform"},
    {"name": "over_privileged_reason", "display_name": "Over-Privileged Reason", "type": "long-text",
     "set_by": "transform"},
    {"name": "user_decision", "display_name": "User Decision", "type": "single-select", "options": DECISIONS,
     "default": "Pending", "set_by": "review",
     "description": "The user's keep or revoke decision for this permission."},
    {"name": "user_decided_at", "display_name": "User Decided At", "type": "date", "set_by": "review"},
    {"name": "manager_decision", "display_name": "Manager Decision", "type": "single-select", "options": DECISIONS,
     "default": "Pending", "set_by": "review",
     "description": "The manager's keep or revoke decision for this permission."},
    {"name": "justification_required", "display_name": "Justification Required", "type": "checkbox",
     "set_by": "transform",
     "description": "True for over-privileged access: a manager who keeps it must give a justification."},
    {"name": "manager_justification", "display_name": "Manager Justification", "type": "long-text",
     "set_by": "review", "description": "Why the manager keeps over-privileged access."},
    {"name": "manager_decided_at", "display_name": "Manager Decided At", "type": "date", "set_by": "review"},
]

# Fields every record from the transform has, in table order. Review timestamps are left out: they are set by
# the later update, and an empty date is not a valid date value.
RECORD_FIELDS = [f["name"] for f in TABLE_FIELDS if f["set_by"] == "transform" or "default" in f
                 or f["name"] == "manager_justification"]

_HIGH_RISK = ("admin", "owner", "root", "poweruser", "fullaccess", "break-glass", "*")
_LOW_RISK = ("readonly", "read-only", "reader")


def risk_level(name: str, access_level: str, over_privileged: bool) -> str:
    """HIGH for flagged or admin-like access, LOW for read-only access, MEDIUM otherwise."""
    text = f"{name} {access_level}".lower().replace(" ", "")
    if over_privileged or any(k in text for k in _HIGH_RISK):
        return "HIGH"
    if access_level.lower() == "read" or any(k in text for k in _LOW_RISK):
        return "LOW"
    return "MEDIUM"


def _entitlement(system: str, scope: str, ptype: str, name: str, identifier: str, access_level: str,
                 granted_via: str, src: dict) -> dict:
    over = bool(src.get("overPrivileged", False))
    return {
        "system": system,
        "scope": scope,
        "permission_type": ptype,
        "permission_name": name,
        "permission_identifier": identifier,
        "access_level": access_level,
        "granted_via": granted_via,
        "risk_level": risk_level(name, access_level, over),
        "over_privileged": over,
        "over_privileged_reason": src.get("reason", "") if over else "",
    }


def aws_entitlements(aws: dict) -> list[dict]:
    out: list[dict] = []
    user = aws.get("user") or {}
    arn = user.get("arn", "")
    account = arn.split(":")[4] if arn.count(":") >= 5 else (aws.get("organization") or {}).get("masterAccountId", "")
    iam_scope = f"AWS account {account}"
    perms = aws.get("iamPermissions") or {}
    for group in perms.get("groups") or []:
        for p in group.get("attachedPolicies") or []:
            out.append(_entitlement("AWS", iam_scope, "AWS IAM Group Policy", p.get("policyName", ""),
                                    p.get("arn", ""), "attached", f"IAM group {group.get('groupName', '')}", p))
    for p in perms.get("inlinePolicies") or []:
        actions = sorted({a for s in (p.get("policyDocument") or {}).get("Statement") or []
                          for a in ([s.get("Action")] if isinstance(s.get("Action"), str) else s.get("Action") or [])})
        out.append(_entitlement("AWS", iam_scope, "AWS IAM Inline Policy", p.get("policyName", ""),
                                f"{arn}:inline-policy/{p.get('policyName', '')}", ", ".join(actions) or "inline",
                                "Inline policy on IAM user", p))
    for p in perms.get("attachedUserPolicies") or []:
        out.append(_entitlement("AWS", iam_scope, "AWS IAM User Policy", p.get("policyName", ""), p.get("arn", ""),
                                "attached", "Attached to IAM user", p))
    sso = aws.get("identityCenterAssignments") or {}
    if sso.get("enabled", True):
        for acct in sso.get("accounts") or []:
            scope = f"AWS account {acct.get('accountId', '')} ({acct.get('accountName', '')}, OU {acct.get('ou', '')})"
            for ps in acct.get("permissionSets") or []:
                out.append(_entitlement("AWS", scope, "AWS Identity Center Permission Set", ps.get("name", ""),
                                        ps.get("arn", ""), ps.get("name", ""), "IAM Identity Center assignment", ps))
    return out


def github_entitlements(gh: dict) -> list[dict]:
    out: list[dict] = []
    org = (gh.get("organization") or {}).get("login", "")
    scope = f"GitHub org {org}"
    m = gh.get("orgMembership")
    if m:
        role = m.get("role", "")
        out.append(_entitlement("GitHub", scope, "GitHub Org Role", f"Organization {role}", m.get("url", ""), role,
                                "Organization membership", m))
    for t in gh.get("teams") or []:
        team_role = (t.get("membership") or {}).get("role", "")
        out.append(_entitlement("GitHub", scope, "GitHub Team", t.get("name", ""), t.get("slug", ""),
                                f"{team_role} (team permission: {t.get('permission', '')})", "Team membership", t))
    for r in gh.get("repositories") or []:
        out.append(_entitlement("GitHub", scope, "GitHub Repository", r.get("full_name", r.get("name", "")),
                                r.get("full_name", ""), r.get("role_name") or r.get("permission", ""),
                                "Repository access", r))
    return out


def entra_entitlements(entra: dict) -> list[dict]:
    out: list[dict] = []
    tenant = entra.get("tenant") or {}
    scope = f"Entra tenant {tenant.get('displayName', '')} ({tenant.get('defaultDomain', '')})"
    for g in entra.get("groupMemberships") or []:
        out.append(_entitlement("Entra ID", scope, "Entra Group", g.get("displayName", ""), g.get("id", ""), "member",
                                "Group membership", g))
    for r in entra.get("directoryRoleAssignments") or []:
        level = f"{r.get('assignmentType', '')} at {r.get('directoryScopeId', '')}"
        out.append(_entitlement("Entra ID", scope, "Entra Directory Role", r.get("roleDisplayName", ""),
                                r.get("roleDefinitionId", ""), level, "Directory role assignment", r))
    for a in entra.get("appRoleAssignments") or []:
        role = a.get("appRoleDisplayName") or "Default Access"
        out.append(_entitlement("Entra ID", scope, "Entra App Role", f"{a.get('resourceDisplayName', '')}: {role}",
                                f"{a.get('resourceId', '')}/{a.get('appRoleId', '')}", role,
                                "Enterprise application assignment", a))
    return out


def reviewed_user(data: dict) -> tuple[dict, dict]:
    """(user, manager), preferring Entra ID, then AWS, then GitHub for each value."""
    entra = (data.get("entra") or {}).get("user") or {}
    aws = (data.get("aws") or {}).get("user") or {}
    gh = (data.get("github") or {}).get("user") or {}

    def first(*vals):
        return next((v for v in vals if v), "")

    user = {
        "email": first(entra.get("mail"), entra.get("userPrincipalName"), aws.get("email"), gh.get("email")),
        "display_name": first(entra.get("displayName"), aws.get("displayName"), gh.get("name")),
        "job_title": first(entra.get("jobTitle"), aws.get("title")),
        "department": first(entra.get("department"), aws.get("department")),
    }
    em, am = entra.get("manager") or {}, aws.get("manager") or {}
    manager = {
        "email": first(em.get("mail"), am.get("email")),
        "display_name": first(em.get("displayName"), am.get("displayName")),
    }
    return user, manager


def build_review(data: dict, review_id: str = "manual", review_date: str = "") -> dict:
    """The transform: access data (aws/github/entra blocks, any may be missing) -> user, manager, records."""
    user, manager = reviewed_user(data)
    review_date = review_date or datetime.now(UTC).isoformat()
    ents = (aws_entitlements(data.get("aws") or {}) + github_entitlements(data.get("github") or {})
            + entra_entitlements(data.get("entra") or {}))
    records = []
    for e in ents:
        key = "|".join([review_id, user["email"], e["system"], e["scope"], e["permission_type"],
                        e["permission_identifier"], e["permission_name"]])
        rec = {
            "record_id": "uar-" + hashlib.sha256(key.encode()).hexdigest()[:16],
            "review_id": review_id,
            "review_date": review_date,
            "user_email": user["email"],
            "user_display_name": user["display_name"],
            "user_job_title": user["job_title"],
            "user_department": user["department"],
            "manager_email": manager["email"],
            "manager_display_name": manager["display_name"],
            **e,
            "user_decision": "Pending",
            "manager_decision": "Pending",
            "justification_required": e["over_privileged"],
            "manager_justification": "",
        }
        records.append({k: rec[k] for k in RECORD_FIELDS})
    summary = {
        "total": len(records),
        "over_privileged": sum(r["over_privileged"] for r in records),
        "by_system": {s: sum(r["system"] == s for r in records) for s in SYSTEMS},
        "by_risk": {lvl: sum(r["risk_level"] == lvl for r in records) for lvl in RISK_LEVELS},
    }
    return {"user": user, "manager": manager, "summary": summary, "records": records}


def _plain(v: Any) -> Any:
    """Blink's context values (or the test Namespace) as plain dicts and lists."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return {k: _plain(v[k]) for k in v}


def _get(ns: Any, name: str) -> Any:
    try:
        return ns[name]
    except (KeyError, TypeError, AttributeError):
        return None


def _iso(ts: Any) -> str:
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):  # epoch ms or s
        return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts, UTC).isoformat()
    return str(ts) if ts else ""


def main(context) -> dict:
    """Run Python entry point: reads the collector step S1's output and prints the review as JSON."""
    raw = _plain(context.steps.S1.output)
    if isinstance(raw, str):
        raw = json.loads(raw) if raw.strip() else {}
    if not isinstance(raw, dict) or not any(k in raw for k in ("aws", "github", "entra")):
        raise ValueError("S1 output has no aws, github or entra block")
    meta = context.metadata
    result = build_review(raw, str(_get(meta, "execution_id") or "manual"), _iso(_get(meta, "start_time")))
    print(json.dumps(result))
    return result
