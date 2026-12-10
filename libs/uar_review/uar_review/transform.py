"""Access data (AWS, GitHub, Entra ID) -> records for the five UAR tables.

Input: one person's document ``{"aws": ..., "github": ..., "entra": ...}`` (see the playbook's
``draft/uar_mock_data.json``), a list of them, or ``{"users": [...]}``. Any block may be missing.

Keys are natural and deterministic, so re-running a campaign updates the same rows:
- ``identity_key``    lower-case email
- ``entitlement_key`` ``system|scope|type|resource[|level]``; one row for everyone who holds it
- ``review_key``      ``campaign_key|identity_key``
- ``item_key``        ``review_key|entitlement_key``

The same entitlement reached by two paths (a policy through two groups) is one item; ``granted_via`` lists both.
Records hold only the key and data fields (``schema.data_fields``), never decisions.
"""

from __future__ import annotations

from typing import Any

from . import schema
from .util import chunks, iso, plain, quarter_start

_HIGH_RISK = ("admin", "owner", "root", "poweruser", "fullaccess", "break-glass", "*")
_LOW_RISK = ("readonly", "read-only", "reader")


def risk_level(name: str, access_level: str, over_privileged: bool = False) -> str:
    """HIGH for flagged or admin-like access, LOW for read-only access, MEDIUM otherwise."""
    text = f"{name} {access_level}".lower().replace(" ", "")
    if over_privileged or any(k in text for k in _HIGH_RISK):
        return "HIGH"
    if access_level.lower() == "read" or any(k in text for k in _LOW_RISK):
        return "LOW"
    return "MEDIUM"


def _grant(system: str, scope_id: str, scope: str, kind: str, ptype: str, name: str, resource: str,
           access_level: str, granted_via: str, src: dict, level_in_key: bool = False) -> dict:
    parts = [system.lower().replace(" ", ""), scope_id, kind, resource] + ([access_level] if level_in_key else [])
    over = bool(src.get("overPrivileged", False))
    return {
        "entitlement_key": "|".join(parts),
        "system": system,
        "scope": scope,
        "permission_type": ptype,
        "permission_name": name,
        "resource_identifier": resource,
        "access_level": access_level,
        "granted_via": granted_via,
        "over_privileged": over,
        "over_privileged_reason": (src.get("reason") or "") if over else "",
    }


def aws_grants(aws: dict) -> list[dict]:
    out: list[dict] = []
    arn = (aws.get("user") or {}).get("arn", "")
    account = arn.split(":")[4] if arn.count(":") >= 5 else (aws.get("organization") or {}).get("masterAccountId", "")
    scope = f"AWS account {account}"
    perms = aws.get("iamPermissions") or {}
    for group in perms.get("groups") or []:
        for p in group.get("attachedPolicies") or []:
            out.append(_grant("AWS", account, scope, "iam_policy", "AWS IAM Policy", p.get("policyName", ""),
                              p.get("arn", ""), "attached", f"IAM group {group.get('groupName', '')}", p))
    for p in perms.get("inlinePolicies") or []:
        actions = sorted({a for s in (p.get("policyDocument") or {}).get("Statement") or []
                          for a in ([s.get("Action")] if isinstance(s.get("Action"), str) else s.get("Action") or [])})
        out.append(_grant("AWS", account, scope, "inline_policy", "AWS IAM Inline Policy", p.get("policyName", ""),
                          f"{arn}:inline-policy/{p.get('policyName', '')}", ", ".join(actions) or "inline",
                          "Inline policy on IAM user", p))
    for p in perms.get("attachedUserPolicies") or []:
        out.append(_grant("AWS", account, scope, "iam_policy", "AWS IAM Policy", p.get("policyName", ""),
                          p.get("arn", ""), "attached", "Attached to IAM user", p))
    sso = aws.get("identityCenterAssignments") or {}
    if sso.get("enabled", True):
        for acct in sso.get("accounts") or []:
            acct_id = acct.get("accountId", "")
            acct_scope = f"AWS account {acct_id} ({acct.get('accountName', '')}, OU {acct.get('ou', '')})"
            for ps in acct.get("permissionSets") or []:
                out.append(_grant("AWS", acct_id, acct_scope, "permission_set", "AWS Identity Center Permission Set",
                                  ps.get("name", ""), ps.get("arn", ""), ps.get("name", ""),
                                  "IAM Identity Center assignment", ps))
    return out


def github_grants(gh: dict) -> list[dict]:
    out: list[dict] = []
    org = (gh.get("organization") or {}).get("login", "")
    scope = f"GitHub org {org}"
    m = gh.get("orgMembership")
    if m:
        role = m.get("role", "")
        out.append(_grant("GitHub", org, scope, "org_role", "GitHub Org Role", f"Organization {role}", role, role,
                          "Organization membership", m))
    for t in gh.get("teams") or []:
        level = f"{(t.get('membership') or {}).get('role', '')} (team permission: {t.get('permission', '')})"
        out.append(_grant("GitHub", org, scope, "team", "GitHub Team", t.get("name", ""), t.get("slug", ""), level,
                          "Team membership", t, level_in_key=True))
    for r in gh.get("repositories") or []:
        out.append(_grant("GitHub", org, scope, "repo", "GitHub Repository", r.get("full_name", r.get("name", "")),
                          r.get("full_name", ""), r.get("role_name") or r.get("permission", ""), "Repository access",
                          r, level_in_key=True))
    return out


def entra_grants(entra: dict) -> list[dict]:
    out: list[dict] = []
    tenant = entra.get("tenant") or {}
    tid = tenant.get("id", "")
    scope = f"Entra tenant {tenant.get('displayName', '')} ({tenant.get('defaultDomain', '')})"
    for g in entra.get("groupMemberships") or []:
        out.append(_grant("Entra ID", tid, scope, "group", "Entra Group", g.get("displayName", ""), g.get("id", ""),
                          "member", "Group membership", g))
    for r in entra.get("directoryRoleAssignments") or []:
        out.append(_grant("Entra ID", tid, scope, "directory_role", "Entra Directory Role",
                          r.get("roleDisplayName", ""), r.get("roleDefinitionId", ""),
                          f"{r.get('assignmentType', '')} at {r.get('directoryScopeId', '')}",
                          "Directory role assignment", r, level_in_key=True))
    for a in entra.get("appRoleAssignments") or []:
        role = a.get("appRoleDisplayName") or "Default Access"
        out.append(_grant("Entra ID", tid, scope, "app_role", "Entra App Role",
                          f"{a.get('resourceDisplayName', '')}: {role}",
                          f"{a.get('resourceId', '')}/{a.get('appRoleId', '')}", role,
                          "Enterprise application assignment", a))
    return out


def _first(*vals: Any) -> Any:
    return next((v for v in vals if v), "")


def identity(doc: dict, seen_at: str) -> dict:
    """The person, preferring Entra ID, then AWS, then GitHub for each value."""
    entra = (doc.get("entra") or {}).get("user") or {}
    aws = (doc.get("aws") or {}).get("user") or {}
    gh = (doc.get("github") or {}).get("user") or {}
    em, am = entra.get("manager") or {}, aws.get("manager") or {}
    email = _first(entra.get("mail"), entra.get("userPrincipalName"), aws.get("email"), gh.get("email"))
    return {
        "identity_key": email.lower(),
        "display_name": _first(entra.get("displayName"), aws.get("displayName"), gh.get("name")),
        "job_title": _first(entra.get("jobTitle"), aws.get("title")),
        "department": _first(entra.get("department"), aws.get("department")),
        "account_enabled": bool(entra.get("accountEnabled", True)),
        "manager_key": _first(em.get("mail"), am.get("email")).lower(),
        "manager_display_name": _first(em.get("displayName"), am.get("displayName")),
        "aws_principal": aws.get("arn", ""),
        "github_login": gh.get("login", ""),
        "entra_object_id": entra.get("id", ""),
        "last_seen_at": seen_at,
    }


def user_documents(data: Any) -> list[dict]:
    data = plain(data)
    if isinstance(data, dict) and isinstance(data.get("users"), list):
        data = data["users"]
    docs = data if isinstance(data, list) else [data]
    docs = [d for d in docs if isinstance(d, dict) and any(k in d for k in ("aws", "github", "entra"))]
    if not docs:
        raise ValueError("no access data: expected a document with an aws, github or entra block (or a list)")
    return docs


def build(data: Any, campaign_key: str, now: Any = None) -> dict:
    """All five tables' records for one campaign, plus upsert batches of at most 1,000 records."""
    if not campaign_key:
        raise ValueError("campaign_key is required")
    seen_at = iso(now)
    identities: dict[str, dict] = {}
    entitlements: dict[str, dict] = {}
    reviews: dict[str, dict] = {}
    items: dict[str, dict] = {}
    systems: set[str] = set()
    for doc in user_documents(data):
        ident = identity(doc, seen_at)
        ikey = ident["identity_key"]
        if not ikey:
            raise ValueError("a user document has no email (entra.user.mail, aws.user.email or github.user.email)")
        identities[ikey] = ident
        review_key = f"{campaign_key}|{ikey}"
        grants = (aws_grants(doc.get("aws") or {}) + github_grants(doc.get("github") or {})
                  + entra_grants(doc.get("entra") or {}))
        for g in grants:
            ekey = g["entitlement_key"]
            systems.add(g["system"])
            entitlements[ekey] = {
                "entitlement_key": ekey, "system": g["system"], "scope": g["scope"],
                "permission_type": g["permission_type"], "permission_name": g["permission_name"],
                "resource_identifier": g["resource_identifier"], "access_level": g["access_level"],
                "risk_level": risk_level(g["permission_name"], g["access_level"]), "last_seen_at": seen_at,
            }
            item_key = f"{review_key}|{ekey}"
            prev = items.get(item_key)
            if prev:  # same entitlement by another path
                prev["granted_via"] = "; ".join(sorted({*prev["granted_via"].split("; "), g["granted_via"]}))
                prev["over_privileged"] = prev["over_privileged"] or g["over_privileged"]
                prev["over_privileged_reason"] = prev["over_privileged_reason"] or g["over_privileged_reason"]
            else:
                items[item_key] = {
                    "item_key": item_key, "review_key": review_key, "campaign_key": campaign_key,
                    "identity_key": ikey, "entitlement_key": ekey, "manager_key": ident["manager_key"],
                    "system": g["system"], "scope": g["scope"], "permission_name": g["permission_name"],
                    "permission_type": g["permission_type"], "granted_via": g["granted_via"],
                    "over_privileged": g["over_privileged"], "over_privileged_reason": g["over_privileged_reason"],
                    "last_seen_at": seen_at,
                }
        mine = [i for i in items.values() if i["review_key"] == review_key]
        reviews[review_key] = {
            "review_key": review_key, "campaign_key": campaign_key, "identity_key": ikey,
            "manager_key": ident["manager_key"], "items_total": len(mine),
            "items_flagged": sum(i["over_privileged"] for i in mine),
        }
    for it in items.values():
        base = entitlements[it["entitlement_key"]]["risk_level"]
        it["risk_level"] = "HIGH" if it["over_privileged"] else base
    campaign = {"campaign_key": campaign_key, "campaign_name": f"User Access Review {campaign_key}",
                "started_at": quarter_start(campaign_key, seen_at),
                "systems": sorted(systems, key=schema.SYSTEMS.index)}
    tables = {
        "uar_campaigns": [campaign],
        "uar_identities": list(identities.values()),
        "uar_entitlements": list(entitlements.values()),
        "uar_reviews": list(reviews.values()),
        "uar_review_items": list(items.values()),
    }
    # Uniform columns in table order, as the bulk actions require.
    for t, recs in tables.items():
        cols = schema.data_fields(t)
        tables[t] = [{c: r[c] for c in cols} for r in recs]
    batches = [{"table": t, "key": schema.TABLES[t]["key"], "records": chunk}
               for t in schema.WRITE_ORDER for chunk in chunks(tables[t])]
    summary = {
        "campaign_key": campaign_key,
        "identities": len(identities),
        "entitlements": len(entitlements),
        "items": len(items),
        "over_privileged_items": sum(i["over_privileged"] for i in items.values()),
        "batches": len(batches),
    }
    return {"campaign_key": campaign_key, "tables": tables, "batches": batches, "summary": summary}
