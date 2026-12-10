# Session prompts: recording a Blink table creation to build a create-table skill

The session recorded a table being created in the Blink UI, using a click, input and API-call recorder injected into the open Chrome tab through Chrome DevTools. From that recording it wrote the `blink-create-table` skill ([SKILL.md](../../.claude/skills/blink-create-table/SKILL.md), [create_table.py](../../.claude/skills/blink-create-table/create_table.py)) and a 19-test suite, and ran a security review that found nothing. The work is on the worktree branch `feature/create-table-skill`, made from `dev`; nothing was committed or pushed when this file was written, and the skill's live `--yes` path was not run.
These are the prompts used in the Claude Code session (2026-12-10). They are listed in order and quoted verbatim, typos included.

Keywords: create-table, blink-create-table, table fields, Chrome DevTools, session recording, worktree, test suite, security review, capture-session-prompts

## 1. Record a table creation and make a worktree

> /run-skill-generator Use chrome developer tools on the session I have open, I will create a table, record the actions so a create table skill can be created, create a worktree for this work from dev branch

Created branch `feature/create-table-skill` and a worktree at `.worktrees/create-table-skill` from `dev` (`ff9fb6f`). The `.claude/worktrees/` location was read-only, so `.worktrees/` is excluded locally through `.git/info/exclude`. Installed a recorder in the open Blink tab and asked the user to create the table.

## 2. The table was created

> Created a table

Read the recording: table "Test Table", then text, long text, rich text, number, list and risk-level fields (one field was deleted and one create attempt failed because `number` already exists). The recording also captured an auth refresh call containing tokens, which was filtered out and the raw file deleted. Wrote the skill and `create_table.py`, checked with `--dry-run` only because no credentials were available in the worktree.

## 3. Tests, then security review before committing

> create a test suite for it first, push the branch then /security-review before commiting anything

Wrote `tests/test_create_table.py` (19 tests) and registered it in `pyproject.toml`; the full suite (268 tests) and ruff passed. The security review reported no vulnerabilities. The push was not done: it needs a commit, which the user asked to hold until the review.

## 4. This file

> before commiting /capture-session-prompts

Created this file, named and laid out like the others.
