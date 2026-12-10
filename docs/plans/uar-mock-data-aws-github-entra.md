# Plan: combined UAR mock data (AWS + GitHub + Entra ID)

## Context
The UAR workflow (`uar-workflow-updated`) needs mock input data for three identity sources. AWS data was supplied by the user. GitHub Organizations and Entra ID (replacing Salesforce, whose docs return 403 from this sandbox) must be generated with shapes that match the real OpenAPI schemas. Both specs were verified reachable:
- GitHub: `github/rest-api-description` (api.github.com.json, 14 MB)
- Entra ID: `microsoftgraph/msgraph-metadata` v1.0 openapi.yaml (45 MB), Microsoft Graph

## Output
One file: `workspaces/joshua-meachum-gmail-com/playbooks/uar-workflow-updated/draft/uar_mock_data.json` (hand-written area, not touched by `pull`; no GENERATED files edited).

```json
{ "aws": <pasted data, verbatim>, "github": {...}, "entra": {...} }
```
Key is `entra` (user said "EntraID" replaces salesforce); confirm naming at implementation if desired.

## AWS
Paste verbatim, repairing only line-wrap breaks introduced by pasting (e.g. "Davi d Miller" -> "David Miller", `AGPAEXAMPLEPLATFORM0 1` -> `...01`, broken ARNs). Same persona as existing mocks: emma.wilson / emma.wilson@example.com / manager david.miller@example.com.

## GitHub (schemas from the spec)
Same persona: login `emma-wilson`, email emma.wilson@example.com. Each value is the response body of a real endpoint, keyed by the endpoint:
- `GET /orgs/{org}` -> `organization-full`
- `GET /orgs/{org}/members` -> `simple-user[]`
- `GET /orgs/{org}/memberships/{username}` -> `org-membership` (role, state)
- `GET /orgs/{org}/teams` + `GET /orgs/{org}/teams/{slug}/memberships/{username}` -> `team[]`, `team-membership`
- `GET /orgs/{org}/repos` + `GET /repos/{owner}/{repo}/collaborators/{username}/permission` -> `repository-collaborator-permission`
Include a mix of over-privileged (org owner, admin on a prod repo) and normal access, matching the AWS risk style.

## Entra ID (Microsoft Graph v1.0 schemas)
- `GET /users/{id}` -> `microsoft.graph.user` (id, displayName, userPrincipalName, mail, jobTitle, department, accountEnabled)
- `GET /users/{id}/manager` -> `directoryObject` (user)
- `GET /users/{id}/memberOf` -> `directoryObject[]` (groups, directoryRole) wrapped in `{"@odata.context", "value": [...]}`
- `GET /users/{id}/appRoleAssignments` -> `appRoleAssignment[]`
- `GET /roleManagement/directory/roleAssignments?$filter=principalId eq '{id}'` -> `unifiedRoleAssignment[]` (e.g. an over-privileged role)
Include `@odata.type` annotations as Graph returns them.

## Steps
1. Download both specs to the scratchpad (own empty dir) and extract the exact component schemas listed above; list required fields and enums.
2. Write `uar_mock_data.json` with the three blocks.
3. Validate with a scratchpad script (`python -I`, jsonschema): each GitHub/Graph payload against its component schema; AWS block equals the paste after wrap repair. Fix mismatches (types, formats, required fields).
4. Report to user: file path, which schemas were used, any spec fields intentionally trimmed (e.g. GitHub `*_url` boilerplate kept since the spec requires it).

## Verification
- Validation script passes for every GitHub and Graph payload.
- `python -m json.tool` parses the file; `git status` shows only the new file; `uv run ruff check .` unaffected.
- Nothing committed unless the user asks (branch off `dev` as `feature/...` first if so).
