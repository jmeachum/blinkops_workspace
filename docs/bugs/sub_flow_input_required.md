# Subflow step reports "required parameters are missing" when "Use draft version in edit mode" is on

Status: workaround confirmed (2026-12-10): editor warning cleared, and S24 starts the draft subflow with the new inputs
Found: 2026-12-10
Workspace: joshua-meachum-gmail-com

## Summary

The **UAR Weekly Dispatcher** draft (`cad54fed-3f5d-4384-b8b7-5c1b15a6164d`) starts **UAR Workflow - Updated**
(`78f1875e-4639-48ba-a241-3897e067221c`) as an async subflow (step `S24`, "Start UAR Workflow - Updated (async)").
**Use draft version in edit mode** is turned on for that step (`run_draft: true`).

The editor still reports **"required parameters or connections are missing"** on the dispatcher, even though:
- every input the **draft** subflow declares is set on `S24`; and
- each one has a value.

The two inputs it wants are **required in the published version** of the subflow but **were removed from its
draft**. Two editor behaviours combine here:
- The step can only set inputs that the subflow's **draft** declares, because that is what `run_draft` runs.
- The **required** check uses the **published** version's required inputs.

So until the draft is published, the step has to set inputs the draft no longer has, which it cannot do. The
warning cannot be cleared without changing the subflow's draft.

The subflow's latest draft has not been published yet because some of its tests are failing. Until it is, the
published version's input list is the one the editor uses for the check.

## Versions

| Playbook | Branch | Version | Repo commit |
|---|---|---|---|
| UAR Weekly Dispatcher | draft | v12 (bug seen), v13–v16 (attempt 1), v17 (attempt 2, works) | `8970b34` … `0ed4103`, `d47f097` |
| UAR Workflow - Updated | draft | v30 (bug seen), v31 (attempt 2) | `777db46`, `9cbd236` |
| UAR Workflow - Updated | public | v4 | (published, unchanged) |

## The subflow step (dispatcher draft v12)

```yaml
id: S24
name: Start UAR Workflow - Updated (async)
action: automations.78f1875e-4639-48ba-a241-3897e067221c
configuration:
  run_async: true
  run_draft: true            # "Use draft version in edit mode"
  subflow_future_schedule_time: '{{ Now() }}'
inputs:
  campaign_key: '{{steps.S23.item.campaign_key}}'
  enable_auto_revocation: false
  identity_key: '{{steps.S23.item.identity_key}}'
  manager_override_email: '{{inputs.manager_override_email}}'
  review_window_hours: '160'
  user_override_email: '{{inputs.user_override_email}}'
```

## Subflow inputs: published vs draft

| Input | Published v4 | Draft v30 | Set on S24 |
|---|---|---|---|
| `aws_region` | **required** (default `us-east-1`) | removed | no |
| `user_name` | **required** | removed | no |
| `escalation_email` | optional | removed | no |
| `campaign_key` | absent | **required** | yes |
| `identity_key` | absent | **required** | yes |
| `review_window_hours` | absent | optional (default `160`) | yes |
| `enable_auto_revocation` | optional | optional | yes |
| `user_override_email` | optional | optional | yes |
| `manager_override_email` | optional | optional | yes |

Only the required inputs of the **published** version (`aws_region`, `user_name`) are missing from `S24`. Every
input of the draft is present.

## Steps to reproduce

1. Publish a playbook (A) that has required inputs X and Y.
2. In A's draft, remove X and Y and add new required inputs P and Q. Do not publish.
3. In playbook B, add a subflow step for A, and turn on **Use draft version in edit mode**.
4. Set P, Q and every optional input of the draft on the step.
5. **Expected:** the step is valid, because the draft it runs needs only P and Q.
   **Actual:** B shows "required parameters or connections are missing".

## Related observations

- Turning on **Use draft version in edit mode** in the UI **dropped two of the step's inputs**
  (`campaign_key`, `identity_key`). They were restored with `draft-save` in dispatcher draft v10 (`cc3dfc0`).
- A subflow must be **active** to be listed and to run (`subflow: could not find action` while it was inactive).

## Workaround test

### Attempt 1: add the inputs only on the dispatcher step (did not work)

`aws_region` and `user_name` were added to `S24` only. **This is not valid.** A subflow step can only set inputs
that the subflow version it uses declares, and with `run_draft` that is the draft, which no longer has them. The
editor dropped them again on the next autosave.

| Dispatcher version | Commit | Change to S24 |
|---|---|---|
| v13 | `123a41a` | `aws_region` added in the editor (autosave) |
| v14 | `f22ba75` | `aws_region` removed again (autosave) |
| v15 | `5ba3fa3` | `aws_region` and `user_name` added with `draft-save` |
| v16 | `0ed4103` | both removed by the editor (autosave) |

### Attempt 2: declare the inputs on the subflow's draft first (works)

The inputs have to exist on **UAR Workflow - Updated** before the dispatcher step can set them. They were added
back to its draft as **optional, unused** inputs in **draft v31** (`9cbd236`, "Test: temporary aws_region and
user_name inputs"):

```yaml
  aws_region:
    default: us-east-1
    display_name: AWS Region (temporary, unused; see docs/bugs/sub_flow_input_required.md)
    index: 7
    required: false
    type: text
  user_name:
    display_name: IAM User Name (temporary, unused; see docs/bugs/sub_flow_input_required.md)
    index: 8
    required: false
    type: text
```

The two inputs then showed up on `S24` in the dispatcher editor. Dispatcher **draft v17** (`d47f097`, autosave)
sets them:

```yaml
  aws_region: us-east-1      # filled from the input's default
  user_name: bug             # placeholder value typed in the editor
```

**Result (2026-12-10):**
- [x] The two inputs can be set on `S24`, and the editor keeps them.
- [x] The warning is gone. Before a value was typed in, the editor flagged **IAM User Name** as missing, even though
  draft v31 marks `user_name` as `required: false`. It is required in published v4. `aws_region` was not flagged
  because its default filled it in. This confirms that the **required check uses the published version**.
- [x] A test run from the playbook editor started: execution `3b24711d-a054-4bc1-a983-4ac5b16fedf9` (15:11 UTC).
  All 19 steps that ran completed. It refreshed the tables (1 identity, 18 entitlements, 18 items, 8 over-privileged).
- [x] **S24 starts the draft subflow with the new inputs.** The first run (above) selected 0 reviews, so `S24` did
  not run. The prior run's rows were then cleared from **UAR Review Items** and **UAR Reviews**, and the dispatcher
  was run again: execution `7159e205-4823-41bb-828f-99e1101952b0` (draft run #7, 15:20 UTC).
  - `S22` selected 1 review (`2026-Q4|emma.wilson@example.com`), and `S25` reported "Reviews started: 1".
  - `S24` completed and started child run `9c8e35fa-7f95-4349-8732-1db59bb0130c` (UAR Workflow - Updated,
    draft run #32, `async_parent_execution_id` = the dispatcher run).
  - The child received every input, including the two temporary ones: `campaign_key: 2026-Q4`,
    `identity_key: emma.wilson@example.com`, `review_window_hours: "160"`, `enable_auto_revocation: false`,
    both override emails, `aws_region: us-east-1` and `user_name: bug`.
  - The child is paused at `S13` "Wait for User Review", waiting for the web form, as expected. Its earlier steps
    completed.

**Clean-up:** once UAR Workflow - Updated's draft is published, remove the two inputs from `S24` first and then
from the subflow. The order matters, because the step cannot set inputs the subflow does not declare.

The same applies to `enable_auto_revocation`. UAR Workflow - Updated draft v33 (`de3a318`) removed the
auto-revocation steps, but the input stays declared, unused, while `S24` still sets it. Remove it from `S24`
first, then from the subflow, at the same time as the other two.

## Still to confirm

- Whether a run of the dispatcher actually fails while the warning shows, or whether only the editor complains.
- Whether publishing the subflow clears the warning without editing `S24`.
