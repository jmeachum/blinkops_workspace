# UAR Workflow - Updated: test record
Workspace: joshua-meachum-gmail-com   Branch: draft only

This file lists what was tested, when, against which draft version, and the result. It is written by hand and
`pull` never touches it. Add a row to the log for each test, newest last. Design: [plan.md](plan.md). Dispatcher
tests, and how to reset the tables between tests:
[../uar-weekly-dispatcher/test.md](../uar-weekly-dispatcher/test.md).

All runs were started by the UAR Weekly Dispatcher as async draft runs, for `emma.wilson@example.com` (18
permissions, 8 over-privileged), with the user and manager override emails set.

## Test log

| # | Date (UTC) | Draft | Test | Execution | Result |
|---|---|---|---|---|---|
| U1 | 2026-12-10 15:21 | v31 | User email shows the form link and the permissions table | `9c8e35fa-7f95-4349-8732-1db59bb0130c` | Pass. The table is in the email. Gmail hides it behind "•••" (trimmed content) when an earlier email in the same conversation had the same table, so it can look missing. |
| U2 | 2026-12-10 15:21 | v31 | User keeps all 18 → manager form lists only the 8 over-privileged items | `9c8e35fa-7f95-4349-8732-1db59bb0130c` | Pass. 10 items not flagged: manager "Not Required", final Keep. |
| U3 | 2026-12-10 | v31 | Manager revokes 7 and keeps 1 **without** a justification → asked again for that item only; keeps it with a reason | `9c8e35fa-7f95-4349-8732-1db59bb0130c` | Pass. Second form listed only `acme-corp/infra-prod`. Final: 7 Revoke (remediation Pending), 1 Keep with justification. Review Complete, 0 open items. Found issues F1 and F2. |
| U4 | 2026-12-10 15:38 | v31 | Campaign `2027-Q1`: user revokes all 8 HIGH (the over-privileged ones), keeps 7 MEDIUM and 3 LOW → no manager review | `5c568633-632f-4a3c-b062-9d6dd6349756` | Pass. Stage after user review: complete. No manager form; all 18 items manager "Not Required". |
| U5 | 2026-12-10 15:50 | v32 | Campaign `2027-Q2`: user revokes 7 over-privileged items and keeps 1 (`acme-corp/infra-prod`); manager keeps it without a justification, is asked again, keeps it with one. Re-test of F1 and F2 | `638daf07-23b4-4521-b399-bc7325201761` | Pass. Review row `manager_attempts: 2`, status Complete, 0 open items. Print Summary shows the status, attempts, decision counts (final: Keep 11, Revoke 7; 7 awaiting revocation) and each over-privileged item with its justification. |
| U6 | 2026-12-10 16:06 | v34 | Campaign `2027-Q3`: forms prefilled by risk; user submits the defaults unchanged | `1f087810-f5ba-4562-b3fc-d71f2b7bc13e` | Pass. The form showed the defaults already selected: Revoke on the 8 HIGH items, Keep on 7 MEDIUM and 3 LOW. Recorded as such; no over-privileged item kept, so no manager review or email (all 18 manager "Not Required"). |
| U7 | 2026-12-10 16:09 | v34 | Campaign `2027-Q4`: user changes 2 HIGH items to Keep; manager revokes one and keeps the other without a justification, is asked again for that one only, keeps it with a justification | `8ba27fec-d2fe-4b66-ba8e-4ae76683992e` | Pass. Manager form listed the 2 kept items; follow-up email had only `acme-corp/infra-prod`. Final: Keep 11, Revoke 7 (Security Admins revoked by the manager), justification recorded. Review Complete, `manager_attempts: 2`; summary correct. Both manager forms showed Revoke prefilled (checked by eye). |
| U8 | 2026-12-10 19:43 | v36 | Clean run, campaign `2027-Q5`, started from the dispatcher test run: user submits the prefilled defaults unchanged. Re-test after the S25 `value_or_default` fix and the table-read retries (v35) | `c436be32-0639-4021-9e5d-8f033931ca4b` (dispatcher `fc6e14da-ed2b-4211-941b-acfbc8b442e1`) | Pass. All 25 recorded steps Completed. Summary: Status Complete, 0 of 18 open, user attempts 1, manager attempts 0, Keep 10 / Revoke 8, manager Not Required 18, 8 awaiting revocation. No manager form, so the S25 loop was not entered; the manager path is not re-tested on v36. |

Not tested yet:
- A user form that times out (No Response) or a manager form that times out.
- The manager asked three times without a justification (the item becomes No Response).

## Issues found while testing

| # | Found in | Issue | Status |
|---|---|---|---|
| F1 | U3 | `manager_attempts` on the review row stayed 1 after the manager form was sent twice. Each send wrote the count read at the start of the manager stage plus one. | Fixed in draft v32 (`309f4d2`): `4d3ecda` (lib), `c0cdda6` (package); S30 passes the attempt number. Verified in U5. |
| F2 | U3 | The run summary (S46) stopped after the user stage. It showed nothing about the manager's decisions or the final status. | Fixed in draft v32 (`309f4d2`): S49–S51 read the final rows and build the summary. Verified in U5. |
| F3 | Dispatcher | Subflow inputs: temporary `aws_region` and `user_name` inputs (added in v31) until this draft is published. | See [docs/bugs/sub_flow_input_required.md](../../../../docs/bugs/sub_flow_input_required.md). |
| F4 | – | The auto-revocation steps (S42–S45) only printed a note; the removal actions were never built. | Removed in draft v33 (`de3a318`). The `enable_auto_revocation` input is kept, unused, for the reason in F3. Revoked items stay `remediation_status: Pending`. |
