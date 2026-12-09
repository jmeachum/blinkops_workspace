# Session prompts: blink playbook review skill

The session built the `blink-playbook-review` skill ([SKILL.md](../../.claude/skills/blink-playbook-review/SKILL.md)). Its `review.py` checks synced playbooks for error handling, failure handling, timeouts, scaling and optimization. The checks use BlinkOps documented limits, stored with their doc sources in `limits.json`, and the tenant's recorded execution data (`observe`).
The public docs site was not reachable from the container, so limits were first taken from execution step results. Once the BlinkOps docs MCP server was connected, they were replaced with documented values. The skill was then extended for developing a single playbook, with `--diff`, name resolution and `review.json` suppressions. The session also documented the repo's git workflow in [docs/git-workflow.md](../git-workflow.md) after the first pull request used a branch name the policy rejects.
These are the prompts used in the Claude Code session (2026-12-09). They are listed in order and quoted verbatim, typos included.

Keywords: playbook, review, skill, blinkops, limits, timeouts, error-handling, scaling, review.py, observe, security-review, git-workflow, branch-policy

## 1. Create the review skill

> /run-skill-generator create a new skill that evaluates blink ops playbooks for optimiztion, error handling, failure handling, scaling automation, timeouts, that takes into account blinkops limits for various actions 

- **Built:** `review.py` (`check`, `observe`, `rules`), `limits.json` and tests.
- **Limits from execution data:** step results showed the 60 s default step timeout, a `terraform apply` timing out at about 60 s, and that the steps endpoint caps results at 50.
- **Limits from the docs:** after the user said mid-task that the BlinkOps docs MCP server was available, the documented system limits were added with their sources.
- **First results:** across the draft playbooks it reported 2 errors, including an undefined `inputs.terraform_project_repo`, and 32 warnings.

## 2. Branch

> create a branch for this work 

Created `feat/blink-playbook-review` from `dev`, carrying the uncommitted work.

## 3. Security review of the staged changes

> /security-review 

> Do a /security-review of the staged changes in this local repo 

The skill could not run because `origin/HEAD` was not set. A manual review found no vulnerabilities.

## 4. Single-playbook development

> I will use this skill in the future as part of the devlopment work on a single playbook, it needs to work for that function 

- **Targets:** `check` and `observe` accept a folder slug, Blink name, playbook id or path.
- **`observe --playbook`:** filters executions on the server and merges into `observed.local.json`.
- **`check --diff`:** marks draft findings NEW against the public version and lists FIXED ones.
- **Suppressions:** `<playbook>/review.json` entries require a reason, and entries that match nothing are reported as stale.
- **Development loop:** documented in SKILL.md.

## 5. Commit and review

> commit the first set of work. then this update, then /security-review and fix any findings 

Committed `af8d28a` (the skill) and `921d63e` (single-playbook support). `/security-review` found no vulnerabilities, so there was nothing to fix.

## 6. Session prompts and pull request

> /capture-session-prompts commit to the repo and then put in PR of this branch into dev 

Created this file (`0c1bce3`), pushed the branch and opened PR #5 into `dev`. Its `Validate Branch Policy` check failed because `feat/` is not an allowed prefix.

## 7. Document the git workflow

> Git workflow needs to be documented in the repo so branch names match what is in @.github/workflows/branch-policy.yml 

- **New doc:** [docs/git-workflow.md](../git-workflow.md) covers the branch-naming policy, the pull request rules from the rulesets and CODEOWNERS, protected tags, and how to rename a branch that has a pull request.
- **CLAUDE.md:** gained a "Git workflow" section pointing to it.
- **Signing:** `required_signatures` is in the ruleset JSON but not live on GitHub, and the doc says so.
- **Branch:** the work moved to `feature/blink-playbook-review`, commit `afd6a12`.

## 8. This file

> /capture-session-prompts update prompts for this session commit them and then put in the pr 

Updated this file with prompts 6 to 8.
