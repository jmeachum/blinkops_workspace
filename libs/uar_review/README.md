# uar_review

Shared logic for the User Access Review workflows (`UAR Weekly Dispatcher` and the per-user
`UAR Workflow - Updated`). Design and decisions: [the playbook's plan.md](../../workspaces/joshua-meachum-gmail-com/playbooks/uar-workflow-updated/plan.md).

| Module | What it does |
|---|---|
| `schema` | The five tables (`TABLES`), `slugify()`, `create_table_spec()`. `python -m uar_review.schema [dir]` writes [tables/](tables/) for the `blink-create-table` skill. |
| `transform` | Access data (`aws`/`github`/`entra` blocks, one user or a list) to records for all five tables, plus bulk-upsert batches of at most 1,000. Natural keys; never sends decision fields. |
| `review` | The per-user stages (`user` -> `manager` -> `complete`), the web form JSON for "New Web Form from JSON", applying answers or a timeout (`No Response`), and the dispatcher's `select_reviews()`. |

## Tables

| Table (slug) | One row per | Unique key |
|---|---|---|
| UAR Campaigns (`uar_campaigns`) | quarter | `campaign_key` (`2026-Q4`) |
| UAR Identities (`uar_identities`) | person | `identity_key` (lower-case email) |
| UAR Entitlements (`uar_entitlements`) | distinct permission | `entitlement_key` = `system\|scope\|type\|resource[\|level]` |
| UAR Reviews (`uar_reviews`) | campaign x person | `review_key` = `campaign_key\|identity_key` |
| UAR Review Items (`uar_review_items`) | campaign x person x permission | `item_key` = `review_key\|entitlement_key` |

Every display name slugs to its field name (a test checks it). Field roles: `key` and `data` are written by the
weekly dispatcher; `state` fields (decisions, review status) only by the per-user run, so the weekly upsert keeps
recorded answers and new records start from the field defaults (`Pending`, `Not Started`).

Create a table (dry run first, then `--yes` after confirming):

```bash
python3 .claude/skills/blink-create-table/create_table.py --dry-run create "UAR Review Items" \
  --description "..." --no-defaults --fields libs/uar_review/tables/uar_review_items.json
```

## Sizing and retention

2,000 users x 30 permissions = 60k items and 2,000 reviews per quarter, so one items table (1,000,000 records)
holds about 4 years. Retention (export then prune by `campaign_key`, or a table per year) is decided before the
first production quarter.

## Tests

`uv run pytest libs/uar_review` (uses the playbook's `draft/uar_mock_data.json`).
