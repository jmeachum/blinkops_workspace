# Session prompts: testing the sync, and the in-place update fix

These are the prompts used in the Claude Code session (2026-12-06 to 2026-12-07) that tested the `blink-sync` skill against the live tenant.
Testing found that Blink rewrites an open draft in place, and the session fixed the sync to handle it. The fix is recorded under "In-place updates of an open draft" in [playbook-sync-plan.md](../playbook-sync-plan.md).
The prompts are listed in order and quoted verbatim, typos included. Each is followed by a short note of what it led to.

## 1. Test the sync skill

> create a new branch from dev and test the sync skill

Created `test-blink-sync`. Tests, lint, `pull --dry-run`, a real `pull` (83 commits), a second `pull` (up to date), `status`, the dirty-file refusal and `promote` all passed. Draft v21 of one playbook is missing in Blink itself.

## 2. Run the sync again

> create a new branch and run this sync again

Created `test-blink-sync-2` from `dev`. It found the same 82 versions and made 83 commits.

## 3. Pick up a new version

> run the sync again

Committed one new version, Hello World draft v3, which added `print("Unpublished change")`.

## 4. Roll back a version

> try rolling back change 3

The Blink API cannot restore a version or overwrite a playbook's YAML, so the rollback had to be done in the Blink UI (version history, then **Restore**).

## 5. Sync the rollback

> it's been restored in the UI

`pull` reported "up to date". The restore had rewritten draft v3 in place (`state: active_edit`), keeping its `version_id`, and the sync only looked for new version ids.

## 6. Fix the sync

> yes make the fix

`pull` now fetches again any last-synced version that is not `signed` and commits a change as `<branch> v<n> (updated)`. The session also added tests and updated the docs. The live rollback became the commit `draft v3 (updated)`.

## 7. Is metadata.json redundant?

> is the metadata.json file being created durng the sync proccess. that information should be in the full_playbook.json

Yes: every field in `metadata.json` can be derived from the `full_playbook.json` files. A change to drop it was proposed but not made.

## 8. Commit and cherry-pick the fix

> I want the fix to be commited and cherry picked to the dev branch, do not merge anything from the test branch

The fix was committed on `test-blink-sync-2` and cherry-picked onto `dev` alone. The pull commits stayed on the test branch.

## 9. No co-author line

> remove the co authored line form the commit and do not do it agan

The `Co-Authored-By` trailer was removed from the fix commit on both branches, and the preference was saved for future sessions.

## 10. This file

> create a document for this session's prompts and add to a new file under docs/session-prompts
