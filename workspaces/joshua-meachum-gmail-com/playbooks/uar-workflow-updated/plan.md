# UAR Workflow - Updated
Status: approved
Workspace: joshua-meachum-gmail-com   Branch: draft only

## Plan: UAR: quarterly campaigns, weekly dispatcher, web-form reviews, scalable tables

## Context
`uar_transform` (commit `8c6125a`, branch `feature/uar-workflow-updated`, draft only) emits one wide record per
permission with a per-run hash id, and the workflow asks for each decision by email. The user wants:
1. **Display names that match field names** (Blink slugs a display name: `"Second Number"` -> `second_number`).
2. **A schema that scales** to hundreds or thousands of users.
3. **Web forms**, not email questions: the user decides Keep/Revoke per permission; the **manager reviews only
   over-privileged permissions the user kept**, with a justification for each one they keep; no such items ->
   no manager review.
4. **Quarterly reviews, chased weekly**: a form left unanswered for a week is recorded as **No Response**, and a
   weekly run finds the reviews that are still open and sends them again.

Decisions taken with the user: 4 data tables + a review-status table · natural keys · retention decided later ·
manager's decision is final (conflict escalation removed) · justification required only when the manager
keeps (checked after submit, form re-sent) · a **dispatcher workflow** fans out one run per user.

Blink facts used (BlinkOps docs): tables 1,000,000 records / 100 fields; bulk Create or Update ≤1,000 records,
unique key Text/Number, no Reference fields. **New Web Form from JSON** builds a form at run time
(single-select, text, checkbox, …; `required`, `options`, `index`, `placeholder`), sent by an email step, then
**Wait (Web Form Response)** pauses the run (max 14 days). **Async subflows** return at once; runs that wait on a
form or a long Wait do not count toward the 40-per-workspace concurrency limit.

## Architecture
```
UAR Weekly Dispatcher  (NEW playbook, draft-create; schedule set in the UI when published)
  campaign_key = current quarter (e.g. 2026-Q4), optional input override
  S1 collect access data (mock = uar_mock_data.json; one user now, a list of users later)
  transform -> upsert uar_campaigns, uar_identities, uar_entitlements, uar_review_items, uar_reviews
               (bulk, chunks of 1,000; items upsert never sends decision fields, so answers are kept)
  query uar_reviews: campaign = current AND status != Complete AND no active form
  for each -> start "UAR Workflow - Updated" async (inputs campaign_key, identity_key)

UAR Workflow - Updated  (this playbook, becomes the per-user review; on demand / subflow)
  read this user's review row + open items (Get Records)
  next_stage():  user    -> items with user_decision Pending or No Response
                 manager -> items needing manager review and not yet decided
                 complete
  USER stage:    build form -> New Web Form from JSON -> email user -> Wait (review_window_hours)
                 answered: Keep/Revoke, user_decided_at
                 timeout:  user_decision = No Response, review status = User No Response, STOP
                           (no manager form; the next weekly run sends the form again)
                 then, if any over-privileged item was kept -> MANAGER stage, else Complete
  MANAGER stage: form with only over-privileged items the user kept -> email manager -> Wait
                 Revoke -> final Revoke; Keep + justification -> final Keep;
                 Keep without justification -> sent back with only those items (max 3 times this run)
                 timeout -> manager_decision = No Response, status = Manager No Response, STOP
  upsert items + review row; auto-revocation (S35–S40, reads final_decision); summary
```
- **"A week"**: `review_window_hours` defaults to **160** (6 days 16 h) so a form always expires before the
  next weekly dispatcher run; a full 168 h could race the schedule and skip a week. Adjustable input.
- Non-flagged items the user kept or revoked: `manager_decision = Not Required`, `final_decision` = the user's.
- A new quarter = a new `campaign_key`: every identity gets a fresh review and Pending items.
- Access added mid-quarter: the weekly upsert adds Pending items and reopens that user's review for them only.
- Reviews still open at quarter end stay non-Complete and are listed in the dispatcher summary (overdue).

## Tables (display names slug exactly to the field names)
| Table (slug) | One row per | Unique key |
|---|---|---|
| UAR Campaigns (`uar_campaigns`) | quarter | `campaign_key` |
| UAR Identities (`uar_identities`) | person | `identity_key` (lower-case email) |
| UAR Entitlements (`uar_entitlements`) | distinct permission | `entitlement_key` = `system|scope|type|resource[|level]` |
| UAR Reviews (`uar_reviews`) | campaign × person | `review_key` = `campaign_key|identity_key` |
| UAR Review Items (`uar_review_items`) | campaign × person × permission | `item_key` = `review_key|entitlement_key` |

- **uar_campaigns**: campaign_key, campaign_name, started_at (date), status (Open/Closed), systems (multi-select).
- **uar_identities**: identity_key, display_name, job_title, department, account_enabled, manager_key,
  manager_display_name, aws_principal, github_login, entra_object_id, last_seen_at.
- **uar_entitlements**: entitlement_key, system, scope, permission_type, permission_name,
  resource_identifier, access_level, risk_level, last_seen_at.
- **uar_reviews**: review_key, campaign_key, identity_key, manager_key, status (Not Started / Awaiting User /
  User No Response / Awaiting Manager / Manager No Response / Complete), form_expires_at (date),
  user_form_sent_at, user_responded_at, user_attempts (number), manager_form_sent_at, manager_responded_at,
  manager_attempts (number), items_total, items_flagged, items_open (numbers), last_execution_id.
- **uar_review_items**: item_key, review_key, campaign_key, identity_key, entitlement_key, manager_key, system,
  risk_level, permission_name, permission_type, granted_via, over_privileged, over_privileged_reason
  (long-text), user_decision (Pending/Keep/Revoke/No Response), user_decided_at, manager_review_required,
  manager_decision (Pending/Keep/Revoke/Not Required/No Response), manager_justification (long-text),
  manager_decided_at, final_decision (Pending/Keep/Revoke), remediation_status
  (Not Required/Pending/Revoked/Failed), last_seen_at.

Sizing (README): 2,000 users × 30 = 60k items + 2,000 reviews per quarter ≈ 4 years per items table;
retention (export then prune, or a table per year) is decided before the first production quarter.

## Code
Shared logic is used by two playbooks, so per `CLAUDE.md` it moves to a lib:
- `libs/uar_review/` (package `uar_review`, tests in `libs/uar_review/tests/`):
  - `schema.py`: `TABLES`, `slugify()`, `create_table_spec(slug)`; `python -m uar_review.schema` writes
    `libs/uar_review/tables/<slug>.json` in the create-table skill's `--fields` format.
  - `transform.py`: the existing extractors (`aws_entitlements`, `github_entitlements`, `entra_entitlements`,
    `risk_level`, `reviewed_user`) from `uar_transform`, plus keys and record builders; accepts one user document
    or a list; `quarter_key(date)`; output chunked at 1,000.
  - `review.py`: `next_stage()`, `user_form()`, `apply_user_review()`, `manager_form()`,
    `apply_manager_review()`, `review_status()`. Form field keys `p001…` with a field map back to `item_key`;
    labels like `"⚠ [HIGH] AWS · PowerUser — AWS account 987654321000 (prod-main) · via IAM Identity Center"`.
    Web form response shape is undocumented: parse defensively, pin with a test after the first real run.
- `workspaces/.../uar-workflow-updated/draft/package/` (`uar_transform` -> thin `uar_user_review` entry points)
  and `workspaces/.../uar-weekly-dispatcher/draft/package/` (thin `uar_dispatcher`), each depending on
  `uar-review @ git+https://...@<sha>#subdirectory=libs/uar_review`. Two-step pin: commit + push the lib, then
  the packages, then the Pip Install lines.
- Tests: display names slug to field names; records match table fields/types/options; keys stable across runs
  and distinct across quarters; shared entitlement -> one row; upsert payloads never include decision fields;
  stage machine (user -> manager -> complete; timeouts -> No Response and stop; no manager form when nothing
  flagged was kept; Keep without justification re-asked); dispatcher selection (skips Complete and active forms,
  picks No Response); `quarter_key`; chunking.

## Action YAML I cannot derive
Not in the docs or the repo, and the API cannot list them: **New Web Form from JSON**, **Wait (web form
response)**, plain **Send Email**, **Tables: Get Records**, **Tables: Create or Update Records (In Bulk)**,
**Subflow (async)**. You add one of each (unconfigured) to this draft in the Blink editor; I `pull` and copy
their shape.

## Order of work
0. **First:** copy this plan to `workspaces/joshua-meachum-gmail-com/playbooks/uar-workflow-updated/plan.md`
   (hand-written, not touched by `pull`), headed `# UAR Workflow - Updated` /
   `Status: approved` / `Workspace: joshua-meachum-gmail-com   Branch: draft only`, and commit it.
1. Lib + thin packages + tests + README + table specs; `uv run pytest`, `uv run ruff check .`; commit.
2. You add the placeholder steps in the editor; I `pull` and read them.
3. Dispatcher: `draft-create "UAR Weekly Dispatcher"` (approved by this plan), `pull`, write its `plan.md`.
4. YAML working copies for both playbooks; `draft-validate` until clean.
5. Dry runs shown together: 5 × create table (`--no-defaults`), 2 × `draft-save --dry-run` (names and
   descriptions proposed), `mock push --dry-run` (S1 mock moves to the dispatcher).
6. After your confirmation: create tables (`show` each), you push the branch (pins must be on GitHub),
   draft-saves, `pull`, mock push, delete temp YAML. Offer `blink-playbook-review` on both.

## Verification
Planned checks. What was actually tested, and when: [test.md](test.md) (this playbook) and
[../uar-weekly-dispatcher/test.md](../uar-weekly-dispatcher/test.md).

- pytest + ruff green; coverage above the 85% floor.
- Blink test run of the dispatcher with the mock: 5 tables filled (1 campaign, 1 identity, 18 entitlements,
  1 review, 18 items); one async per-user run starts.
- Per-user run: user form shows 18 fields. Keep all -> manager form with the 8 over-privileged items. Revoke
  all 8 flagged -> no manager form, review Complete. Let the form expire -> items No Response, status
  User No Response; re-running the dispatcher starts the review again. A manager Keep without justification
  is sent back with only that item.
- Re-running the dispatcher in the same quarter keeps 18 items and all recorded decisions.

## Risks
- Maximum fields per web form is undocumented; large users may need paged forms (chunk size in `user_form`).
- Web form response shape and the email/table/subflow action inputs are confirmed only at the first run.
- `single-select`/`date`/`checkbox` field bodies in the create-table skill are unconfirmed.
- Schedule triggers are configured in the UI; the dispatcher is created on demand and scheduled at publish.
