# uar_transform

Python for the **UAR Workflow - Updated** draft. The workflow's collector step (S1) outputs one document with
`aws`, `github` and `entra` blocks (mocked by [../uar_mock_data.json](../uar_mock_data.json)). The Run Python step
calls `main(context)`, which turns it into one record per permission and prints:

```json
{"user": {...}, "manager": {...}, "summary": {"total": 18, "over_privileged": 8, ...}, "records": [...]}
```

`records` is a JSON array ready for the Tables actions **Add Records** (JSON format) or **Create or Update Records
(In Bulk)** with `record_id` as the Unique Key. Every record has the same set of fields, as the bulk actions require.

## UAR table

Create the table in the Blink UI (the API has no call that creates a table) with these fields. Field types cannot be
changed after a field is created. `transform` fields are in every record from the transform; `review` fields are
filled later by the review (the two `*_decision` fields start as `Pending`, the timestamps are left out because an
empty date is not a valid value).

| Field (unique name) | Display name | Type | Options / default | Filled by | Notes |
|---|---|---|---|---|---|
| `record_id` | Record ID | text | unique values | transform | Unique key per review and permission; use it as the Unique Key for bulk create-or-update. |
| `review_id` | Review ID | text |  | transform | Blink execution id of the review run. |
| `review_date` | Review Date | date |  | transform |  |
| `user_email` | User Email | text |  | transform |  |
| `user_display_name` | User | text |  | transform |  |
| `user_job_title` | Job Title | text |  | transform |  |
| `user_department` | Department | text |  | transform |  |
| `manager_email` | Manager Email | text |  | transform |  |
| `manager_display_name` | Manager | text |  | transform |  |
| `system` | System | single-select | AWS, GitHub, Entra ID | transform |  |
| `scope` | Scope | text |  | transform | AWS account, GitHub organization or Entra tenant the permission applies to. |
| `permission_type` | Permission Type | single-select | AWS IAM Group Policy, AWS IAM Inline Policy, AWS IAM User Policy, AWS Identity Center Permission Set, GitHub Org Role, GitHub Team, GitHub Repository, Entra Group, Entra Directory Role, Entra App Role | transform |  |
| `permission_name` | Permission | text |  | transform |  |
| `permission_identifier` | Permission Identifier | text |  | transform | ARN, id or slug of the permission in its system. |
| `access_level` | Access Level | text |  | transform |  |
| `granted_via` | Granted Via | text |  | transform |  |
| `risk_level` | Risk Level | single-select | HIGH, MEDIUM, LOW | transform |  |
| `over_privileged` | Over-Privileged | checkbox |  | transform |  |
| `over_privileged_reason` | Over-Privileged Reason | long-text |  | transform |  |
| `user_decision` | User Decision | single-select | Pending, Keep, Revoke (default Pending) | review | The user's keep or revoke decision for this permission. |
| `user_decided_at` | User Decided At | date |  | review |  |
| `manager_decision` | Manager Decision | single-select | Pending, Keep, Revoke (default Pending) | review | The manager's keep or revoke decision for this permission. |
| `justification_required` | Justification Required | checkbox |  | transform | True for over-privileged access: a manager who keeps it must give a justification. |
| `manager_justification` | Manager Justification | long-text |  | review | Why the manager keeps over-privileged access. |
| `manager_decided_at` | Manager Decided At | date |  | review |  |

Rules for the review fields:
- `user_decision` and `manager_decision`: keep or revoke, per permission.
- `manager_justification` is needed when `justification_required` is true (the permission is over-privileged) and
  the manager decides `Keep`.

The source of truth is `TABLE_FIELDS` in `uar_transform/__init__.py`; the tests check every record against it.
