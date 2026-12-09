# Git workflow

How changes reach `dev` and `main` in this repo. The rules are enforced by GitHub, not by convention:

- **Branch names:** [.github/workflows/branch-policy.yml](../.github/workflows/branch-policy.yml), required check `Validate Branch Policy`.
- **Lint and tests:** [.github/workflows/ci.yml](../.github/workflows/ci.yml), required check `Lint and Test`.
- **Branch and tag rules:** [.github/rulesets/](../.github/rulesets/).
- **Reviewers:** [.github/CODEOWNERS](../.github/CODEOWNERS).

## Branches

| Branch | Role | Accepts pull requests from |
|---|---|---|
| `main` | Production, the default branch | `dev` only, from this repository |
| `dev` | Integration | `feature/*`, `bugfix/*`, `hotfix/*` |
| `feature/<name>` | New work, including playbook syncs | none; you push to it |
| `bugfix/<name>` | A fix for something already on `dev` | none; you push to it |
| `hotfix/<name>` | An urgent fix, merged to `dev` then promoted | none; you push to it |

- **Only the source branch's name is checked.** `Validate Branch Policy` fails a pull request into `dev` unless its source branch name starts with
  `feature/`, `bugfix/` or `hotfix/`. A pull request into `main` fails unless it comes from `dev` in this repository.
  A pull request into any other branch also fails.
- **Every open pull request on the same head commit is checked.** Required checks belong to the commit, and the newest run
  of a check wins. A PR could therefore borrow the pass of another PR with the same commit (this happened with #5 and #6).
  - **With the fix:** the check validates every open PR whose head is that commit and fails if any of them breaks the policy.
  - **Where it lands:** [#7](https://github.com/jmeachum/blinkops_workspace/pull/7), effective once merged into the base branch.
- **Other prefixes are rejected.** `feat/x`, `fix/x`, `sync/x` and plain names all fail. Use `feature/sync-<what>` for a
  `blink_sync.py pull` run, e.g. `feature/sync-hello-world`.
- **Name format:** lowercase, words joined by `-`, describing the change: `feature/blink-playbook-review`, `bugfix/pull-rollback`.

## Flow

```bash
git switch dev && git pull origin dev
git switch -c feature/<name>          # bugfix/<name>, hotfix/<name>
# ... commit (blink_sync.py pull makes its own commits) ...
uv run ruff check . && uv run pytest  # what Lint and Test runs
git push origin feature/<name>
gh pr create --base dev --head feature/<name>
```

- **Promote to production:** open a pull request from `dev` into `main` (`gh pr create --base main --head dev`).
- **Hotfix:** it goes through `dev` like everything else, then gets promoted.

## Pull request rules for `main` and `dev`

The ruleset `protected-branches` sets these, and they are live on GitHub:

- **Checks:** both `Validate Branch Policy` and `Lint and Test` must pass.
- **Up to date:** the branch must be current with its base. Merge or rebase the base in when GitHub asks.
- **Review:** one approving review, from a code owner when the change touches a path in `CODEOWNERS`. That covers
  `.github/`, `.githooks/`, `.claude/`, `.mcp.json`, `.vscode/`, `CLAUDE.md`, `.devcontainer/`, `pyproject.toml`,
  `uv.lock`, `libs/` and every `package/`.
  - A new push dismisses earlier approvals.
  - Every review thread must be resolved.
- **Merge:** with a merge commit only (no squash or rebase).
- **No force pushes** to `main` or `dev`, and neither branch can be deleted.
- **Tags** (ruleset `protected-tags`) cannot be moved, updated or deleted once pushed. Pip Install lines pin these tags
  (see CLAUDE.md), so a tag is permanent. Fix a release by tagging a new version.

**Signed commits are not enforced yet.** `protected-branches.json` lists `required_signatures`, but the ruleset live on
GitHub has no signature rule (checked 2026-12-09 with `gh api repos/jmeachum/blinkops_workspace/rules/branches/dev`),
and unsigned commits are already on `dev`. Re-apply the JSON if signing should be required.

## Renaming a branch that has an open pull request

A pull request's source branch can't be renamed, and the policy check reads that name. Both pull requests would have the
same head commit, so close the old one **first**:
```bash
git switch <old-branch> && git switch -c feature/<name>   # copy the work to a valid name first
gh pr close <n> --delete-branch --comment "Superseded by the PR from feature/<name>"   # also deletes the local <old-branch>
git push origin feature/<name>
gh pr create --base dev --head feature/<name>
```

If the new pull request was opened while the old one was still open, its check fails. Close the old one, then re-run
the check on the new one (push, edit the pull request, or "Re-run job").

## Dev container note

`.git/config` cannot be written inside the dev container. Git reports "could not write config file .git/config: Device or
resource busy". The effects:
- `git push -u` pushes, but does not record the upstream. Push with an explicit branch name: `git push origin <branch>`.
- `git switch -c` works.

Check that a push landed with `git ls-remote origin refs/heads/<branch>`.
