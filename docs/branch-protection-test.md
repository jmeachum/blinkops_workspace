# Branch protection validation

Run on 2026-12-07 against branch `feature/branch-protection` (commit `6dcdaa6`), repository `jmeachum/blinkops_workspace`.

Scope: the branch ruleset, the tag ruleset, `branch-policy.yml`, `ci.yml` and `CODEOWNERS`.

## Summary

| Area | Result |
|---|---|
| Ruleset JSON content | 16/16 pass |
| Workflow structure and pinning | 10/10 pass (after correcting one flawed test, see below) |
| Branch-policy script, simulated | 11/11 pass |
| CODEOWNERS | 11/11 pass locally, 0 server-side errors |
| Action SHAs exist upstream | 2/2 pass |
| Live rulesets match the files | pass |
| Effective rules on `main` and `dev` | pass |
| ruff | pass |
| pytest | 206 passed, coverage 99.25% (floor 85%) |

The checks that need a real pull request were **not** run. See "Not tested".

## Actions taken on the live repository

| Action | Result |
|---|---|
| Backed up live `protected-branches` (id 28961362) | Saved before the change. It matched the committed baseline, apart from two defaults GitHub added (`required_reviewers`, `require_extra_approval_for_unattributed_changes`). |
| `PUT` rulesets/28961362 from `protected-branches.json` | Applied. It now has 5 rules, including `required_signatures`, and the admin bypass in `pull_request` mode. |
| `POST` rulesets from `protected-tags.json` | Created id 28963532, active, rules `deletion`, `non_fast_forward`, `update`. |
| Pushed `feature/branch-protection` | Pushed at `6dcdaa6`. |

A stray branch, `feature/branch-hardening`, also exists locally and on the remote at `93dbd2f`. `git checkout -b` failed because `.git/config` could not be written (device busy), and my first push sent only that branch. It contains nothing that is not already in `feature/branch-protection` and can be deleted.

## 1. Branch ruleset ([protected-branches.json](../.github/rulesets/protected-branches.json))

| Test | Expected | Result |
|---|---|---|
| enforcement | `active` | PASS |
| targets | `~DEFAULT_BRANCH`, `refs/heads/dev` | PASS |
| deletion and non-fast-forward | both blocked | PASS |
| required approvals | 1 | PASS |
| code-owner review | true | PASS |
| stale reviews dismissed on push | true | PASS |
| review threads resolved | true | PASS |
| merge methods | `["merge"]` | PASS |
| strict status checks | true | PASS |
| checks pinned to GitHub Actions | `integration_id` 15368 on both | PASS |
| required check names | `Validate Branch Policy`, `Lint and Test` | PASS |
| signed commits | `required_signatures` present | PASS |
| bypass | only `pull_request` mode (repository Admin role, id 5) | PASS |

## 2. Tag ruleset ([protected-tags.json](../.github/rulesets/protected-tags.json))

| Test | Result |
|---|---|
| target `tag`, includes `refs/tags/*` | PASS |
| rules are exactly `deletion`, `update`, `non_fast_forward` | PASS |
| no bypass actors | PASS |

## 3. Workflows

| Test | Result |
|---|---|
| `branch-policy.yml` and `ci.yml` parse as YAML | PASS |
| job names equal the required check names | PASS (`Lint and Test`, `Validate Branch Policy`) |
| every `uses:` is pinned to a 40-character SHA | PASS |
| `ci.yml` triggers on `pull_request` only | PASS |
| `ci.yml` token is `contents: read` | PASS |
| `ci.yml` uses `persist-credentials: false` | PASS |
| `branch-policy.yml` has no checkout | PASS |
| `branch-policy.yml` has `permissions: {}` | PASS |
| no `${{ }}` expression inside the `run:` script | PASS |
| pinned SHAs exist (`gh api`): `actions/checkout`, `astral-sh/setup-uv` | PASS (both resolved) |

**Test corrected during the run.** My first test for "ci does not use `pull_request_target`" searched the raw text. A comment in `ci.yml` contains that word, so it failed. The workflow was right and the test was wrong. I changed it to check the parsed trigger list, which is `{pull_request}`, and it passes.

## 4. Branch-policy script, simulated

The `run:` script was extracted and executed with `bash` under controlled environment variables.

| Source (repo) | Target | Expected | Result |
|---|---|---|---|
| `dev` (same repo) | `main` | allow | PASS (exit 0) |
| `feature/x` | `main` | reject | PASS (exit 1) |
| `dev` from a fork | `main` | reject | PASS (exit 1) |
| `feature/x` | `dev` | allow | PASS |
| `bugfix/y` | `dev` | allow | PASS |
| `hotfix/z` | `dev` | allow | PASS |
| `random` | `dev` | reject | PASS (exit 1) |
| `feature/x` | `other` | reject | PASS (exit 1) |
| `feature/$(touch /tmp/pwned)` | `dev` | allow, payload not executed | PASS (no file created) |
| `x; exit 0` | `main` | reject | PASS (exit 1) |

## 5. CODEOWNERS

| Test | Result |
|---|---|
| all 11 rules have an `@owner` | PASS |
| covers `.github/`, `.githooks/`, `.claude/`, `.mcp.json`, `CLAUDE.md`, `.devcontainer/`, `pyproject.toml`, `uv.lock`, `libs/`, `**/package/` | PASS (all 10) |
| `GET /repos/.../codeowners/errors?ref=feature/branch-protection` | PASS, `{"errors":[]}` |

## 6. Live state after applying

| Test | Result |
|---|---|
| live `protected-branches` conditions, bypass actors and rules equal the file | PASS |
| `GET /rules/branches/main` lists deletion, non_fast_forward, pull_request, required_status_checks, required_signatures | PASS |
| `GET /rules/branches/dev` lists the same five rules | PASS |
| effective `pull_request` rule has code-owner review and stale-review dismissal; both checks carry `integration_id` 15368 | PASS |
| live `protected-tags` is active, targets `refs/tags/*`, rules `deletion`, `non_fast_forward`, `update` | PASS |

## 7. Repository test suite

| Command | Output |
|---|---|
| `uv run ruff check .` | `All checks passed!` |
| `uv run pytest -q --cov` | `206 passed in 1.23s`. Coverage 99.25% (1071 statements, 8 missed). `Required test coverage of 85.0% reached.` |

## Not tested

These need a real pull request or a destructive action, and I deliberately did not do them.

- **`ci.yml` and `branch-policy.yml` have never run on GitHub.** Both only trigger on a PR into `main` or `dev`. The branch-policy logic was exercised only by simulation.
- **Direct pushes to `main` or `dev` were not attempted.** If a rule failed, the push would have changed the repo. The effective-rules API was used instead.
- **Tag protection is not tested live.** Proving it means creating a tag, which cannot then be deleted. Only the ruleset configuration was checked.
- **Signed-commit enforcement.** Unsigned commits such as `pull` makes will be rejected on `main` and `dev`. I did not check whether a merge made on GitHub passes.
- **Admin bypass.** I did not check that it lets a single maintainer merge a PR.
- **Code-owner review only bites once a PR touches an owned path.** Everything in this PR touches `.github/`, so it is the first real test.
- **Rule-by-rule rejection messages** (for example a missing approval) were not observed.
- The **AgentShield** pre-commit scan ran on both commits. It reported 0 critical, 3 high and 10 medium findings in agent configuration, which are unrelated to this change and did not block the commit.

## Known follow-ups

- Open a PR from `feature/branch-protection` into `dev`. It is the first real run of both workflows.
- `pull`-generated commits are unsigned. They need the `sync/*` branches excluded or a different merge approach.
- Replace `@jmeachum` with a team in CODEOWNERS and drop the admin bypass once there is a second reviewer.
- Delete the stray `feature/branch-hardening` branch, locally and on the remote.
- Git cannot write `.git/config` in this environment (device busy). Upstream tracking is not recorded for pushed branches.
