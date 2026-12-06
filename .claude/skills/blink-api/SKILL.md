---
name: blink-api
description: Call the Blink (BlinkOps) REST API - list workspaces, list/get/run (execute) playbooks and workflows, check execution status/outputs/steps, list/create/update case-management cases, alerts, tasks and observables, manage connections, groups, users and roles, query tables with RQL. Use when asked to query, automate, script, trigger or test anything against a Blink tenant or its /api/v1 endpoints.
---

# Blink REST API

Drive a Blink tenant's REST API (`https://<tenant>.app.blinkops.com/api/v1`, docs:
https://docs.blinkops.com/docs/api/blink-rest-api) through
`.claude/skills/blink-api/blink.py` — a Python CLI (uses `requests`) that handles the
tenant URL, the `BLINK-API-KEY` header, `{ws_id}` substitution and RQL encoding,
and prints response JSON on stdout. Paths below are relative to the repo root.

## Setup

```bash
uv sync --inexact                  # installs requests + pydantic-settings from pyproject.toml/uv.lock
export BLINK_TENANT=m3680          # from https://m3680.app.blinkops.com  (bare name, no domain)
export BLINK_API_KEY=...           # Blink UI -> API Keys. Never commit or echo it.
export BLINK_WS_ID=...             # default workspace; --ws overrides it per call
```

Settings are loaded by `config.py` (pydantic-settings) from the environment, or from a
`.env` file **in the current working directory**. Environment variables override `.env`.
All three are required (even for `workspaces`). Optional: `API_TIMEOUT` (HTTP timeout seconds, default 30), `LOG_LEVEL` (default INFO).
Missing or invalid settings exit with code 2 and name the field. `endpoints` needs no settings.

**Egress proxy:** in this devcontainer only tenants listed in
`.devcontainer/proxy/allowed-domains.txt` are reachable (currently `m3680.app.blinkops.com`).
Any other tenant fails with a proxy error until its host is added **on the host**
(the file is read-only inside the container; the proxy reloads in ~3 s).
Use `--dry-run` to check a request without sending it.

## Commands

```bash
B=.claude/skills/blink-api/blink.py
python3 $B endpoints [filter]                         # all 60 documented endpoints, offline
python3 $B workspaces                                 # GET /user-workspaces (map of ws_id -> info)
python3 $B playbooks --q '{"limit":10,"offset":0}'    # list playbooks
python3 $B playbook <id>
python3 $B run <playbook-id> --input ip=1.2.3.4       # async -> returns execution id
python3 $B run <playbook-id> --inputs @in.json --sync --timeout 60   # blocks, returns output
python3 $B executions --q '{"sort":["-created_at"],"limit":5}'
python3 $B execution <exec-id> [--outputs|--steps|--inputs]
python3 $B records cases|alerts|tasks|observables|attachments [--q RQL] [--fields]
python3 $B table <table> --q RQL                      # non case-mgmt tables (e.g. sys_groups)
python3 $B connections | connection-types | roles
python3 $B call METHOD PATH [--q RQL] [--data JSON|@file] [--param k=v]   # anything else
```

Global flags go **before** the subcommand: `--ws <id>` (override `BLINK_WS_ID`),
`--dry-run` (print the equivalent `curl`, send nothing), `-v` (debug logging to stderr: method/URL/status). Exit codes: 0 ok, 1 HTTP/network error (status + body on stderr), 2 config/usage.

Writes (create/update/delete) go through `call`, e.g.:

```bash
python3 $B call PUT '/workspace/{ws_id}/case_management/table/cases/<case_id>' --data '{"status":"CLOSED"}'
```

Request-body fields for each endpoint: read the page via the BlinkOps docs MCP
(`/docs/api/<section>/<page>.mdx`, e.g. `cat /docs/api/case-management/create-a-case.mdx`).
Confirm with the user before any write, delete or playbook run against a real tenant.

## Syncing playbooks to git

To track playbook YAML in this repo, use the `blink-sync` skill (`.claude/skills/blink-sync/blink_sync.py`) instead of hand-written calls. See its `SKILL.md` and the repo's `CLAUDE.md`.

- `uv run .claude/skills/blink-sync/blink_sync.py pull` commits every new draft and public version, one commit per version, oldest first.
- `status` reports unpublished work and checks the Pip Install lines.
- `promote` copies `draft/package` to `public/package`.
- `create` makes a new playbook, and it **publishes immediately**.

It reuses `api_call()` from `blink.py`, which returns parsed JSON and raises `BlinkError`. Pass `retries=N` to retry idempotent requests on 429, 5xx and network errors.

Relevant endpoints:
- `GET /workspace/{ws_id}/playbooks/{id}/versions`: a bare JSON list of `{branch, version_id, created_at (ms), created_by, description, source}`. `version_id` counts separately per branch.
- `GET .../version/{branch}/{n}`: one version. Its `playbook` key holds the YAML.
- `GET .../draft` and `GET .../public`: the latest version of each branch. For a never-published playbook, `/public` returns a placeholder with `version_id: 0`.

## RQL (the `q` parameter)

JSON object, all keys optional: `select` (field list), `filter`, `sort`
(`["-created_at","+name"]`), `limit` (1-1000, Blink's hard max), `offset`.
Filter operators: `$eq $neq $gt $gte $lt $lte $like` (`"%text%"`) `$contains_any` (list), `$or`.

```json
{"filter":{"status":{"$eq":"OPEN"},"created_at":{"$gte":"2024-01-01T00:00:00Z"}},"select":["id","name"],"sort":["-created_at"],"limit":25}
```

Page through big result sets by bumping `offset` by `limit` until `offset >= total`.

## Gotchas

- **Input checks.** `BLINK_TENANT` must be one DNS label (`[a-z0-9-]`), so the key can
  only go to `<tenant>.app.blinkops.com`. Ids and table names are percent-encoded as
  one path segment. `call` paths may not contain `?`, `#`, `\`, `.` or `..` segments:
  pass query parameters with `--param k=v`. `@file` must be inside the current directory.
- **Tenant host, not `app.blinkops.com`.** A valid key sent to the bare
  `app.blinkops.com` or another tenant returns **401**, not 404. Set `BLINK_TENANT`
  to the bare name only (the CLI rejects `m3680.app.blinkops.com`).
- **`records` needs `q`.** The case-management list endpoint marks `q` required, so
  the CLI defaults it to `{"limit":25,"offset":0}`. The other list commands send no `q` unless given.
- **`--input` values are JSON-parsed first:** `n=3` sends the number 3, `flag=true` a boolean,
  `ip=1.2.3.4` stays a string. To force a string that looks like JSON, use `--inputs '{"zip":"123"}'`.
- **`--sync` blocks** until the playbook finishes or `--timeout` expires. With `--timeout N`
  the HTTP timeout is raised to at least N+10 s; without it, a sync run longer than
  `API_TIMEOUT` (30 s) is cut off, so pass `--timeout` or `--http-timeout`.
- **Two path prefixes exist:** most routes use `/workspace/{ws_id}/...` (singular), but
  workspace admin uses `/workspaces/{ws_id}/...` (plural). Copy paths from `endpoints`.
- Quote paths containing `{ws_id}` in shells (`'...'`); the CLI fills it from `--ws`/`BLINK_WS_ID`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `network error: proxy refused connection` | The devcontainer proxy doesn't allow that tenant; add `<tenant>.app.blinkops.com` to `.devcontainer/proxy/allowed-domains.txt` on the host. |
| `config error: BLINK_TENANT (Field required), ...` | Export the variable, or put it in `.env` in the directory you run from (the repo root). |
| `HTTP 401 Unauthorized` | Wrong/missing `BLINK_API_KEY`, or `BLINK_TENANT` isn't the tenant that issued the key. |
| `path needs {ws_id}` | Set `BLINK_WS_ID` or pass `--ws` before the subcommand; find ids with `workspaces`. |
| `--q is not valid JSON` | Single-quote the JSON in the shell; RQL keys/strings need double quotes. |
