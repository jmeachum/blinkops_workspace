# Session prompts: building the capture-session-prompts skill

This session created the `capture-session-prompts` skill, which writes a `docs/session-prompts/prompts-<keywords>.md` file for the current session. The skill pulls prompts verbatim from the session transcript with `session_prompts.py`, and the template and naming convention were derived from the three existing files in this folder. A 33-test suite was then added and the extractor was refactored so it can be imported. The skill is in [.claude/skills/capture-session-prompts/](../../.claude/skills/capture-session-prompts/).
These are the prompts used in the Claude Code session (2026-12-07). They are listed in order and quoted verbatim, typos included.

Keywords: session prompts, capture, skill, template, naming convention, transcript, tests, pytest

## 1. Create the skill

> /run-skill-generator create a skill that I can run in a session that will capture the prompts used in the session to the docs/session-prompts directory, estabish a naming convention starting with prompts- and includes keywords that help describe the session, it should have a general overview of what the session accomplished, review what is already in that folder and those files and develop the template to use.

Reviewed the three existing prompt files and built the skill as `session-prompts`: a transcript extractor (`extract`, `check`, `list`), the `prompts-<keywords>.md` naming rule, and a template with an overview paragraph, a `Keywords:` line and numbered sections with outcome notes.

## 2. Rename the skill

> change the skill name to capture-session-prompts

Renamed the folder, the `name:` field and all script paths.

## 3. First run of the skill

> /capture-session-prompts

It exposed a bug: a slash command with no arguments was not recognised, so this prompt was not shown as typed. The extractor was fixed and this file was created, named and laid out like the others.

## 4. Test suite

> create a test suite for the skill

Added `tests/test_session_prompts.py` with 33 tests covering prompt cleanup, `extract`, transcript lookup, `list` and `check`, using fake transcripts. To make the script importable, argument parsing moved into `main()`, and the code was cleaned up for ruff. `pyproject.toml` now includes the skill's tests and script path.

## 5. This file

> /capture-session-prompts

Run again in the same session, so this file was updated (sections 4 and 5 added) rather than a second file created.
