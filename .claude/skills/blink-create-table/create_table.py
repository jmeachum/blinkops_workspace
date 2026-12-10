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

# UI field type -> API `type`. "rich-text" is the UI's Long Text + "Rich text" checkbox.
TYPES = {"text", "long-text", "number", "list", "risk-level", "rich-text"}
# Recorded from the UI but not exercised through this script: single-select (options live in
# attributes.options, shape not recorded), so it is not offered here.


def field_body(name: str, ftype: str, attributes: dict | None = None) -> dict:
    if ftype not in TYPES:
        sys.exit(f"create_table: unknown field type {ftype!r}; one of {sorted(TYPES)}")
    attrs = {"options": [], "is_unique": False, **(attributes or {})}
    if ftype == "rich-text":
        ftype, attrs["is_rich_text"] = "long-text", True
    return {"type": ftype, "display_name": name, "attributes": attrs}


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
    body = {
        "display_name": args.name,
        "description": args.description,
        # what the UI sends: default fields (name, number) and two empty default records
        "options": ["with_default_fields", "with_default_records"],
    }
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
                       help=f"repeatable; TYPE one of {sorted(TYPES)}")
        s.add_argument("--fields", metavar="FILE", help='JSON list of {"name","type","attributes"?}')

    s = sp.add_parser("create", help="create a table, then its fields")
    s.add_argument("name", help="display name; Blink derives the slug (Test Table -> test_table)")
    s.add_argument("--description", default="")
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
    s = sp.add_parser("show", help="read-only: list a table's columns")
    s.add_argument("table")
    s.set_defaults(fn=cmd_show)

    args = ap.parse_args()
    try:
        load_settings()
        args.fn(args)
    except BlinkError as e:
        sys.exit(f"create_table: {e}")


if __name__ == "__main__":
    main()
