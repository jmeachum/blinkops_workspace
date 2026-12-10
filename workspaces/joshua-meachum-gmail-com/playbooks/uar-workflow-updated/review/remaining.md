# Remaining review items: UAR Workflow - Updated (draft v36)

Hand-written. Source: `draft/review/review.md` (generated; 0 errors, 0 warnings, 7 info, 5 suppressed).
Done in this pass: notification email set, six table reads given retries (v35), OP-DUPLICATE suppressed in `review.json`.

## Warning
- None. The S25 `EH-LOOP-EMPTY` warning was fixed in draft v36 (`value_or_default(..., [])`).

## Info
- **OP-UNUSED-INPUT:** `aws_region`, `enable_auto_revocation`, `manager_override_email`, `user_name`, `user_override_email` are never read. Remove them, or wire them up. `enable_auto_revocation` is the one to check.
- **SC-LOOP-RUNNER / SC-LOOP-STEPS, S25:** 7 connector steps and 16 steps per item, so about 294 items before the 5000-step limit. Batch the work or move the loop body into a subflow.

## Notes
- The notification email only shows in the repo after `pull --no-commit`: changing it does not create a Blink version. A normal `pull` does not commit it.
- Recorded failures from older versions (email approval step, escalation `To`, final report) are not repeated in v35 findings. Test-run v35 and re-run `observe` to confirm.
- Not judged by the rules: whether timeout defaults are the safe answer, whether destructive steps need an approval, whether writes are retry-safe.
