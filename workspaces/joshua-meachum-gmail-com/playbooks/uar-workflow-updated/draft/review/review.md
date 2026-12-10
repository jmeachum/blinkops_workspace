# Review: UAR Workflow - Updated (draft)

- Playbook: `uar-workflow-updated`, id `78f1875e-4639-48ba-a241-3897e067221c`, on_demand, 45 steps
- Branch reviewed: `draft`, Blink version 35
- Recorded runs: 36 executions, observed 2026-12-10T19:38:15Z
- Compared with: workspaces/joshua-meachum-gmail-com/playbooks/uar-workflow-updated/public

**0 error(s), 1 warning(s), 7 info**, 5 suppressed

## Warn

| Step | Rule | Category | Finding | Fix |
|---|---|---|---|---|
| S25 Manager Review (asked again when a justification is missing) | **NEW** `EH-LOOP-EMPTY` | error-handling | items `{{steps.S21.output.manager_attempts}}` has no fallback; an empty or missing list failed a loop with TemplateEngineEmptyEvaluationErr (observed). | Use {{value_or_default(<expr>, [])}} or check len() in a condition first. |

## Info

| Step | Rule | Category | Finding | Fix |
|---|---|---|---|---|
| input aws_region | **NEW** `OP-UNUSED-INPUT` | optimization | Input `aws_region` is never read by any step. | Remove it or wire it up (a typo in the reference?). |
| input enable_auto_revocation | **NEW** `OP-UNUSED-INPUT` | optimization | Input `enable_auto_revocation` is never read by any step. | Remove it or wire it up (a typo in the reference?). |
| input manager_override_email | **NEW** `OP-UNUSED-INPUT` | optimization | Input `manager_override_email` is never read by any step. | Remove it or wire it up (a typo in the reference?). |
| input user_name | **NEW** `OP-UNUSED-INPUT` | optimization | Input `user_name` is never read by any step. | Remove it or wire it up (a typo in the reference?). |
| input user_override_email | **NEW** `OP-UNUSED-INPUT` | optimization | Input `user_override_email` is never read by any step. | Remove it or wire it up (a typo in the reference?). |
| S25 Manager Review (asked again when a justification is missing) | **NEW** `SC-LOOP-RUNNER` | scaling | 7 runner/connector step(s) run once per item (S28, S30, S31, S32, S34, S36, S38). | Batch the work: one Python step or bulk API call for all items. |
| S25 Manager Review (asked again when a justification is missing) | **NEW** `SC-LOOP-STEPS` | scaling | 16 step(s) per item: about 294 items before the 5000 completed-steps limit stops the run. | Batch items or move the body into a subflow. |

## Fixed since the published version

- `EH-RETRY-NONE` [S1 Get IAM User Details] aws.IAM_GetUser is a read with no retry (mock output is on, so it was never called for real in tests).
- `EH-RETRY-NONE` [S2 Get User Effective Permissions] aws.GetUserEffectivePermissions is a read with no retry (mock output is on, so it was never called for real in tests).
- `EH-RETRY-NONE` [S3 Get IAM Identity Center User] aws-sso.GetUser is a read with no retry (mock output is on, so it was never called for real in tests).
- `OP-PY-LONG` [S5 Parse and Categorize Permissions] 75 lines of inline Python (limit 30): untested and duplicated across draft/public.
- `EH-ASK-DEFAULT` [S7 Send Consolidated User Review Email] default_timeout_response `No Response` is not one of the Answers ['Approve All', 'Review Individual']; on timeout Blink completes the step with this value and continues, down a path no condition expects.
- `EH-LOOP-EMPTY` [S10 Loop Through Permissions for Individual Review] items `{{variables.all_permissions}}` has no fallback; an empty or missing list failed a loop with TemplateEngineEmptyEvaluationErr (observed).
- `SC-LOOP-STEPS` [S10 Loop Through Permissions for Individual Review] 3 step(s) per item: about 1250 items before the 5000 completed-steps limit stops the run.
- `SC-LOOP-RUNNER` [S10 Loop Through Permissions for Individual Review] 1 runner/connector step(s) run once per item (S12).
- `EH-ASK-DEFAULT` [S11 Ask Individual Permission Decision] default_timeout_response `No Response` is not one of the Answers ['Keep', 'Revoke']; on timeout Blink completes the step with this value and continues, down a path no condition expects.
- `SC-LOOP-ASK` [S11 Ask Individual Permission Decision] Inside loop S10: one approval per item, answered one after another; N items means N emails and up to N x timeout of waiting.
- `EH-ASK-DEFAULT` [S17 Send Consolidated Manager Review Email] default_timeout_response `Keep` is not one of the Answers ['Approve All', 'Review Individual']; on timeout Blink completes the step with this value and continues, down a path no condition expects.
- `EH-LOOP-EMPTY` [S20 Loop Through Permissions for Manager Review] items `{{variables.user_decisions}}` has no fallback; an empty or missing list failed a loop with TemplateEngineEmptyEvaluationErr (observed).
- `SC-LOOP-STEPS` [S20 Loop Through Permissions for Manager Review] 3 step(s) per item: about 1250 items before the 5000 completed-steps limit stops the run.
- `SC-LOOP-RUNNER` [S20 Loop Through Permissions for Manager Review] 1 runner/connector step(s) run once per item (S22).
- `SC-LOOP-ASK` [S21 Ask Manager Permission Decision] Inside loop S20: one approval per item, answered one after another; N items means N emails and up to N x timeout of waiting.
- `OP-PY-LONG` [S27 Detect Conflicts and Generate Audit Log] 33 lines of inline Python (limit 30): untested and duplicated across draft/public.
- `OP-DEBUG-PRINT` [S44 Print] Print step with a default/debug name.
- `OP-DEBUG-PRINT` [S45 Print] Print step with a default/debug name.
- `EH-ASK-TO` [S31 Escalate Conflicts to Escalation Contact] `To` is `inputs.escalation_email`, which is optional with no default; left blank the step fails with 'Input parameter "To" was not provided' (observed).
- `EH-ON-ERROR` [settings] on_demand: no 'Run workflow on error' and no 'Notify on error' email; unless the workspace has a default error handler, a failed run alerts nobody.
- `TO-WAIT` [playbook] Approvals can hold this run pending for up to 7200 min (5 days) plus 2880 min (2 days) per loop item. Pending time does not count toward the execution timeout.
- `TO-PENDING` [playbook] With every approval timing out, about 12 loop item(s) exhaust the 30-day pending cap and the run is terminated.
- `TO-OBS-NEAR` [S10 Loop Through Permissions for Individual Review] Longest recorded run 98.6 s of an effective 60 s timeout.
- `TO-OBS-NEAR` [S11 Ask Individual Permission Decision] Longest recorded run 86.0 s of an effective 60 s timeout.
- `OB-FAILURES` [S17 Send Consolidated Manager Review Email] Failed in 1 of 14 recorded runs: other x1.
- `TO-OBS-NEAR` [S20 Loop Through Permissions for Manager Review] Longest recorded run 104.3 s of an effective 60 s timeout.
- `TO-OBS-NEAR` [S25 Mark All as Approved by Manager] Longest recorded run 100.7 s of an effective 60 s timeout.
- `TO-OBS-NEAR` [S31 Escalate Conflicts to Escalation Contact] Longest recorded run 194.5 s of an effective 60 s timeout.
- `OB-FAILURES` [S31 Escalate Conflicts to Escalation Contact] Failed in 1 of 13 recorded runs: missing_input x1.
- `OB-FAILURES` [S41 Generate Final Summary Report] Failed in 1 of 10 recorded runs: python:AttributeError x1.

## Suppressed by `review/review.json`

- `OP-DUPLICATE` [S19]: Intentional: re-reads the table after a change to get fresh data
- `OP-DUPLICATE` [S20]: Intentional: re-reads the table after a change to get fresh data
- `OP-DUPLICATE` [S33]: Intentional: same wait as S13, re-used for the manager stage
- `OP-DUPLICATE` [S49]: Intentional: re-reads the table after a change to get fresh data
- `OP-DUPLICATE` [S50]: Intentional: re-reads the table after a change to get fresh data

---
Generated by `blink-playbook-review check --write`. Do not edit; intentional findings go in `review/review.json`.
