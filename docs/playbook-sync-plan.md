# Plan: track Blink playbooks (draft + published) and the Python they install

## Context
This repo tracks the playbooks (workflows) built in BlinkOps workspaces. A tenant has many workspaces, and each workspace has many playbooks. Blink keeps two branches per playbook:
- **draft**: the UI autosaves unpublished edits here.
- **public**: the published version.

`GET /workspace/{ws_id}/playbooks/{id}/draft` and `/public` both return the playbook's YAML in the **`playbook`** key, and that string becomes the playbook's YAML file, unchanged. The public API cannot overwrite an existing playbook's YAML. `POST /workspace/{ws_id}/playbooks` creates a playbook and **publishes it immediately**.

What the repo has to do:
1. **Pull** every playbook in each workspace into `draft/` and `public/` folders, and **record every Blink version as its own git commit**.
   - A playbook synced for the first time gets its whole version history replayed.
   - If the local copy is behind, each missing version is written and committed in turn, oldest first.
2. **Host Python packages, per branch,** that workflows install with Blink's **Pip Install** action. A workflow installs only the modules in its scope, using `git+https://github.com/jmeachum/blinkops_workspace.git@<ref>#subdirectory=<path>`. Draft and public can hold different code. Unit tests for these packages come later.
3. **Create** new playbooks from a local YAML file.

The inline code of Run Python steps is **not** extracted: it stays inside `playbook.yaml`.

Repo visibility is undecided, so the setup must work whether the repo is public or private.

## Repo layout
```
workspaces/
  <ws-slug>/
    workspace.json                       # {id, name}; the dir is found by id, so renames are safe
    playbooks/
      <playbook-slug>/
        metadata.json                    # GENERATED: stable subset of the API fields (see below)
        draft/
          playbook.yaml                  # GENERATED: `playbook` key from /draft, verbatim
          package/                       # HAND-WRITTEN, optional: what the draft workflow pip-installs
            pyproject.toml               # name = "blink-<ws-slug>-<playbook-slug>", deps on libs below
            src/<module>/__init__.py ...
            tests/
        public/
          playbook.yaml                  # GENERATED: `playbook` key from /public; absent if never published
          package/                       # HAND-WRITTEN: the code the published workflow installs
            ...
libs/
  <lib-name>/                            # shared, installable code used by several workflows
    pyproject.toml
    src/<lib_name>/...
    tests/
.claude/skills/blink-sync/
  blink_sync.py                          # the sync CLI
  blink_context.py                       # fake Blink `context` object for package unit tests
  tests/
```
- **Generated vs hand-written:** the sync script owns only `metadata.json`, `workspace.json` and `<branch>/playbook.yaml`. It never reads, writes or deletes `<branch>/package/` or `libs/`.
- **Separate code per branch:** `draft/package` and `public/package` can hold different code.
  - Both use the **same distribution and module name**. The Run Python code in the YAML imports one name (`from <module> import main`), and that code is copied unchanged when the draft is published.
  - Only the Pip Install `#subdirectory=` path differs: `.../draft/package` vs `.../public/package`.
- **Slugs:** lowercase name, non-alphanumerics become `-`. On a collision, append `-<first 8 chars of id>`.
- **Renames:** pull finds a playbook dir by the `id` in `metadata.json` and renames it in place when the name changes in Blink. Both `package/` folders move with it.
- **What `metadata.json` keeps:**
  - `id, name, workspace_id, pack_id, tags, active, automation_type, runner, has_published_version, used_connections, used_subflows, used_tables, used_global_variables`.
  - Per branch: `version_id, created_at, created_by, state, updated_at`. This is the last version synced and the resume point for the next pull.
  - Lists are sorted. Noisy fields such as `actions` and `pack` are dropped.

## How a workflow consumes this repo's Python
1. **Install:** the workflow's Pip Install step lists exactly one line.
   - **While developing (draft):**
     ```
     git+https://github.com/jmeachum/blinkops_workspace.git@<sha>#subdirectory=workspaces/<ws>/playbooks/<pb>/draft/package
     ```
   - **Before publishing:** change the same line to `@<tag>#subdirectory=.../public/package`.
   - Pin a tag or commit SHA, never a branch, so the published workflow runs reviewed code.
   - **Release flow:**
     1. `promote <pb>` copies `draft/package` to `public/package`.
     2. Commit and tag.
     3. Update the Pip Install line in the Blink UI.
     4. Publish.
     5. `pull`.
2. **Shared libs:** the package's `pyproject.toml` declares them as `lib-x @ git+https://...@<ref>#subdirectory=libs/lib-x`. pip installs only those libs.
3. **Keep Run Python steps thin:** for example, `from <module> import main; main(context)`. The logic then lives in the package, where unit tests can cover it.
4. **Private repo:** use `git+https://<token>@github.com/...`. The token must come from a read-only fine-grained PAT stored as a Blink **secret global variable**, never written into the YAML. CLAUDE.md documents both forms. The sync script warns if `playbook.yaml` contains a literal `ghp_`/`github_pat_` token.

## Changes

### 0. Keep this plan in the repo for review
Create `docs/` and copy this plan verbatim to `docs/playbook-sync-plan.md`, as the first step. Link it from CLAUDE.md. If the plan changes during implementation, update that copy in the same commit as the change.

### 1. Make the skill's HTTP layer reusable: [.claude/skills/blink-api/blink.py](.claude/skills/blink-api/blink.py)
`request()` (lines 243–310) builds the URL and headers, sends, and then prints or exits. Split it in two:
- **`api_call(method, path, ws=None, q=None, body=None, params=None, timeout=None) -> Any`**
  - Builds the URL with `base_url()`/`fill_path()`/`seg()`, keeping the tenant-host check.
  - Sends the request and returns the parsed JSON.
  - Raises `BlinkError` on failure, with the same 401 and proxy hints in the message.
- **`request()`** keeps the CLI behaviour: dry-run, then `api_call`, then print, and `die(..., 1)` on `BlinkError`.

### 2. New sync tool: `.claude/skills/blink-sync/blink_sync.py`
Run it with `uv run .claude/skills/blink-sync/blink_sync.py <cmd>`. It imports `api_call`, `seg`, `load_settings` from the skill (via `sys.path`). It needs no new runtime dependencies, because the YAML is handled as text.

- **`pull [--ws ID ...] [--all-workspaces] [--playbook ID ...] [--no-prune] [--dry-run] [--no-commit]`**: replays version history (see below).
  - `--dry-run` lists the versions that would be committed and changes nothing.
  - `--no-commit` writes only the latest draft and public files, leaves them uncommitted, and makes no commits.

#### Version replay (the core of `pull`)
**1. Preconditions.** The script refuses (exit 2) if any of these fail:
- HEAD is on a branch, not detached.
- No merge or rebase is in progress.
- Nothing is staged.
- The generated files (`playbook.yaml`, `metadata.json`, `workspace.json`) have no uncommitted edits.

Hand-written `package/` and `libs/` may be dirty: the script never stages them.

**2. Collect.** For each workspace:
- Fetch `GET /workspaces/{ws_id}`, and commit `workspace.json` if it changed.
- List the playbooks (`GET /workspace/{ws_id}/playbooks`, paged with RQL `{"limit":1000,"offset":n}`).
- For each playbook, fetch `GET .../playbooks/{id}/versions`, which returns `branch, version_id, created_at, created_by, description, name` per version.
- Read the last synced `version_id` per branch from `metadata.json`. Nothing is synced yet when the file is missing.
- Keep only versions newer than that, per branch.

**3. Order.** Merge the pending versions of all playbooks in the workspace and sort them by `(created_at, playbook_id, branch, version_id)`. The git history then reads chronologically across playbooks.

**4. Apply one version = one commit.** For each pending version:
1. Fetch `GET .../playbooks/{id}/version/{branch}/{version_id}`.
2. Write its `playbook` key to `<branch>/playbook.yaml`, ending with a newline.
3. Update `metadata.json`: playbook fields from this response, plus `<branch>.version_id`, `created_at`, `created_by`.
4. If the playbook name changed in this version, `git mv` the playbook dir to the new slug in this same commit. Hand-written `package/` folders move with it.
5. `git add` exactly those paths, then `git commit --only -- <paths>`. Nothing else the user has staged or edited can end up in the commit.
6. Commit message:
   ```
   <Playbook Name> (<ws-slug>): <branch> v<version_id>

   <version description, if any>

   Blink-Playbook: <Playbook Name>
   Blink-Playbook-Id: <id>
   Blink-Branch: <draft|public>
   Blink-Version: <version_id>
   Blink-Created-By: <created_by>
   ```
   `<Playbook Name>` is the name as of *that* version, so the history shows renames. Removal commits use the same form: `<Playbook Name> (<ws-slug>): removed` or `unpublished`.
   `GIT_AUTHOR_DATE` is the version's `created_at`, so `git log` shows when the change happened in Blink. The author and committer stay the local git user; the Blink user is recorded in the trailer, not as the git identity.
7. If the written content is identical to HEAD (for example a metadata-only version), still commit with `--allow-empty`. That keeps one commit per Blink version, and `metadata.json`'s version_id always advances.

**5. Removals.** Each of these gets its own final commit:
- A playbook that is no longer published: delete `public/playbook.yaml` and keep `public/package/`.
- A playbook deleted in Blink (prune, unless `--no-prune`): delete its generated files. If any `<branch>/package/` remains, keep the dir and warn.

**6. Resumable.** The state is `metadata.json`, committed with each version. A run that is interrupted (network error, Ctrl-C) restarts from the last committed version, and nothing is duplicated.
- Retry 429 and 5xx responses with exponential backoff (3 tries) before failing.

**7. Hooks.** Every commit runs the pre-commit hook (ruff and AgentShield) when the hook is enabled. AgentShield scans the whole repo each time, so the first sync can be slow. The script prints progress (`[n/total]`). It never adds `--no-verify` by itself; `pull --no-verify` is an explicit opt-in.

**8. Summary.** At the end, print the commits made per playbook, which playbooks have draft ≠ public, and any warnings. The script never pushes.
- **`status [--ws ID]`** (offline)
  - Lists playbooks whose draft YAML differs from public, or that are unpublished, and whether `draft/package` differs from `public/package`.
  - **Lints Pip Install lines** that reference this repo, found with a regex on the YAML text:
    - **Error:** `public/playbook.yaml` points at `/draft/package`, or at an unpinned ref such as a branch name or no `@`.
    - **Warning:** the subdirectory doesn't exist in the repo.
- **`promote <playbook-dir> [--force]`** (offline): copies `draft/package/` to `public/package/`, replacing it. It refuses if `public/package` has changes not committed in git, unless `--force` is given.
- **`create <yaml-file> --ws ID --name NAME [--tags ..] [--pack ID] [--yes] [--dry-run]`**
  1. POST `{name, playbook: <yaml text>, tags, pack_id}`. Without `--yes` it refuses, because creating a playbook publishes it.
  2. Then pull that one playbook into its canonical folder.

Exit codes: 0 ok, 1 API error, 2 usage error.

### 3. Test scaffolding (for the later unit-test work)
- **`.claude/skills/blink-sync/blink_context.py`:** `make_context(inputs=..., steps=..., variables=..., event=..., metadata=...)` returns an object with attribute access, matching `context.inputs.x`, `context.steps.S1.output` and `context.variables.v = ...`. Package tests call `main(context)` with it.
- Add `pytest` as a dev dependency, with `[tool.pytest.ini_options] testpaths = [".claude/skills/blink-sync/tests", "workspaces", "libs"]` and `pythonpath = [".claude/skills/blink-sync"]`. Tests live in `<branch>/package/tests/`, so draft and public code are each tested on their own.
- One smoke test for the helper itself. Writing per-package tests is not in scope.

### 4. Docs
- **[.claude/skills/blink-api/SKILL.md](.claude/skills/blink-api/SKILL.md):** add a short "Syncing playbooks to git" section.
- **New root `CLAUDE.md`:**
  - The layout, and which parts are generated vs hand-written.
  - The workflow:
    1. Edit in the Blink UI.
    2. `pull`, which commits each version.
    3. Review `git log`.
    4. Push.
  - The Pip Install line format (public and private), the rule to pin a tag or SHA, the release flow and `promote`, and the "thin Run Python step" pattern.
  - YAML cannot be pushed back to an existing playbook, and `create` publishes.
  - One-time setup on the host: `git config core.hooksPath .githooks` (the hook is not active today).

## Verification
1. `uv run ruff check .` is clean. `blink.py playbooks --dry-run` and `blink.py playbook <id>` behave as before.
2. Real-data check. Before writing the replay, confirm with `blink.py call GET .../playbooks/<id>/versions` and `.../version/<branch>/<n>`:
   - the shape of `items` (array vs object);
   - whether `version_id` counts separately per branch;
   - whether `created_by` is an email or an id.
3. Run `pull --dry-run` on a new working branch. It lists the pending versions in chronological order.
4. Run `pull` for one playbook (`--playbook ID`):
   - `git log --oneline -- workspaces/.../<pb>` shows one commit per Blink version, with correct author dates and trailers.
   - The final `draft/playbook.yaml` equals the `playbook` key of `GET .../draft`, and `public/playbook.yaml` equals the one from `GET .../public`.
5. Run `pull` again: it makes no commits, and `git status` stays clean.
6. Edit in the UI twice without publishing, then pull: two new draft commits. Publish and pull: one public commit.
7. Interrupt a long pull (Ctrl-C) and run it again: it resumes with no duplicate commits. Also stage an unrelated file before pulling: the script refuses.
8. Rename a playbook in Blink and pull: the folder is renamed in that version's commit, and `git log --follow` traces it. Both `package/` folders move with it.
9. Unpublish or delete a playbook that has a `public/package/`, then pull: a removal commit is made, `package/` survives, and a warning is printed.
10. `promote` copies draft to public. `status` flags a public YAML that still points at `/draft/package`.
11. `uv run pytest`: the `blink_context` smoke test passes.
12. Package install, run locally in a scratch venv with a sample package created only for this check:
   ```
   pip install "git+file://$PWD@HEAD#subdirectory=workspaces/<ws>/playbooks/<pb>/draft/package"
   ```
   It passes if only that package and its libs get installed. Repeat with `public/package`.
13. `create <file> --dry-run` prints the body. A live `create --yes` runs only with the user's go-ahead, because it publishes immediately.

---

## Implementation notes (added after implementation, 2026-12-06)

Checked against the live tenant (workspace `joshua.meachum@gmail.com`: 6 playbooks, 82 versions). Changes from the plan above:

**API behaviour found**
- `GET .../versions` returns a **bare JSON list**, not `{items: ...}`. Each entry's `name` is the version label (usually empty), not the playbook name.
- `version_id` counts **separately per branch** (draft v1..n, public v1..m). `created_at` is in milliseconds, and `created_by` is an email.
- Version numbers can have gaps (for example, draft v21 is missing from one playbook). Replay simply skips them.
- For a never-published playbook, `GET .../public` returns a **placeholder** with `version_id: 0` and the draft YAML, not an error. Sync treats `version_id: 0` as "not published".
- The playbook name comes from the `/version/{branch}/{n}` response. The workspace name comes from `GET /user-workspaces`, because it already has `name` and `display_name`.

**Design adjustments**
- `metadata.json` stores the version fields **per branch** (`draft: {...}`, `public: {...}`) instead of shared top-level fields. A public commit then only touches the public block, so the draft and public values don't flip back and forth during replay.
- **Only draft versions rename the folder.** Published versions never do.
- A GitHub-looking token in a version's YAML **stops** the pull (exit 1). The plan only asked for a warning, but committing a secret into history is worse than stopping.
- **Rollback.** If a version's commit fails (Ctrl-C, hook failure, git error), that version is rolled back: the index is reset, a rename is undone, and the generated files are restored. The next `pull` resumes cleanly.
- `blink.py`: `api_call()` gained `retries=N`, which retries only idempotent methods, so `create` is never sent twice. `request()` keeps its CLI behaviour.
- **Lib dependencies** inside a package's `pyproject.toml` must be pinned to a tag or SHA. pip cannot resolve `@HEAD` for a dependency URL. This was found while testing step 12.
- `blink_context.Namespace` has **no public methods**, so data keys such as `items`, `keys` and `get` stay reachable as attributes. Use `to_dict(ns)` to get plain dicts.

**Verification results.** All of these ran in a scratch clone, so the working branch has no test commits.
- Steps 1–5 passed: the replay made 82 commits with correct dates and trailers, the final files match `/draft` and `/public`, and a second pull made no commits.
- The staged-file refusal (step 7) passed.
- The rename (step 8) was simulated locally, because the tenant was not touched. It produced a `git mv`, and both packages moved with it.
- The prune with a leftover package (step 9) was simulated with a fake playbook. It made a `removed` commit, kept the package and printed a warning.
- Rollback on a failing pre-commit hook passed: HEAD was unchanged, and the retry succeeded.
- `promote` and the `status` lint (step 10) passed.
- `pytest` (step 11): 4 passed.
- The pip install by `#subdirectory` from a tag (step 12) installed only the playbook's package and its lib, and `main(make_context(...))` ran.
- `create` (step 13): only `--dry-run` and the refusal without `--yes` were tested. No playbook was created.
- **Not run against the live tenant:** a real rename, unpublish or deletion in Blink (step 6 and the live parts of 8–9).

**Relocated into a skill (2026-12-06).** At the user's request, the sync script and its test helper moved from `scripts/` and `testing/` into a new skill folder, `.claude/skills/blink-sync/`. That folder holds `SKILL.md`, `blink_sync.py`, `blink_context.py` and `tests/`. As a result:
- `blink_sync.py` now finds the repo root with `parents[3]`.
- Tests import `from blink_context import make_context`; pytest's `pythonpath` points at the skill folder.
- Paths in this document were updated to match.

**Full version response stored (2026-12-07).** At the user's request, each commit now also writes `<branch>/full_playbook.json` next to `playbook.yaml`. It holds the response of `GET /workspace/{ws_id}/playbooks/{id}/version/{branch}/{version}`, minus the `playbook` key, which is already in `playbook.yaml` verbatim. It is written with sorted keys and indentation.
- `full_playbook.json` counts as a generated file. It is committed together with each version, deleted on `removed` and `unpublished`, and restored on rollback.
- `pull --no-commit` writes it too, from the `/draft` and `/public` responses.
- The GitHub-token check now scans the whole response, not only the YAML.
- Verified in a scratch clone: a full pull made 82 commits, each with `full_playbook.json`; a second pull made none; a simulated deletion removed both branches' `full_playbook.json`.

**In-place updates of an open draft (2026-12-07).** Found while testing a rollback: restoring draft v2 in the Blink UI did **not** create a new version. Blink rewrote the latest draft, v3, in place. Its `version_id` stayed 3, its `updated_at` moved forward and its YAML lost the restored-away line. Because `pull` only looked for new `version_id`s, it reported "up to date" and git kept a stale mid-edit snapshot of v3.
- **API facts:** each entry of `GET .../versions` has a `state`. Finished versions are `signed`. The latest draft, while it is open in the editor, is `active_edit`, and autosave and **Restore** both rewrite it in place. The versions list has no `updated_at`, but the `/version/{branch}/{n}` response does.
- **Detection:** for each playbook branch, `pull` takes the last synced version. If its state is not `signed`, either in Blink's versions list or in git (`metadata.json`, falling back to `full_playbook.json`), `pull` fetches it again. That is at most one extra API call per branch being edited. It compares the YAML and the full response, ignoring `state`, `updated_at` and `updated_by`. An autosave that changed nothing, or a version only becoming `signed`, therefore makes no commit.
- **Commit:** a changed version becomes `<Playbook> (<ws-slug>): <branch> v<n> (updated)`, dated at its `updated_at`. It adds the trailers `Blink-Updated-At` and `Blink-Updated-By`, while `Blink-Created-By` keeps the version's creator. Updates sort with new versions by time, so a v3 update made before v4 was created lands before v4.
- `metadata.json` now also keeps `state` and `updated_at` per branch.
- `status` notes a draft that is still `active_edit` in git: "pull may update it in place".
- **Known cost:** a version that is `active_edit` in git, `signed` in Blink and unchanged in content is fetched again on each pull until the next version replaces it.
- **Verified live:** the restore of Hello World v2 became the commit `draft v3 (updated)`, which removed the line, and a second pull was up to date. Tests: `.claude/skills/blink-sync/tests/test_in_place_update.py`.
