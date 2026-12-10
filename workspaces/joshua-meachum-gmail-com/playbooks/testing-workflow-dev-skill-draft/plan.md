# Testing workflow-dev-skill
Status: built (draft v2; verified by a run, 3 of 3 steps completed)
Workspace: joshua-meachum-gmail-com   Branch: draft only

## Context
A throwaway workflow to exercise the new `blink-workflow-dev` skill end to end: plan -> `create` -> `pull` ->
draft development -> package from this repo. Success = a manual run prints `This worked` from a Python step whose
code comes from a package in this repo, not from inline YAML.

- Slug: `testing-workflow-dev-skill-draft` (created draft-only with `draft-create`)
- Trigger: manual (`automation_type: on_demand`), no inputs
- Connections/secrets: none (unless the repo is private, see Risks)

## Flow
| Step | Action | What it does | Failure handling |
|---|---|---|---|
| S1 Pip Install | Blink pip-install / `core.bash` `pip install` (confirm exact action in BlinkOps docs) | Installs `git+https://github.com/jmeachum/blinkops_workspace.git@<sha>#subdirectory=workspaces/joshua-meachum-gmail-com/playbooks/testing-workflow-dev-skill-draft/draft/package` | Fail the run on non-zero exit; no retry needed for a test |
| S2 Run Python (`core.pythonV2`) | `from testing_workflow_dev_skill import main` then `main(context)` | Package prints `This worked` | Exception fails the step |

## Python package (hand-written, `draft/package/`)
```
draft/package/pyproject.toml          name testing-workflow-dev-skill, no dependencies
draft/package/testing_workflow_dev_skill/__init__.py   def main(context): print("This worked")
draft/package/tests/test_main.py      uses blink_context.make_context, asserts capsys == "This worked\n"
```
Lives under the playbook folder, which only exists after `pull`, so it is added after the create step.

## Skill change (done)
Update `.claude/skills/blink-workflow-dev/SKILL.md`: the plan file goes in `workspaces/<ws>/playbooks/<slug>/plan.md`
(not `workspaces/<ws>/plans/`), copied in right after `create` + `pull`; the slug is the one the sync tool produced.
Until approval, the draft plan lives only in the plan-mode file.

## Build sequence (after approval)
1. (Plan location) The plan lives in the workflow's own folder, `workspaces/joshua-meachum-gmail-com/playbooks/<slug>/plan.md`,
   where `<slug>` is derived from the Blink name by the sync tool (actual: `testing-workflow-dev-skill-draft`).
   The folder only exists after step 3, so the plan is copied there right after `pull`, with `Status: approved`.
2. Write a minimal skeleton YAML (name, on_demand, empty `workflow`) in the scratchpad; `draft-validate` it.
3. DONE: `blink.py draft-create "Testing workflow-dev-skill draft" <skeleton> --pack <id> --yes` made the playbook with a draft only (no public version); then `pull`, and this plan was copied here.
4. Add `draft/package/` + tests; `uv run pytest`, `uv run ruff check .`; commit it.
5. Pin: the Pip Install line needs a pushed SHA or tag that contains the package. Ask the user to push the branch (or tell me to), then use that SHA.
6. Write the full draft YAML (S1, S2) in the scratchpad; `draft-validate`; `draft-save --dry-run`; confirm with user; `draft-save --yes`; `pull`.
7. Plan status -> `built`; run `status` (no Pip Install errors); commit.

## Verification
- `uv run pytest` and `uv run ruff check .` pass.
- `blink_sync.py status` shows no errors (draft installs `/draft/package`, pinned ref).
- Run the workflow manually in Blink (UI, or `blink-api` execute on the draft if supported) and check S2 output is `This worked`.

## Risks / open questions
- **Repo privacy:** if `jmeachum/blinkops_workspace` is private, pip needs a read-only fine-grained PAT held in a Blink secret global variable; none is configured. Public repo needs nothing.
- **Push required:** Blink can only install what is on GitHub, so the package commit must be pushed before the run. Pushing is the user's call.
- **Draft creation:** `create` publishes a skeleton; whether the first `draft-save` works on a playbook with no draft is unverified, so the draft may need opening in the Blink UI first.
- **Exact Pip Install action** name to be confirmed in the BlinkOps docs before writing the YAML.
