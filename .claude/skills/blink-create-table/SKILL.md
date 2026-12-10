---
name: blink-create-table
description: Create a Blink (BlinkOps) table and add, delete or inspect its fields (text, long text, rich text, number, list, single/multi-select, checkbox, toggle, date, user, vendor, risk level, reference, file) the way the Tables UI does. Use when asked to create, make, add, build or set up a Blink table, add a column or field to a table, or remove a field.
---

# Create a Blink table

`.claude/skills/blink-create-table/create_table.py` replays what the Blink Tables UI does, through the
editor's table routes (they are not in the public API docs). It reuses `api_call()` from the `blink-api`
skill, so it needs the same `BLINK_TENANT`, `BLINK_API_KEY` and `BLINK_WS_ID` (environment, or `.env` in
the current directory). Paths are relative to the repo root.

The routes and bodies were recorded from a real UI session (workspace `m3680`, 2026-12-10):

| UI action | Request |
|---|---|
| Tables, New Table, Create Table | `POST /workspace/{ws_id}/table` `{"display_name","description","options":["with_default_fields","with_default_records"]}` |
| Add field, Create Field | `POST /workspace/{ws_id}/table/<table>/fields` `{"type","display_name","attributes":{"options":[],"is_unique":false,...}}` |
| Field menu, Delete | `DELETE /workspace/{ws_id}/table/<table>/fields/<field>` |
| Grid load | `POST /workspace/{ws_id}/table/<table>/post_query?user_table=true` (what `show` uses) |

## Run

Check the requests first. `--dry-run` sends nothing:

```bash
C=.claude/skills/blink-create-table/create_table.py
python3 $C --dry-run create "Test Table" --description "A test table" --field "Text:text" --field "Long Text Rich Text:rich-text" --field "Second Number:number"
python3 $C --dry-run delete-field test_table risk_measurement
python3 $C --dry-run create "Bare Table" --no-defaults --field "Title:text" --field "Score:number"
```

Without `--dry-run`, writes need `--yes` (the script refuses otherwise). **Confirm with the user before
running one against the tenant.** Global flags go before the subcommand:
`python3 $C --yes create ...`, `add-field <table-slug> ...`, `show <table-slug>` (read-only), `types` (offline list of field types).
Use `--fields spec.json` (`[{"name","type","attributes"?}]`) for defaults, e.g. a list default
`{"default_value":["a","b"]}` or a risk-level default `{"default_value":1}`.

The live (`--yes`) path has not been run from this script. Its request bodies match the recording exactly.

## Gotchas (from the recording)

- **The table slug is derived**: "Test Table" becomes `test_table`, and field "Second Number" becomes
  `second_number`. The script takes the slug from the create response; use it for every later call.
- **By default the table gets `name` and `number` fields and two empty records** (the UI sends the options
  `with_default_fields` and `with_default_records`). Adding a field called "Number" then fails with
  `400 field 'number' already exists in table 'test_table'`.
- **To create a table without the defaults**, use `create --no-defaults` (or `--no-default-fields` /
  `--no-default-records` separately). They just omit the matching option from the request, since the app treats
  the two as independent flags. **Not yet confirmed against the live API**: it is not known whether Blink
  accepts a table with no `name` column, so check the result with `show` after the first real run.
- **Risk-level values:** low 1, medium 2, high 3, critical 4 (from the app's code; only 1 was recorded).
- **"Rich text" is not a type.** It is `type: long-text` with `attributes.is_rich_text: true` (`rich-text` here).
- **A list field's `default_value` is a JSON array.** The UI's "Insert comma-delimited items" mode stored the
  whole string as one element, so pass real elements.
- **Risk level** is `type: risk-level` with an integer `default_value` (1 displayed as "Low").
- **Table delete was not recorded**: there is no command for it. Delete tables in the UI.

## Field types

The UI offers 15 types, more than the public docs list. `python3 $C types` prints them offline (also `file` for
`attachment`, and `date-time` for `date`). Two UI labels differ from the API name: **Date & time** is `date`,
**File** is `attachment`; **Risk measurement** is `risk-level`.

| Confidence | Types |
|---|---|
| **Recorded** from real requests | `text`, `long-text`, `rich-text`, `number`, `list`, `risk-level` |
| **From the web app's own code** (the form-to-request builder), not yet confirmed by a recorded call | `single-select`, `multi-select`, `checkbox`, `toggle`, `date`, `button`, `user`, `vendor`, `vendors`, `reference`, `attachment` |

What the app's code says about the unconfirmed ones:
- **`toggle`** is not an API type: it sends `type: checkbox` with `attributes.isToggle: true`.
- **`vendor` with Multi-select ticked** sends `type: vendors` (use `vendors`).
- **`single-select` / `multi-select`**: `attributes.options` (list of strings), optional `options_order: "manual"`
  (omitted means alphabetical), optional `options_metadata` (colors), `default_value`.
- **`date`**: `attributes.include_time` (bool).
- **`reference`**: `attributes.table_reference: {table_name, display_name_field}`; the display column must be a
  text column of the referenced table. The script refuses to send it without both.
- **`button`**: needs a non-empty `attributes.actions`; the action shape was not recorded, so the script only
  checks that the list is present.
- `is_unique` is offered by the UI only for text, number, date and user.

Pass any of these attributes through `--fields spec.json`. To confirm an unconfirmed type, create one in the UI
with the recorder (or DevTools Network tab) on, or run the script with `--yes` against a throwaway table and
check the field appears.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `config error: BLINK_TENANT (Field required), ...` | Set the three `BLINK_*` variables, or run from a directory with the `.env`. A git worktree does not contain the gitignored `.env`. |
| `this writes to the tenant; re-run with --yes` | Add `--yes` (after confirming), or `--dry-run` to preview. |
| `400 ... already exists in table` | The field slug is taken, often by the default `name` or `number` field. Choose another name. |
