# UAR Weekly Dispatcher: failure, retry and mock testing
Workspace: joshua-meachum-gmail-com   Branch: draft only   Date: 2026-12-10   Draft under test: v22 (v23 after the API test saves below, same YAML)

Branch `feature/test-uar-weekly-dispatcher`. Hand-written; `pull` never touches it. Earlier happy-path tests D1 to D5
are in [../../test.md](../../test.md).

## Summary

| Area | Result |
|---|---|
| Mock states `failed` and `timeout` for S1, S20, S21 pushed to Blink | Done (`mock push`) |
| Live runs of the draft with those mocks | Not possible through the API (L1). Done from the editor tab: U2 to U5 all pass (S1 failed, S1 timeout, S20 failed, S21 failed) |
| `refresh` (S4) with the failure mocks and malformed S1 output | 11 pass: always raises a clear error, nothing written |
| `select` (S22) with error-shaped S20 or S21 output | 2 pass, **2 gaps found** (F1, F2) |
| Retry settings in the YAML | S20 and S21 retry; every other step does not (F3). **A mocked failure does not trigger the retry** (U4, U5), so retries are still untested |
| Package test suite | 29 passed (`uv run pytest .../draft/package/tests`) |
| Failure email | None received for the failed test runs. Owner's conclusion: test runs do not notify on failure (F5) |

## Live-run attempt (L1)

| # | Action | Response |
|---|---|---|
| L0 | `mock push` of `mock_outputs.json` | Rejected first: `output` must be a **string** ("cannot unmarshal object into ... MockOutput.output of type string"). Fixed by storing each output as a JSON string; second push set all 6 states |
| L1a | `draft-save` with S1 `selected_mock_output_state: failed`, then `run --sync` | save OK (draft v23); run `HTTP 400`: "Workflow is inactive and cannot be executed" |
| L1b | `run --body '{"trigger_type":"Draft"}'` | `HTTP 400`: "it doesnt have steps to run". The API runs the **public** version, which does not exist |
| L1c | `draft-save` of the original YAML | Restored. Read back: identical to `draft/playbook.yaml`. Version moved v22 to v23, no content change |

No execution was created, no table was written and no child review started. The API run would need the playbook
published and active, which is a UI step and outside this task, so the live runs below use the editor's Test run.

## Live runs from the Blink UI (recorded with Chrome DevTools)

The API cannot run a draft, so you press **Test run** in the editor tab and the DevTools session records it:
a screencast, the page's network calls, and the execution read back through the API (read-only).
Screencast: `/tmp/claude-1000/s/187066674846/scratchpad/uar-ui-test.mp4` (scratchpad, not kept in the repo).

| # | Draft | Setup | Execution | Result |
|---|---|---|---|---|
| U1 | v23 | S1 mock `completed`, S20 and S21 real, inputs `campaign_key=2027-Q4`, both override emails set | `4103399f-a956-4b06-be7d-b7d2eaf1ad24` | Happy path, not a failure test. 19 steps `Completed` in 13.6 s (S3 Pip Install took 8 s). All five upserts returned `updated`, none `created`: `2027-Q4` already existed from an earlier run. S20 `{"results":[]}`, S21 one row with status `Complete`, so S22 selected 0 and S24 never ran. Print Summary: `Reviews started: 0`. Correct and idempotent. No console errors, no failed network calls. The execution record still showed `Running` after the last step finished (`finished_at` set); likely a UI/record lag |

### Failure runs driven through the editor tab

Claude changed the mock state (S1 in the editor's Mock Output Configuration dialog, S20 and S21 by `draft-save` plus a
page reload), pressed **Test run**, and read each execution back. Screencast:
`/tmp/claude-1000/s/187066674846/scratchpad/uar-ui-test-failures.mp4`. Inputs on every run: `campaign_key=2027-Q4`, both
override emails set. Mock outputs are the ones in `mock_outputs.json`.

| # | Draft | Mock set | Execution | Result |
|---|---|---|---|---|
| U2 | v23 | S1 `failed` | `1a4f796c-9c76-4e7a-8aca-191a8effaac8` and `9cddc0d7-1b69-4d6c-aaa9-218533fce0ef` | Pass. Two independent Draft executions were created for one Test run (cause unknown). Both: S1 `Failed` with `{"error":"Simulated collector failure: Entra ID API returned 503 Service Unavailable"}` after 0.2 s, no other step ran, no table write. Editor banner: "Failed, Error in Step #1". `state` is `Cancelled` or stays `Running` while `state_ui` is `Failed` |
| U3 | v23 | S1 `Time out` | `e3ef6336-01d0-4c2d-b0b4-09eef97123a3` | Pass. A timeout mock is reported as step state `Failed` with the timeout text (0.125 s), not as a separate state. Nothing after S1 ran |
| U4 | v24 | S1 `completed`, S20 `failed` | `a6810530-04a6-47bf-a348-c528cf48af3d` | Pass. S1 to S14 `Completed` (upserts all `updated`), S20 `Failed` with `{"error":"Simulated table query failure: service unavailable","status_code":503}`. **One attempt, no retry**: whole run 10.2 s, so no backoff happened. S21 to S25 did not run, no review started |
| U5 | v25 | S1 `completed`, S21 `failed` | `aaee18a4-8b08-444d-b897-bf972334a0ea` | Pass. S1 to S14 and S20 `Completed`, S21 `Failed` with `{"error":"Simulated table query failure: too many requests","status_code":429}`. One attempt, no retry (10.5 s). S22 to S25 did not run |

After U5 the original draft YAML was saved back (mocks on S20 and S21 off, S1 on `completed`) and read back identical
to `draft/playbook.yaml`. Draft is now v25 with unchanged content.

**Retry result:** the mock short-circuits the step, so a mocked 503 or 429 does **not** exercise the `retry: true`
settings on S20 and S21 (T8). To test the retry itself you need a real 429 or 5xx from the Tables service, or a mock
that supports retries; neither was available.

## Offline tests (fake Blink context)

File: `draft/package/tests/test_failure_behavior.py`. Inputs are the exact strings stored in `mock_outputs.json`.

| # | Step | Input (mock state) | Result |
|---|---|---|---|
| T1 | S4 refresh | S1 `failed` | Pass: `ValueError: no access data ...` |
| T2 | S4 refresh | S1 `timeout` | Pass: same error |
| T3 | S4 refresh | `""`, `None`, HTML body, `[1, 2]`, `{"users": []}`, `{"users": "x"}` | Pass: same error for all 6 |
| T4 | S4 refresh | user document without an email | Pass: `ValueError: a user document has no email` |
| T5 | S1 code | placeholder with mock off | Pass: `NotImplementedError: ... enable the mock output on this step` |
| T6 | S22 select | S20 `failed` (`{"status_code":503,...}`) | Runs, `count: 0` (F1) |
| T7 | S22 select | S21 `failed` (`{"status_code":429,...}`) with 1 open review | Runs, `count: 1` (F2) |
| T8 | YAML | S20 and S21 retry config | Pass: `retry: true`, 3 retries, exponential, on `429` and `500-599` |
| T9 | YAML | S1, S3, S4, S10 to S14, S22, S24 | No retry (F3) |
| T10 | mocks | `mock_outputs.json` has the 3 S1 states and a failed state for S20 and S21 | Pass |

## Expected live behaviour (confirmed by U2 to U5, except the retry)

| Mock | Expected |
|---|---|
| S1 `failed` or `timeout` | Run ends Failed at S1. S2 to S25 do not run, no table write, no review started |
| S1 `completed`, S20 `failed` | S1 to S9 run (idempotent upserts), the run fails at S20 on the first attempt (no retry with a mock, U4). S22 to S24 do not run |
| S21 `failed` | Same as S20 |

## Findings

- **F1: `select` hides a failed S20.** If S20 gives an error-shaped output instead of failing the step, `select`
  treats it as "no open reviews" and the run reports `Reviews started: 0` as a success. Normally Blink stops the
  run at a failed step, so this needs an output that is not a failure (for example a 200 with an error body).
- **F2: `select` ignores a failed S21.** An error-shaped S21 looks like "no review rows", so a review whose form is
  still waiting would be started again and the user would get a second form. Same precondition as F1. Suggested fix:
  `select` raises when an input has no `results` list.
- **F3: no retry on S3 (Pip Install) or the table upserts (S10 to S14), and none on the subflow start S24.** A
  transient GitHub or Tables error fails the run. The upserts are idempotent, so retry is safe there. A retry on
  S24 could start a second review, so leave it off.
- **F4: the mock API takes strings only.** Store failed and timeout outputs as JSON strings in `mock_outputs.json`.
- **F5: no failure email arrived for the failed test runs (U2 to U5).** Observed by the tester: S1 failed and no email
  came. The owner concludes that **test runs do not notify on failure**. The docs do not state it, so the evidence is:
  - The draft record has `notification_emails` set to the owner's address, and `playbook_to_run_on_error` is empty
    (no error-handler workflow). So the email setting exists on the draft, and nothing else would send a message.
  - Blink's docs describe **Notify on error** and **Run workflow on error** as settings on the Workflow Overview
    page of a **published** workflow (docs.blinkops.com: "Monitoring workflows health" and "Run Workflow on
    Workflow Failure"). They do not say whether editor **Test run** executions (`trigger_type: Draft`) send them.
  - A mocked failure might also be skipped. Nothing here separates the two causes.
  - **Consequence:** the draft tests cannot show that a real failure alerts anyone. Do not rely on a test run to
    check alerting. After publishing, check that Notify on error is on and has the right address. Then force one
    real failure, for example by running with the S1 mock off (the placeholder raises `NotImplementedError`), and see
    whether the email arrives. Until then alerting is untested, and a weekly failure could pass unnoticed.

Nothing in the playbook or the package was changed to fix these; they are for you to decide.
