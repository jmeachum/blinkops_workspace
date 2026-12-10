# Remaining review items: UAR Workflow - Updated (draft v35)

Hand-written. Source: `draft/review/review.md` (generated; 0 errors, 1 warning, 7 info, 5 suppressed).
Done in this pass: notification email set, six table reads given retries (v35), OP-DUPLICATE suppressed in `review.json`.

## Warning
- **EH-LOOP-EMPTY, S25 Manager Review:** loop items `{{steps.S21.output.manager_attempts}}` have no fallback. Use `{{value_or_default(..., [])}}` or check `len()` first.

## Info
- **OP-UNUSED-INPUT:** `aws_region`, `enable_auto_revocation`, `manager_override_email`, `user_name`, `user_override_email` are never read. Remove them, or wire them up. `enable_auto_revocation` is the one to check.
- **SC-LOOP-RUNNER / SC-LOOP-STEPS, S25:** 7 connector steps and 16 steps per item, so about 294 items before the 5000-step limit. Batch the work or move the loop body into a subflow.

## Notes
- The notification email only shows in the repo after `pull --no-commit`: changing it does not create a Blink version. A normal `pull` does not commit it.
- Recorded failures from older versions (email approval step, escalation `To`, final report) are not repeated in v35 findings. Test-run v35 and re-run `observe` to confirm.
- Not judged by the rules: whether timeout defaults are the safe answer, whether destructive steps need an approval, whether writes are retry-safe.
- Do not publish before the S25 warning is fixed.
