# UAR Weekly Dispatcher: test record
Workspace: joshua-meachum-gmail-com   Branch: draft only

This file lists what was tested, when, against which draft version, and the result. It is written by hand and
`pull` never touches it. Add a row to the log for each test, newest last. Design: [plan.md](plan.md). Per-user
review tests: [../uar-workflow-updated/test.md](../uar-workflow-updated/test.md).

All runs use the mock access data on S1 (one user, `emma.wilson@example.com`: 18 permissions, 8 over-privileged),
with the user and manager override emails set.

## Test log

| # | Date (UTC) | Draft | Test | Execution | Result |
|---|---|---|---|---|---|
| D1 | 2026-12-10 15:11 | v17 | Refresh the tables for 2026-Q4 while a review run is still open | `3b24711d-a054-4bc1-a983-4ac5b16fedf9` | Pass. 1 campaign, 1 identity, 18 entitlements, 1 review, 18 items (8 over-privileged). 0 reviews started: the open review was skipped. |
| D2 | 2026-12-10 | v17 | Run again in the same campaign (idempotent) | – | Pass. No duplicate rows; recorded decisions kept. |
| D3 | 2026-12-10 | v17 | Reset by deleting only the UAR Reviews row | – | No review started. Expected, see [Resetting for another test run](#resetting-for-another-test-run). |
| D4 | 2026-12-10 15:20 | v17 | Reset by deleting the UAR Review Items and UAR Reviews rows, then run | `7159e205-4823-41bb-828f-99e1101952b0` | Pass. 1 review selected; S24 started child `9c8e35fa-7f95-4349-8732-1db59bb0130c` (draft run) with every input. |
| D5 | 2026-12-10 15:38 | v17 | New campaign key `2027-Q1` (input override), no table cleared | `349435dd-4abf-40b1-9164-5cbbd3fc81ef` | Pass. Started child `5c568633-632f-4a3c-b062-9d6dd6349756`; 18 new `2027-Q1` items beside the 18 `2026-Q4` items, which were unchanged. |

Not tested yet:
- A form that times out (No Response), and the next weekly run sending it again.
- More than one user in the mock data.
- The weekly schedule. It is set in the Blink UI at publish.

## Known issues found while testing

- **Subflow step S24 reports "required parameters are missing"** with "Use draft version in edit mode" on. Worked
  around with two temporary inputs (`aws_region`, `user_name`). See
  [docs/bugs/sub_flow_input_required.md](../../../../docs/bugs/sub_flow_input_required.md).

## Resetting for another test run

Deleting the row in **UAR Reviews** alone does **not** start a new review (D3). A review is started only when one of
its rows in **UAR Review Items** has `final_decision = Pending`. The weekly upsert never sends decision fields, so
answers already recorded on the items survive, and the items stay closed.

To test again in the **same campaign**:
1. Cancel any UAR Workflow - Updated run that is still waiting on a form. Otherwise it writes its rows back when
   it is answered or expires.
2. Delete the user's rows in **UAR Review Items** *and* **UAR Reviews**. Deleting only the items should also work,
   because the upsert recreates them and the table defaults `final_decision` to Pending. Only deleting both has
   been tried.
3. Run the dispatcher. It recreates the rows and starts one review per user.

Or use a **new campaign key** (D5). No table needs clearing: the new campaign's review and item keys are new, so
every item is created as Pending, and the earlier campaign's rows stay as they are.
