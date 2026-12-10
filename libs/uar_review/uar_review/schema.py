"""The five UAR tables.

Blink derives a field's name (slug) from its display name ("Second Number" -> ``second_number``), so every
display name here is chosen to slug exactly to the field name the code writes. ``create_table_spec()`` gives
a table's fields in the ``--fields`` format of the ``blink-create-table`` skill.

Field ``role``:
- ``key``: the table's unique key (text, unique values), used by Create or Update Records (In Bulk).
- ``data``: written by the weekly dispatcher from collected access data.
- ``state``: written by the per-user review run. The dispatcher never sends these, so its upserts keep the
  recorded decisions; a new record gets the field's ``default_value``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

SYSTEMS = ["AWS", "GitHub", "Entra ID"]
RISK_LEVELS = ["HIGH", "MEDIUM", "LOW"]
PERMISSION_TYPES = [
    "AWS IAM Policy",
    "AWS IAM Inline Policy",
    "AWS Identity Center Permission Set",
    "GitHub Org Role",
    "GitHub Team",
    "GitHub Repository",
    "Entra Group",
    "Entra Directory Role",
    "Entra App Role",
]
USER_DECISIONS = ["Pending", "Keep", "Revoke", "No Response"]
MANAGER_DECISIONS = ["Pending", "Keep", "Revoke", "Not Required", "No Response"]
FINAL_DECISIONS = ["Pending", "Keep", "Revoke"]
REMEDIATION = ["Not Required", "Pending", "Revoked", "Failed"]
REVIEW_STATUS = ["Not Started", "Awaiting User", "User No Response", "Awaiting Manager", "Manager No Response",
                 "Complete"]
CAMPAIGN_STATUS = ["Open", "Closed"]


def _f(name: str, display_name: str, ftype: str, role: str = "data", **attributes: Any) -> dict:
    return {"name": name, "display_name": display_name, "type": ftype, "role": role, "attributes": attributes}


def _key(name: str, display_name: str) -> dict:
    return _f(name, display_name, "text", "key", is_unique=True)


def _select(name: str, display_name: str, options: list[str], role: str = "data", default: str | None = None,
            multi: bool = False) -> dict:
    attrs: dict[str, Any] = {"options": options, "options_order": "manual"}
    if default is not None:
        attrs["default_value"] = default
    return _f(name, display_name, "multi-select" if multi else "single-select", role, **attrs)


def _date(name: str, display_name: str, role: str = "data") -> dict:
    return _f(name, display_name, "date", role, include_time=True)


TABLES: dict[str, dict[str, Any]] = {
    "uar_campaigns": {
        "display_name": "UAR Campaigns",
        "description": "One row per quarterly User Access Review campaign.",
        "key": "campaign_key",
        "fields": [
            _key("campaign_key", "Campaign Key"),
            _f("campaign_name", "Campaign Name", "text"),
            _date("started_at", "Started At"),
            _select("status", "Status", CAMPAIGN_STATUS, "state", default="Open"),
            _select("systems", "Systems", SYSTEMS, multi=True),
        ],
    },
    "uar_identities": {
        "display_name": "UAR Identities",
        "description": "One row per reviewed person, refreshed by every weekly run.",
        "key": "identity_key",
        "fields": [
            _key("identity_key", "Identity Key"),
            _f("display_name", "Display Name", "text"),
            _f("job_title", "Job Title", "text"),
            _f("department", "Department", "text"),
            _f("account_enabled", "Account Enabled", "checkbox"),
            _f("manager_key", "Manager Key", "text"),
            _f("manager_display_name", "Manager Display Name", "text"),
            _f("aws_principal", "AWS Principal", "text"),
            _f("github_login", "GitHub Login", "text"),
            _f("entra_object_id", "Entra Object Id", "text"),
            _date("last_seen_at", "Last Seen At"),
        ],
    },
    "uar_entitlements": {
        "display_name": "UAR Entitlements",
        "description": "One row per distinct permission, shared by everyone who holds it.",
        "key": "entitlement_key",
        "fields": [
            _key("entitlement_key", "Entitlement Key"),
            _select("system", "System", SYSTEMS),
            _f("scope", "Scope", "text"),
            _select("permission_type", "Permission Type", PERMISSION_TYPES),
            _f("permission_name", "Permission Name", "text"),
            _f("resource_identifier", "Resource Identifier", "text"),
            _f("access_level", "Access Level", "text"),
            _select("risk_level", "Risk Level", RISK_LEVELS),
            _date("last_seen_at", "Last Seen At"),
        ],
    },
    "uar_reviews": {
        "display_name": "UAR Reviews",
        "description": "One row per person per campaign: where their review stands.",
        "key": "review_key",
        "fields": [
            _key("review_key", "Review Key"),
            _f("campaign_key", "Campaign Key", "text"),
            _f("identity_key", "Identity Key", "text"),
            _f("manager_key", "Manager Key", "text"),
            _f("items_total", "Items Total", "number"),
            _f("items_flagged", "Items Flagged", "number"),
            _select("status", "Status", REVIEW_STATUS, "state", default="Not Started"),
            _f("items_open", "Items Open", "number", "state"),
            _date("form_expires_at", "Form Expires At", "state"),
            _date("user_form_sent_at", "User Form Sent At", "state"),
            _date("user_responded_at", "User Responded At", "state"),
            _f("user_attempts", "User Attempts", "number", "state", default_value=0),
            _date("manager_form_sent_at", "Manager Form Sent At", "state"),
            _date("manager_responded_at", "Manager Responded At", "state"),
            _f("manager_attempts", "Manager Attempts", "number", "state", default_value=0),
            _f("last_execution_id", "Last Execution Id", "text", "state"),
        ],
    },
    "uar_review_items": {
        "display_name": "UAR Review Items",
        "description": "One row per person, permission and campaign, with the user and manager decisions.",
        "key": "item_key",
        "fields": [
            _key("item_key", "Item Key"),
            _f("review_key", "Review Key", "text"),
            _f("campaign_key", "Campaign Key", "text"),
            _f("identity_key", "Identity Key", "text"),
            _f("entitlement_key", "Entitlement Key", "text"),
            _f("manager_key", "Manager Key", "text"),
            _select("system", "System", SYSTEMS),
            _f("scope", "Scope", "text"),
            _select("risk_level", "Risk Level", RISK_LEVELS),
            _f("permission_name", "Permission Name", "text"),
            _select("permission_type", "Permission Type", PERMISSION_TYPES),
            _f("granted_via", "Granted Via", "text"),
            _f("over_privileged", "Over Privileged", "checkbox"),
            _f("over_privileged_reason", "Over Privileged Reason", "long-text"),
            _date("last_seen_at", "Last Seen At"),
            _select("user_decision", "User Decision", USER_DECISIONS, "state", default="Pending"),
            _date("user_decided_at", "User Decided At", "state"),
            _f("manager_review_required", "Manager Review Required", "checkbox", "state"),
            _select("manager_decision", "Manager Decision", MANAGER_DECISIONS, "state", default="Pending"),
            _f("manager_justification", "Manager Justification", "long-text", "state"),
            _date("manager_decided_at", "Manager Decided At", "state"),
            _select("final_decision", "Final Decision", FINAL_DECISIONS, "state", default="Pending"),
            _select("remediation_status", "Remediation Status", REMEDIATION, "state", default="Not Required"),
        ],
    },
}

# Dependency order for writes: referenced keys first.
WRITE_ORDER = ["uar_campaigns", "uar_identities", "uar_entitlements", "uar_reviews", "uar_review_items"]


def slugify(display_name: str) -> str:
    """Blink's rule for a field or table name: lower case, spaces to underscores."""
    return re.sub(r"\s+", "_", display_name.strip().lower())


def fields(table: str, role: str | None = None) -> list[str]:
    return [f["name"] for f in TABLES[table]["fields"] if role is None or f["role"] == role]


def data_fields(table: str) -> list[str]:
    """The columns the dispatcher writes: the key and the data fields, never the state fields."""
    return [f["name"] for f in TABLES[table]["fields"] if f["role"] in ("key", "data")]


def field(table: str, name: str) -> dict:
    return next(f for f in TABLES[table]["fields"] if f["name"] == name)


def create_table_spec(table: str) -> list[dict]:
    """The table's fields for `create_table.py ... --fields <file>`: [{"name", "type", "attributes"}]."""
    return [{"name": f["display_name"], "type": f["type"], "attributes": f["attributes"]}
            for f in TABLES[table]["fields"]]


def write_specs(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for table in WRITE_ORDER:
        p = out_dir / f"{table}.json"
        p.write_text(json.dumps(create_table_spec(table), indent=2) + "\n")
        paths.append(p)
    return paths


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "tables"
    for p in write_specs(target):
        print(p)
