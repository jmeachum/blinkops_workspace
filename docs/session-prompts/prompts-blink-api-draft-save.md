# Session prompts: add the editor's validate and save routes to blink-api

The session recorded the API calls the Blink UI makes when a playbook's YAML is edited, then added them to the `blink-api` skill. It documented the validate and save routes in [SKILL.md](../../.claude/skills/blink-api/SKILL.md), tested them against the Hello World draft with the API key, and added the `draft-validate` and `draft-save` commands to [blink.py](../../.claude/skills/blink-api/blink.py). It also records the draft-only rule in [CLAUDE.md](../../CLAUDE.md). The work was committed and opened as PR #8 into `dev`.
These are the prompts used in the Claude Code session (2026-12-09). They are listed in order and quoted verbatim, typos included. The short replies to Claude's questions are grouped under the step they belong to.

Keywords: blink-api, draft-save, draft-validate, CLAUDE.md, chrome devtools, network capture, editor routes, playbook YAML, blink.py, SKILL.md

## 1. Connect to the browser session and record the editor's API calls

> use chrome devtools to connect to my session, once connected let me know and then I'll edit a playbook's yaml, record the api endpoints and calls

> done

Claude connected to the open Hello World editor page, then listed the network requests after the edit. It found `POST .../playbooks/validate`, `POST .../playbooks/{id}/versions/{uuid}/save` and a `POST .../events` telemetry call, and reported them without the auth token or cookies that appear in the raw headers.

## 2. Document the routes in the blink-api skill

> Looks like that validate endpoint is what saves the updates, let's add this to the blink-api skill so it can be used during development of a workflow/playbook

In the capture, `validate` returned an empty 200 and `save` was the call that wrote the draft, so the new SKILL.md section describes validate as a check and save as the write. It marks what was not yet verified.

## 3. Test the routes against the tenant

> yes and a save will need to be run to save it

> yes, try the throwaway change

`validate` and `save` both worked with `BLINK-API-KEY`. A save with an extra `print` line in step S4 was read back from the draft and showed up in `pull --dry-run` as `draft v15`. The line was then reverted. The SKILL.md section was updated with the results.

## 4. Add the feature to blink.py

> Update @.claude/skills/blink-api/blink.py to include this feature

Added `draft-validate` and `draft-save` (with `--yes` and `--dry-run`), listed the two routes in `endpoints`, and added six tests. The skill's tests and Ruff passed, and SKILL.md now uses the commands in its dev loop.

## 5. Commit and open a pull request

> commit and put in a pr

Committed `141d46c` on `feature/blink-api-draft-save` with no Claude attribution line, pushed it, and opened PR #8 into `dev`.

## 6. Record the draft-only rule in CLAUDE.md

> /capture-session-prompts and then commit

Claude captured the prompts so far into this file and committed it (`bf5c38e`).

> Update CLAUDE.md with this new functionality, it should only be used with workflows/playbooks in draft

The "Creating, and the limits of the API" section of [CLAUDE.md](../../CLAUDE.md) now says the *documented* API can't overwrite a playbook's YAML, and adds a bullet for `draft-validate` and `draft-save`. The bullet limits them to the draft branch, says to run `--dry-run` and confirm with the user first, and says to `pull` afterwards.

## 7. This file

> /capture-session-prompts and then commit

Updated this file, since it is the same session: added step 6 and extended the overview. It is committed together with the CLAUDE.md change.
