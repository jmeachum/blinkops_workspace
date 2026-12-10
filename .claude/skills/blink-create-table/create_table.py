#!/usr/bin/env python3
"""Create a Blink table and its fields, the way the Tables UI does (recorded from the UI).

Routes (undocumented in the public API docs, observed from the UI):
  POST   /workspace/{ws}/table                        {display_name, description, options}
  POST   /workspace/{ws}/table/<table>/fields         {type, display_name, attributes}
  DELETE /workspace/{ws}/table/<table>/fields/<field>

Reuses api_call() from the blink-api skill, so BLINK_TENANT / BLINK_API_KEY / BLINK_WS_ID come
from the environment or the .env in the current directory. Writes need --yes; --dry-run prints the
requests and sends nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blink-api"))
try:
    from blink import BlinkError, api_call, load_settings, seg  # noqa: E402
except ImportError as e:  # pragma: no cover
    sys.exit(f"create_table: cannot import the blink-api skill ({e}); run `uv sync` in the repo root")

# UI field type -> (API `type`, attributes the UI always adds for it, one-line help).
# text, long-text, rich-text, number, list and risk-level were recorded from real requests. The rest
# come from the Blink web app's own form-to-request builder, so their bodies are not yet confirmed
# against a recorded call (see SKILL.md).
TYPES = {
    "text": ("text", {}, "plain text; attributes: default_value, is_unique"),
    "long-text": ("long-text", {}, "multi-line text; attributes: default_value"),
    "rich-text": ("long-text", {"is_rich_text": True}, "long text with headings, lists, links"),
    "number": ("number", {}, "attributes: default_value, is_unique"),
    "list": ("list", {}, "list of strings; attributes: default_value = JSON array"),
    "single-select": ("single-select", {}, "attributes: options [..], options_order (manual), default_value"),
    "multi-select": ("multi-select", {}, "attributes: options [..], options_order (manual)"),
    "checkbox": ("checkbox", {}, "boolean; attributes: default_value"),
    "toggle": ("checkbox", {"isToggle": True}, "a checkbox shown as a switch (API type is checkbox)"),
    "date": ("date", {}, "UI 'Date & time'; attributes: include_time (bool), is_unique"),
    "button": ("button", {}, "REQUIRES attributes.actions (non-empty list); action shape not recorded"),
    "user": ("user", {}, "a Blink user; attributes: is_unique"),
    "vendor": ("vendor", {}, "a security vendor"),
    "vendors": ("vendors", {}, "UI 'Vendor' with Multi-select ticked"),
    "risk-level": ("risk-level", {}, "UI 'Risk measurement'; attributes: default_value int (1 = Low)"),
    "reference": ("reference", {}, "REQUIRES attributes.table_reference {table_name, display_name_field}"),
    "attachment": ("attachment", {}, "UI 'File'"),
}
ALIASES = {"file": "attachment", "date-time": "date"}


def field_body(name: str, ftype: str, attributes: dict | None = None) -> dict:
    ftype = ALIASES.get(ftype, ftype)
    if ftype not in TYPES:
        sys.exit(f"create_table: unknown field type {ftype!r}; one of {sorted(TYPES)} (see `types`)")
    api_type, fixed, _ = TYPES[ftype]
    attrs = {"options": [], "is_unique": False, **fixed, **(attributes or {})}
    if ftype == "button" and not attrs.get("actions"):
        sys.exit("create_table: a button field needs attributes.actions (the UI requires at least one)")
    if ftype == "reference":
        ref = attrs.get("table_reference") or {}
        if not (ref.get("table_name") and ref.get("display_name_field")):
            sys.exit("create_table: a reference field needs attributes.table_reference "
                     "{table_name, display_name_field} (the display column must be a text column)")
    return {"type": api_type, "display_name": name, "attributes": attrs}


def parse_fields(args) -> list[dict]:
    out = []
    if args.fields:
        spec = json.loads(Path(args.fields).read_text())  # [{"name","type","attributes"?}]
        out += [field_body(f["name"], f["type"], f.get("attributes")) for f in spec]
    for f in args.field:  # NAME:TYPE
        name, sep, ftype = f.rpartition(":")
        if not sep or not name:
            sys.exit(f"create_table: --field expects NAME:TYPE, got {f!r}")
        out.append(field_body(name, ftype))
    return out


def send(args, method, path, body=None):
    print(f"{method} {path}" + (f"  {json.dumps(body)}" if body else ""), file=sys.stderr)
    if args.dry_run:
        return {}
    if not args.yes:
        sys.exit("create_table: this writes to the tenant; re-run with --yes (or --dry-run)")
    return api_call(method, path, ws=args.ws, body=body)


def cmd_create(args):
    fields = parse_fields(args)
    # The UI sends both flags: default fields (name, number) and two empty default records.
    options = []
    if not (args.no_defaults or args.no_default_fields):
        options.append("with_default_fields")
    if not (args.no_defaults or args.no_default_records):
        options.append("with_default_records")
    body = {"display_name": args.name, "description": args.description, "options": options}
    table = send(args, "POST", "/workspace/{ws_id}/table", body)
    slug = (table.get("table") or {}).get("name") or "<table>"
    print(f"table {args.name!r} -> slug {slug}", file=sys.stderr)
    for f in fields:
        r = send(args, "POST", f"/workspace/{{ws_id}}/table/{seg(slug)}/fields", f)
        print(f"  field {f['display_name']!r} ({f['type']}) -> {r.get('name', '?')}", file=sys.stderr)
    print(json.dumps({"table": slug, "fields": [f["display_name"] for f in fields]}))


def cmd_add_field(args):
    for f in parse_fields(args):
        r = send(args, "POST", f"/workspace/{{ws_id}}/table/{seg(args.table)}/fields", f)
        print(json.dumps({"table": args.table, "field": r.get("name", f["display_name"])}))


def cmd_delete_field(args):
    send(args, "DELETE", f"/workspace/{{ws_id}}/table/{seg(args.table)}/fields/{seg(args.field)}")


def cmd_types(args):
    """Offline: the field types this script can send."""
    for k, (api, fixed, help_) in TYPES.items():
        sent = api + (f" +{json.dumps(fixed)}" if fixed else "")
        print(f"{k:14} -> {sent:38} {help_}")


def cmd_show(args):
    """Read-only: one record shows the table's columns (the UI does the same query)."""
    r = api_call("POST", f"/workspace/{{ws_id}}/table/{seg(args.table)}/post_query",
                 ws=args.ws, params={"user_table": "true"}, body={"limit": 1, "offset": 0, "display_value": True})
    print(json.dumps({"total": r.get("total"), "columns": sorted((r.get("results") or [{}])[0])}, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ws", help="workspace id (default BLINK_WS_ID)")
    ap.add_argument("--dry-run", action="store_true", help="print the requests, send nothing")
    ap.add_argument("--yes", action="store_true", help="confirm writes to the tenant")
    sp = ap.add_subparsers(dest="cmd", required=True)

    def fields_opts(s):
        s.add_argument("--field", action="append", default=[], metavar="NAME:TYPE",
                       help="repeatable; TYPE: see the `types` command")
        s.add_argument("--fields", metavar="FILE", help='JSON list of {"name","type","attributes"?}')

    s = sp.add_parser("create", help="create a table, then its fields")
    s.add_argument("name", help="display name; Blink derives the slug (Test Table -> test_table)")
    s.add_argument("--description", default="")
    s.add_argument("--no-defaults", action="store_true",
                   help="omit both default flags: no default name/number fields and no default records")
    s.add_argument("--no-default-fields", action="store_true", help="omit the default name and number fields")
    s.add_argument("--no-default-records", action="store_true", help="omit the two empty default records")
    fields_opts(s)
    s.set_defaults(fn=cmd_create)
    s = sp.add_parser("add-field", help="add fields to an existing table")
    s.add_argument("table", help="table slug")
    fields_opts(s)
    s.set_defaults(fn=cmd_add_field)
    s = sp.add_parser("delete-field", help="delete a field")
    s.add_argument("table")
    s.add_argument("field", help="field slug")
    s.set_defaults(fn=cmd_delete_field)
    s = sp.add_parser("types", help="offline: list the field types and their attributes")
    s.set_defaults(fn=cmd_types)
    s = sp.add_parser("show", help="read-only: list a table's columns")
    s.add_argument("table")
    s.set_defaults(fn=cmd_show)

    args = ap.parse_args()
    try:
        if args.cmd != "types":  # offline command, needs no BLINK_* settings
            load_settings()
        args.fn(args)
    except BlinkError as e:
        sys.exit(f"create_table: {e}")


if __name__ == "__main__":
    main()
