# Session prompts: building and testing the draft-only workflow development skill

The session built the `blink-workflow-dev` skill ([SKILL.md](../../.claude/skills/blink-workflow-dev/SKILL.md)): a skill that develops one Blink workflow at a time on the draft branch only. Along the way it added `blink.py draft-create` and `draft-save --name/--description` to the `blink-api` skill ([SKILL.md](../../.claude/skills/blink-api/SKILL.md)), and updated [CLAUDE.md](../../CLAUDE.md). The first design used the documented create API, which publishes immediately. Watching the Blink UI create a workflow showed that the UI makes no public version, so the skill was changed to copy the UI's calls. A throwaway workflow, "Testing workflow-dev-skill draft", was used to test every step live, and the tests are listed in "What was tested" below.
These are the prompts used in the Claude Code session (2026-12-09 to 2026-12-10). They are listed in order and quoted verbatim, typos included. Feedback on a rejected plan and answers to Claude's questions are included.

Keywords: workflow-dev-skill, blink-workflow-dev, draft-only, draft-create, draft-save, version name, version description, plan mode, create API, UI create, Chrome DevTools, Pip Install, Run Python, working directory, test workflow

## 1. Create a branch and specify the skill

> Create a new branch for a workflow development skill. If there is no text provided then ask if this is for a new or existing workflow, if it's for an exising workflow ensure that workflow has been synced to the repo with the latest version in draff. This skill will only develop workflows in the draft branch. If it's for a new one ask questions about what to name it, it's purpose then use planning mode to come up with a high level design before creating anything. The plan should be output to workspaces directory.

Created `feature/workflow-dev-skill` from `dev` and wrote the skill at `.claude/skills/blink-workflow-dev/SKILL.md` (`ceb85a2`). It asks new or existing, syncs an existing workflow's draft with `pull` first, and uses plan mode for a new one. The first version put the plan in `workspaces/<ws>/plans/` and offered `create` only as an option, because `create` publishes.

## 2. Use the create API after approval

> The create a new playbook api call should be used to create the new playbook once the plan has been approved.

The skill's "creating a new workflow" section was rewritten to use `blink_sync.py create` once the plan is approved, with a skeleton YAML so the published version stays empty (`168b541`). The approved plan counts as the go-ahead for that one call.

## 3. First run of the skill

> /blink-workflow-dev

No text was given, so the skill asked whether the workflow was new or existing. The user's answers:

### Answers to clarifying questions

| Question | Answer |
|---|---|
| Is this for a new or an existing workflow? | New workflow |

Claude then asked for the name, purpose, trigger and needs, and the user replied:

> 1. Testing workflow-dev-skill
> 2. It prints an output from a python action that says, "This worked"
> 3. Manual
> 4. Python package that comes from this repository

Claude entered plan mode, read an existing playbook, the `create` command and the package layout, and wrote a plan: a Pip Install step and a Run Python step, with a `main(context)` package and a test. The user rejected the first version of the plan with this feedback (given as the reason for rejecting the plan, not as a typed prompt):

> The plan file should go into the file path for the workflow once it is created. The slug is derived from the name.

The plan was revised to live in `workspaces/<ws>/playbooks/<slug>/plan.md`, copied there after create and pull, and the plan was then approved. The skill was updated to match (`f6d1247`).

## 4. Create the playbook

> go ahead and create it

The first `create` attempt was blocked by the permission check because it publishes in a live tenant, and Claude stopped and asked. After this reply it ran the skill-change commit and `create --yes`. Blink made "Testing workflow-dev-skill" with `draft v1` and `public v1` (`4ac39ba`, `5ccacd1`). Claude then added the package and plan (`8221ad6`), and the test passed.

## 5. Why a public version

> why was a public version created

Explained that `POST .../playbooks`, the call behind `create`, always publishes. The skill and the plan had said so, and the empty skeleton had been accepted as the first public version. Options given: leave it, delete it, or create the playbook in the UI.

## 6. Watch the UI create a workflow

> let's check the behavior when a new workflow is created from the UI, setup a chrome devtools connection to the running chrome instance and let me know when to create the workflow

> done

> I made one change and it was saved

Chrome DevTools was already connected to the Blink editor page. The UI's request list showed a different endpoint, `POST .../playbooks/ui`, with a stub YAML. The new playbook had `version: ""` and `GET .../versions` returned `null`, so it had no versions at all. After the edit was saved, `pull --dry-run` listed only `draft v1` and no public version. The first request dump also returned the user's request headers, which include a session token and cookies. Claude did not repeat them, said so, and advised signing out and back in.

## 7. Create new workflows the way the UI does

> yeah update the skill so it's created in a similar way as the UI, new playbooks should just have a draft branch and be published later on to public

Added `blink.py draft-create <name> <yaml> --pack ID --yes` to the `blink-api` skill: `POST .../playbooks/ui`, then `POST .../playbooks/{id}/versions/new/save`, then a read-back of `GET .../draft`. Three tests were added. The `blink-workflow-dev` skill, the `blink-api` skill doc and `CLAUDE.md` now use it, and `blink_sync.py create` is marked as publishing (`dce9be5`).

## 8. Run draft-create for the test workflow

> yes, run draft-create for the test workflow

Created "Testing workflow-dev-skill draft" (id `95eca67a-bd38-4bfc-b05b-edd45a10f52b`) with `draft-create`. It returned `branch: draft, version_id: 1`. `pull` committed `draft v1` (`91346db`) and the folder had no `public/`. The first-save request body was a guess based on `draft-save` and Blink accepted it, which was recorded in the docs (`a721bcc`).

## 9. Move the plan and package

> yes move to draft

Moved `plan.md` and `draft/package/` from `testing-workflow-dev-skill/` to `testing-workflow-dev-skill-draft/` with `git mv`, fixed the Pip Install path in the plan (`2d96b61`, `d34f731`). Tests and `ruff` passed.

## 10. Pip Install and Run Python steps

> I pushed the branch proceed with pip install and run python steps

> yes, save it

Claude confirmed the branch was on origin at `d34f731`, looked up the actions in the BlinkOps docs and the tenant (`core.create_working_directory`, `core.pip`, `core.pythonV2`), and wrote three steps. Pip Install used `git+https://github.com/jmeachum/blinkops_workspace.git@<full SHA>#subdirectory=...testing-workflow-dev-skill-draft/draft/package`. `draft-validate` passed and a `draft-save --dry-run` was shown. After the second reply the draft was saved as `draft v2` (`2542a29`), with no public version.

## 11. First run failed, fix, second run passed

> I executed the run from the UI and it failed on the second step, pull the run execution and fix the problem

Execution `7fc8b86c-…` failed at S2 with `Working directory "dev_skill_test" is not a valid identifier`. Another playbook in the repo passes `{{get_file('repository_folder').identifier}}`, so S2 and S3 were changed to `{{get_file("dev_skill_test").identifier}}`. Claude pulled first because the draft had changed in place (`ed9108a`), then saved the fix (`858e513`).

> That worked

Execution `e9d95b6a-…` showed `Completed`, 3 of 3 steps. The working-directory pattern was added to the skill and the plan was marked verified (`5ae0da6`).

## 12. Version name and description on every save

> Add to the devlopment skill to include a version name and a description when it's saved.

Claude installed a read-only hook on the editor page that records only the method, URL and body of write requests, not headers, and asked the user to do one manual save with a name and description.

> It's done

The captured save was the same `.../versions/{uuid}/save` call with three extra fields: `version_name`, `version_description` and `source: "manual"`. Blink stored it as `draft v3` with that name and description. `draft-save` gained `--name` and `--description` (a description without a name is refused before any request), the skill now requires both on every save, and the `blink-api` doc describes them (`f4fd210`, 249 tests passing).

## 13. Test the named save

> let's do a test

### Answers to clarifying questions

| Question | Answer |
|---|---|
| Which test do you want to run? | Make a change to the workflow and include the name and description as part of that save |

Changed the playbook description of "Testing workflow-dev-skill draft" and saved it with `--name "Clarify description"` and a one-sentence description. Blink stored `draft v4` with both fields and `source: manual`, still draft only. The pull commit (`20e4446`) carries the description as its message body.

## What was tested

| Test | How | Result |
|---|---|---|
| Skill asks new or existing when no text is given | Ran `/blink-workflow-dev` with no arguments | Asked, and the answer was "New workflow" |
| Plan mode before anything is created | Plan written and revised after feedback; nothing created until approval | Approved plan, then the playbook was created |
| `create` publishes immediately | Created "Testing workflow-dev-skill" with `blink_sync.py create` | Got `draft v1` and `public v1`, which led to prompt 5 |
| How the UI creates a workflow | Chrome DevTools on the editor, a manual create and one saved edit | `POST .../playbooks/ui` made a playbook with no versions; after the edit only `draft v1` existed |
| `draft-create` (unit) | Three mocked tests in `tests/test_blink.py` | Passed, 249 tests overall |
| `draft-create` (live) | Created "Testing workflow-dev-skill draft" | `branch: draft`, `version_id: 1`, no public version; the guessed first-save body was accepted |
| Draft-only sync | `pull --playbook` on the new playbook | One commit (`draft v1`), no `public/` folder |
| Python package from this repo | Package, test and `ruff` locally; `draft-save` of Pip Install and Run Python steps pinned to a pushed SHA | `draft v2` saved; `status` showed no Pip Install errors |
| Workflow run, first try | Manual run from the UI | Failed at S2: working directory not a valid identifier |
| Workflow run, after the fix | Same run after using `get_file(...).identifier` | `Completed`, 3 of 3 steps |
| Version name and description (UI behaviour) | Request-recording hook plus a manual save in the UI | Found `version_name`, `version_description`, `source: manual`; `draft v3` stored both |
| Version name and description (our command) | `draft-save --name ... --description ... --yes`, then a read-back of the versions | `draft v4` stored the name and description; the pull commit body held the description |
| Stale `generation_id` | `call POST .../versions/{uuid}/save` with unchanged YAML and `generation_id: 0` while the draft was at 1 | Rejected: HTTP 400, `PlaybookVersionInvalidVersion` ("a newer version was created by you"); nothing written, draft still at generation 1, versions unchanged |
| Argument check | Unit test for `--description` without `--name` | Refused with exit 2 and no request sent |

Not tested: publishing, anything on the public branch, and a run of the workflow after the description change.

## 14. Capture the prompts with more testing detail

> /capture-session-prompts and include more detail about what was tested

Created this file, named and laid out like the others, with a "What was tested" table added.

## 15. Test a stale generation_id

> Test a stale genearation_id

Sent a save of unchanged YAML with `generation_id: 0` to the test playbook's draft, which was at generation 1. Blink returned HTTP 400, `PlaybookVersionInvalidVersion`, and wrote nothing. Added to the table above and to the `blink-api` skill doc.

## 16. This file

> /capture-session-prompts

Ran the skill a second time in the same session. Since one session gets one file, it updated this file instead of creating another: it added the stale `generation_id` prompt as section 15 and moved this section to the end. The fix is in `10bad6c`; this update is not committed.
