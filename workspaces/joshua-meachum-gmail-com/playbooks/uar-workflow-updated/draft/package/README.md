# uar_user_review

Run Python entry points for the per-user run of **UAR Workflow - Updated**. The logic is in the
[uar_review lib](../../../../../../libs/uar_review/README.md), which this package depends on (pinned by commit
SHA in `pyproject.toml`). The design is in [../../plan.md](../../plan.md).

| Function | Called after | Returns (printed as the step output) |
|---|---|---|
| `start(context, review_rows, item_rows)` | Get Records of this user's review and items | `stage` (`user`/`manager`/`complete`), the web form (`form`, `field_map`, `header`, `description`), emails |
| `form_sent(context, review, stage)` | the form link is emailed | review row update: status, `form_expires_at`, attempts |
| `after_user(context, items, response, field_map, timed_out)` | Wait for the user's form | item updates (bulk upsert), review update, next `stage`, `stop` |
| `after_manager(context, items, response, field_map, timed_out, attempt)` | Wait for the manager's form | same, plus `resend` when a Keep lacks a justification |

Workflow inputs: `campaign_key`, `identity_key`, `review_window_hours` (default 160, so a form expires before the
next weekly dispatcher run).
