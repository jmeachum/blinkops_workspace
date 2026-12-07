---
name: blink-sync
description: Sync Blink (BlinkOps) playbooks into this git repo, one commit per draft or published version, and manage the per-playbook Python packages that workflows pip-install. Use when asked to pull, sync, snapshot or back up playbooks or workflows into git, check unpublished work, lint Pip Install lines, promote a draft package to public, create a playbook from YAML, or write unit tests for playbook Python with a fake Blink context.
---

# Blink playbook sync

`.claude/skills/blink-sync/blink_sync.py` mirrors the playbooks of a Blink tenant into
`workspaces/<ws>/playbooks/<pb>/{draft,public}/`. Each branch folder holds `playbook.yaml`, which is the `playbook` key
of the version API response, verbatim. Next to it is `full_playbook.json`, the rest of that response with sorted keys. Every Blink version becomes one git commit.
The full layout, release flow and rules are in the repo's `CLAUDE.md`; the design is in `docs/playbook-sync-plan.md`.
It calls the API through `api_call()` from the `blink-api` skill and uses the same config:
`BLINK_TENANT`, `BLINK_API_KEY` and `BLINK_WS_ID`, from the environment or the repo-root `.env`.

## Files

| File | What it is |
|---|---|
| `blink_sync.py` | The CLI: `pull`, `status`, `promote`, `mock`, `create` |
| `blink_context.py` | `make_context(...)`, a fake Blink `context` for unit tests, and `to_dict()` |
| `tests/` | Tests for this skill (`uv run pytest`) |

## Commands

Run these from the repo root:

```bash
S=.claude/skills/blink-sync/blink_sync.py
uv run $S pull --dry-run                  # list Blink versions not yet committed
uv run $S pull                            # commit each one, oldest first (default workspace: BLINK_WS_ID)
uv run $S pull --ws <id> --playbook <id>  # narrow it down; --all-workspaces for every workspace
uv run $S status                          # unpublished work + Pip Install line lint (exit 1 on errors)
uv run $S promote workspaces/<ws>/playbooks/<pb>   # copy draft/package -> public/package
uv run $S mock pull [workspaces/<ws>/playbooks/<pb>]  # save step mock outputs to draft/mock_outputs.json (all playbooks if no folder)
uv run $S mock push workspaces/<ws>/playbooks/<pb>  # send draft/mock_outputs.json back to Blink (--dry-run first; --save also saves the draft as a version)
uv run $S create <file.yaml> --name "X" --dry-run  # creating PUBLISHES immediately; needs --yes
```

Exit codes: 0 ok, 1 API error or lint errors, 2 usage or precondition error.

## Rules for Claude

- **`pull` makes commits on the current branch.** Run `--dry-run` first and tell the user how many commits it will make. `pull` never pushes, and you should not push either unless asked.
- **`pull` refuses to start** when something is staged or generated files are dirty. Don't work around this by staging, stashing or discarding the user's changes. Report it instead.
- **Never use `--no-verify`** unless the user asks for it.
- **`create --yes` publishes a playbook in the live tenant.** Confirm with the user first.
- **Never edit generated files** (`playbook.yaml`, `full_playbook.json`, `metadata.json`, `workspace.json`). Change playbooks in the Blink UI, then `pull`. Hand-written code goes in `<branch>/package/` or `libs/`.

## Unit tests for playbook packages

Put tests in `<branch>/package/tests/`. pytest's `pythonpath` includes this skill folder, so:

```python
from blink_context import make_context, to_dict
from hello_world import main


def test_main(capsys):
    ctx = make_context(inputs={"Name": "Jon"}, steps={"S1": {"output": {"id": 7}}})
    main(ctx)
    assert capsys.readouterr().out == "Hello Jon\n"
```

`context.steps.last` points at the last step given. Any data key, even `items` or `get`, is reachable as an attribute.

## API facts the sync relies on

- `GET /workspace/{ws_id}/playbooks/{id}/versions` returns a bare list. `version_id` counts separately per branch, and `created_at` is in milliseconds.
- `GET .../version/{branch}/{n}`: its `playbook` key is the YAML (stored in `playbook.yaml`). Everything else is stored in `full_playbook.json`.
- `GET .../public` for a never-published playbook returns a placeholder with `version_id: 0`.
- The latest draft has `state: active_edit` while it is open in the editor. Autosave and UI **Restore** rewrite it **in place**, keeping the same `version_id`. `pull` fetches any non-`signed` last-synced version again and commits a change as `<branch> v<n> (updated)`.
