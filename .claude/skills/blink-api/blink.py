#!/usr/bin/env python3
"""Blink (BlinkOps) REST API client (requests + pydantic-settings).

Config comes from config.Settings (env vars, or a .env file in the current directory):
  BLINK_TENANT   tenant name, e.g. m3680 -> https://m3680.app.blinkops.com/api/v1  (required)
  BLINK_API_KEY  API key, sent as the BLINK-API-KEY header                       (required)
  BLINK_WS_ID    workspace id for {ws_id} in paths; --ws overrides it            (required)
  API_TIMEOUT    HTTP timeout seconds (default 30)
  LOG_LEVEL      logging level for stderr diagnostics (default INFO)

Run `python3 blink.py -h` for commands. Output: response JSON on stdout.
Exit codes: 0 ok, 1 HTTP/network error, 2 usage/config error.
Requires: requests, pydantic, pydantic-settings  (uv sync --inexact, from the repo root)
"""

# /// script
# dependencies = ["requests", "pydantic-settings"]
# ///
import argparse
import json
import logging
import os
import re
import shlex
import sys
import time
import urllib.parse

try:
    import requests
    from config import Settings, get_settings
    from pydantic import ValidationError
except ImportError as e:
    sys.exit(
        f"blink: missing dependency ({e.name}): run `uv sync --inexact` in the repo root"
    )

log = logging.getLogger("blink")

API_HOST_SUFFIX = ".app.blinkops.com"
# A Blink tenant name is a single DNS label; anything else could change the host the key is sent to.
TENANT_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")

# Every endpoint in https://docs.blinkops.com/docs/api/api (paths relative to /api/v1),
# plus the undocumented editor routes at the end.
ENDPOINTS = [
    ("GET", "/user-workspaces", "List workspaces the API key's user can access"),
    ("GET", "/workspaces/{ws_id}", "Get workspace details"),
    ("PUT", "/workspaces/{ws_id}/settings", "Update workspace settings"),
    ("POST", "/workspaces/{ws_id}/entities", "Add users/groups to workspace"),
    (
        "POST",
        "/workspaces/{ws_id}/{entity_type}/{entity_id}/role/{role}",
        "Assign role to user/group in workspace",
    ),
    ("GET", "/tenant/roles", "List all roles"),
    ("GET", "/tenant/entities", "List tenant users or groups"),
    ("GET", "/user/{id}/groups", "Get groups of a user"),
    ("DELETE", "/user/{id}/groups", "Remove user from groups"),
    ("GET", "/workspace/{ws_id}/table/sys_groups", "List groups"),
    ("POST", "/workspace/{ws_id}/table/sys_groups", "Create group"),
    ("GET", "/group/{id}", "List group users"),
    ("DELETE", "/group/{id}", "Delete group"),
    ("POST", "/group/{id}/add_users", "Add users to group"),
    ("POST", "/group/{id}/remove_users", "Remove users from group"),
    ("GET", "/connection_types", "List connection types (RQL q)"),
    ("GET", "/workspace/{ws_id}/connections", "List connections (RQL q)"),
    ("POST", "/workspace/{ws_id}/connections", "Create connection"),
    ("GET", "/workspace/{ws_id}/connections/{id}", "Get connection"),
    ("PUT", "/workspace/{ws_id}/connections/{id}", "Edit connection"),
    ("DELETE", "/workspace/{ws_id}/connections/{id}", "Delete connection"),
    ("GET", "/workspace/{ws_id}/playbooks", "List playbooks (RQL q)"),
    ("POST", "/workspace/{ws_id}/playbooks", "Create playbook"),
    ("GET", "/workspace/{ws_id}/playbooks/{id}", "Get playbook"),
    ("DELETE", "/workspace/{ws_id}/playbooks/{id}", "Delete playbook"),
    ("PUT", "/workspace/{ws_id}/playbooks/{id}/edit", "Edit playbook metadata"),
    (
        "POST",
        "/workspace/{ws_id}/playbooks/{id}/execute",
        "Execute playbook (?run_sync&timeout)",
    ),
    ("GET", "/workspace/{ws_id}/playbooks/{id}/versions", "List playbook versions"),
    ("GET", "/workspace/{ws_id}/playbooks/{id}/draft", "Latest draft version"),
    ("GET", "/workspace/{ws_id}/playbooks/{id}/public", "Latest published version"),
    (
        "GET",
        "/workspace/{ws_id}/playbooks/{id}/version/{branch}/{version}",
        "Get version by branch+number",
    ),
    (
        "POST",
        "/workspace/{ws_id}/playbooks/get-playbooks-used-connections",
        "Connections used by playbooks",
    ),
    ("POST", "/workspace/{ws_id}/batch_copy", "Batch copy playbooks to workspace/pack"),
    ("POST", "/workspace/{ws_id}/batch_move", "Batch move playbooks to workspace/pack"),
    ("POST", "/playbooks/{id}/portal_share", "Share portal app"),
    ("POST", "/playbooks/{id}/portal_unshare", "Unshare portal app"),
    ("GET", "/workspace/{ws_id}/executions", "List executions (RQL q)"),
    ("GET", "/workspace/{ws_id}/executions/{id}", "Get execution"),
    ("GET", "/workspace/{ws_id}/executions/{id}/outputs", "Execution outputs"),
    ("GET", "/workspace/{ws_id}/executions/{id}/steps", "Execution step runs"),
    (
        "GET",
        "/workspace/{ws_id}/executions/{id}/context/inputs",
        "Execution trigger event + inputs",
    ),
    ("GET", "/workspace/{ws_id}/get_approvers", "List playbook publish approvers"),
    (
        "GET",
        "/workspace/{ws_id}/publish_approval_requests",
        "List publish approval requests",
    ),
    ("GET", "/workspace/{ws_id}/action_template", "List custom action templates"),
    (
        "GET",
        "/workspace/{ws_id}/case_management/table/{table}",
        "List case-mgmt records (q REQUIRED)",
    ),
    (
        "GET",
        "/workspace/{ws_id}/case_management/table/{table}/fields",
        "List case-mgmt table fields",
    ),
    (
        "PUT",
        "/workspace/{ws_id}/case_management/table/{table}/fields/{field}",
        "Update case-mgmt field",
    ),
    (
        "DELETE",
        "/workspace/{ws_id}/case_management/table/{table}/{id}",
        "Delete case-mgmt record",
    ),
    ("POST", "/workspace/{ws_id}/case_management/table/cases", "Create case"),
    ("PUT", "/workspace/{ws_id}/case_management/table/cases/{case_id}", "Update case"),
    ("POST", "/workspace/{ws_id}/case_management/table/alerts", "Create alert"),
    (
        "PUT",
        "/workspace/{ws_id}/case_management/table/alerts/{alert_id}",
        "Update alert",
    ),
    ("POST", "/workspace/{ws_id}/case_management/table/tasks", "Create task"),
    ("PUT", "/workspace/{ws_id}/case_management/table/tasks/{task_id}", "Update task"),
    (
        "POST",
        "/workspace/{ws_id}/case_management/table/observables",
        "Create observable",
    ),
    (
        "PUT",
        "/workspace/{ws_id}/case_management/table/observables/{observable_id}",
        "Update observable",
    ),
    (
        "POST",
        "/workspace/{ws_id}/case_management/table/attachments",
        "Create attachment",
    ),
    (
        "PUT",
        "/workspace/{ws_id}/case_management/table/attachments/{attachment_id}",
        "Update attachment",
    ),
    ("GET", "/workspace/{ws_id}/table/{table}", "List records from a table (RQL q)"),
    ("PUT", "/workspace/{ws_id}/table/{table}/fields/{field}", "Update table field"),
    # Not in the public docs: the routes the UI editor uses (recorded 2026-12-09).
    ("POST", "/workspace/{ws_id}/playbooks/validate", "Validate playbook YAML (undocumented)"),
    (
        "POST",
        "/workspace/{ws_id}/playbooks/{id}/versions/{version_uuid}/save",
        "Save draft YAML (undocumented)",
    ),
    ("POST", "/workspace/{ws_id}/playbooks/ui", "Create a playbook with no versions, as the UI does (undocumented)"),
    ("POST", "/workspace/{ws_id}/playbooks/{id}/versions/new/save", "Save the first draft (undocumented)"),
]


def die(msg, code=2):
    print(f"blink: {msg}", file=sys.stderr)
    sys.exit(code)


def load_settings() -> Settings:
    try:
        return get_settings()
    except ValidationError as e:
        fields = ", ".join(
            str(err["loc"][0]).upper() + f" ({err['msg']})" for err in e.errors()
        )
        die(f"config error: {fields}. Set them in the environment or in ./.env")


def base_url(cfg: Settings) -> str:
    tenant = cfg.BLINK_TENANT.strip().lower()
    if not TENANT_RE.fullmatch(tenant):
        die(
            f"BLINK_TENANT must be the bare tenant name (e.g. m3680: letters, digits, '-'), not a host/URL: {tenant!r}"
        )
    url = f"https://{tenant}{API_HOST_SUFFIX}/api/v1"
    parts = urllib.parse.urlsplit(url)
    if parts.hostname != f"{tenant}{API_HOST_SUFFIX}" or parts.port is not None:
        die(f"refusing to send the API key to unexpected host {parts.netloc!r}")
    return url


def seg(value):
    """Percent-encode one URL path segment, so an id cannot add '/', '..', '?' or '#'."""
    value = str(value)
    if value in ("", ".", ".."):
        die(f"invalid path segment: {value!r}")
    return urllib.parse.quote(value, safe="")


def load_json(s, what):
    if s is None:
        return None
    if s.startswith("@"):
        s = read_local_file(s[1:], what)
    try:
        return json.loads(s)
    except json.JSONDecodeError as e:
        die(f"{what} is not valid JSON: {e}")


def read_local_file(name, what):
    """Read an @file argument. Only files under the current directory are allowed, so a
    crafted argument cannot upload e.g. ~/.claude/.credentials.json to the tenant."""
    cwd = os.path.realpath(os.getcwd())
    path = os.path.realpath(os.path.join(cwd, name))
    if os.path.commonpath([cwd, path]) != cwd:
        die(f"{what}: @file must be inside the current directory ({cwd}), got {name!r}")
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        die(f"{what}: cannot read {name!r}: {e.strerror}")


def fill_path(path, ws):
    if "{ws_id}" in path:
        if not ws:
            die(
                "path needs {ws_id}: pass --ws or set BLINK_WS_ID (list them with: blink.py workspaces)"
            )
        path = path.replace("{ws_id}", seg(ws))
    if "{" in path:
        die(f"unfilled placeholder in path: {path}")
    if any(c in path for c in "?#\\") or any(p in (".", "..") for p in path.split("/")):
        die(f"path must not contain '?', '#', '\\', '.' or '..' segments (use --param for query): {path}")
    return path if path.startswith("/") else "/" + path


class BlinkError(Exception):
    """An HTTP or network failure from api_call. `status` is None for network errors."""

    def __init__(self, message, status=None, body=""):
        super().__init__(message)
        self.status = status
        self.body = body


RETRY_STATUSES = {429, 500, 502, 503, 504}
IDEMPOTENT_METHODS = {"GET", "HEAD", "OPTIONS"}


def build_url(cfg: Settings, path, ws=None, q=None, params=None):
    """Return (url, query params) for a request; {ws_id} is filled from ws or BLINK_WS_ID."""
    url = base_url(cfg) + fill_path(path, ws or cfg.BLINK_WS_ID)
    qp = dict(params or {})
    if q is not None:
        qp["q"] = json.dumps(q, separators=(",", ":"))
    return url, qp


def api_call(method, path, ws=None, q=None, body=None, params=None, timeout=None, retries=0):
    """Send one request and return the parsed JSON (or text). Raises BlinkError on failure.

    retries: extra attempts, with exponential backoff, on 429/5xx and network errors.
    Only idempotent methods are retried, so a create is never sent twice.
    """
    cfg = load_settings()
    url, qp = build_url(cfg, path, ws, q, params)
    headers = {
        "Accept": "application/json",
        "BLINK-API-KEY": cfg.BLINK_API_KEY.get_secret_value(),
    }
    attempts = 1 + (retries if method.upper() in IDEMPOTENT_METHODS else 0)
    for attempt in range(attempts):
        last = attempt == attempts - 1
        try:
            r = requests.request(
                method, url, params=qp, json=body, headers=headers, timeout=timeout or cfg.api_timeout
            )
        except requests.exceptions.ProxyError as e:
            hint = ""
            if "403" in str(e):
                hint = (
                    f"\n  egress proxy refused the host: add '{urllib.parse.urlsplit(url).hostname}' to "
                    ".devcontainer/proxy/allowed-domains.txt on the HOST (read-only in container)"
                )
            raise BlinkError(f"network error: proxy refused connection{hint}") from e
        except requests.exceptions.RequestException as e:
            if last:
                raise BlinkError(f"network error: {e}") from e
            time.sleep(2**attempt)
            continue

        log.debug("%s %s -> %s", method, r.url, r.status_code)
        if r.status_code in RETRY_STATUSES and not last:
            time.sleep(2**attempt)
            continue
        if not r.ok:
            hint = ""
            if r.status_code == 401:
                hint = " (bad/missing BLINK_API_KEY, or BLINK_TENANT isn't the tenant that issued the key)"
            raise BlinkError(f"HTTP {r.status_code} {r.reason}{hint}\n{r.text}", r.status_code, r.text)
        try:
            return r.json()
        except ValueError:
            return r.text


def request(args, method, path, q=None, body=None, params=None, min_timeout=None):
    cfg = load_settings()
    url, qp = build_url(cfg, path, args.ws, q, params)

    if args.dry_run:
        prep = requests.Request(method, url, params=qp, json=body).prepare()
        cmd = [
            "curl",
            "-sS",
            "-X",
            method,
            prep.url,
            "-H",
            "Accept: application/json",
            "-H",
            "BLINK-API-KEY: $BLINK_API_KEY",
        ]
        if body is not None:
            cmd += [
                "-H",
                "Content-Type: application/json",
                "--data",
                prep.body.decode(),
            ]
        print(
            " ".join(
                shlex.quote(c) if not c.endswith("$BLINK_API_KEY") else f'"{c}"'
                for c in cmd
            )
        )
        return

    timeout = args.http_timeout or cfg.api_timeout
    if min_timeout:
        timeout = max(timeout, min_timeout)
    try:
        result = api_call(method, path, args.ws, q, body, params, timeout)
    except BlinkError as e:
        if e.status is None:
            die(str(e), 1)
        print(str(e), file=sys.stderr)
        sys.exit(1)
    print(result if isinstance(result, str) else json.dumps(result, indent=2))


def validate_body(yaml_text):
    return {"playbook": yaml_text, "advanced": False}


def draft_validate(args):
    """POST the YAML to the editor's validate route. Writes nothing; an empty 200 means valid."""
    yaml_text = read_local_file(args.file, "YAML file")
    request(args, "POST", "/workspace/{ws_id}/playbooks/validate", body=validate_body(yaml_text))


def save_body(args, yaml_text, generation_id):
    """Body of the editor's save route. With a version name (the UI's manual save) Blink makes a NEW named
    draft version; without one it autosaves in place."""
    body = {"playbook": yaml_text, "generation_id": generation_id}
    if args.name or args.description:
        if not args.name:
            die("--description needs --name")
        body.update(version_name=args.name, version_description=args.description or "", source="manual")
    return body


def draft_save(args):
    """Save YAML to a playbook's draft through the editor's save route.

    The route needs the draft's playbook_version_id (path) and playbook_version_generation_id
    (body), so read them from GET .../draft first. Writes over the open draft: needs --yes.
    """
    yaml_text = read_local_file(args.file, "YAML file")
    save_body(args, yaml_text, 0)  # reject bad --name/--description before any request
    base = f"/workspace/{{ws_id}}/playbooks/{seg(args.id)}"
    if args.dry_run:  # send nothing, not even the read: show the save call with placeholders
        request(
            args, "POST", f"{base}/versions/VERSION_UUID/save",
            body=save_body(args, yaml_text, 0),
        )  # fmt: skip
        return
    if not args.yes:
        die("draft-save overwrites the playbook's draft; re-run with --yes (or --dry-run first)")
    cfg = load_settings()
    timeout = args.http_timeout or cfg.api_timeout
    try:
        draft = api_call("GET", f"{base}/draft", args.ws, timeout=timeout, retries=2)
        if draft.get("branch") != "draft":
            die(f"{args.id} has no draft to save to (got branch {draft.get('branch')!r})", 1)
        vid = draft["playbook_version_id"]
        gen = draft["playbook_version_generation_id"]
        saved = api_call(
            "POST", f"{base}/versions/{seg(vid)}/save", args.ws,
            body=save_body(args, yaml_text, gen), timeout=timeout,
        )  # fmt: skip
    except BlinkError as e:
        die(str(e), 1)
    except KeyError as e:
        die(f"draft response has no {e.args[0]}: the editor API may have changed", 1)
    if isinstance(saved, dict):  # drop the empty Playbook object; its updated_at is stale
        saved = {k: v for k, v in saved.items() if k not in ("Playbook", "updated_at")}
    print(json.dumps(saved, indent=2))


def ui_stub_yaml(name):
    return (
        f"name: {json.dumps(name)}\ntype: Flow\nworkflow:\n  - section: Steps\n    steps: []\n"
        'counting_steps: 0\ndesc: ""\ntags: []\nautomation_type: on_demand\n'
    )


def draft_create(args):
    """Create a playbook the way the UI does: it starts with no versions, and the first save makes a draft.

    Unlike the documented `POST .../playbooks`, this never creates a public version. Two calls:
    POST .../playbooks/ui (stub YAML), then POST .../playbooks/{id}/versions/new/save (the real YAML).
    """
    yaml_text = read_local_file(args.file, "YAML file")
    create_body = {
        "name": args.name, "tags": args.tag or [], "icon": "", "inputs": {}, "runner": "",
        "playbook": ui_stub_yaml(args.name),
    }  # fmt: skip
    if args.pack:
        create_body["pack_id"] = args.pack
    if args.dry_run:
        request(args, "POST", "/workspace/{ws_id}/playbooks/ui", body=create_body)
        request(
            args, "POST", "/workspace/{ws_id}/playbooks/PLAYBOOK_ID/versions/new/save",
            body={"playbook": yaml_text, "generation_id": 0},
        )  # fmt: skip
        return
    if not args.yes:
        die("draft-create makes a new playbook in the tenant; re-run with --yes (or --dry-run first)")
    cfg = load_settings()
    timeout = args.http_timeout or cfg.api_timeout
    try:
        created = api_call("POST", "/workspace/{ws_id}/playbooks/ui", args.ws, body=create_body, timeout=timeout)
        pid = created["id"]
        print(f"created playbook {args.name!r} id={pid} (no versions yet)", file=sys.stderr)
        try:
            api_call(
                "POST", f"/workspace/{{ws_id}}/playbooks/{seg(pid)}/versions/new/save", args.ws,
                body={"playbook": yaml_text, "generation_id": 0}, timeout=timeout,
            )  # fmt: skip
            draft = api_call(
                "GET", f"/workspace/{{ws_id}}/playbooks/{seg(pid)}/draft", args.ws, timeout=timeout, retries=2
            )
        except BlinkError as e:
            die(f"playbook {pid} was created but its first draft was not saved: {e}", 1)
    except BlinkError as e:
        die(str(e), 1)
    except KeyError as e:
        die(f"response has no {e.args[0]}: the editor API may have changed", 1)
    if draft.get("branch") != "draft":
        die(f"playbook {pid} was created but has no draft (got branch {draft.get('branch')!r})", 1)
    print(json.dumps({"id": pid, "branch": "draft", "version_id": draft.get("version_id")}, indent=2))


def rql(args, default_limit=None):
    q = load_json(args.q, "--q") if getattr(args, "q", None) else None
    if q is None and default_limit:
        q = {"limit": default_limit, "offset": 0}
    return q


def parse_kv(pairs):
    out = {}
    for p in pairs or []:
        if "=" not in p:
            die(f"--input expects key=value, got {p!r}")
        k, v = p.split("=", 1)
        try:
            out[k] = json.loads(v)  # numbers/bools/objects pass through typed
        except json.JSONDecodeError:
            out[k] = v
    return out


def main():
    ap = argparse.ArgumentParser(description="Blink REST API client")
    ap.add_argument("--ws", help="workspace id (default $BLINK_WS_ID)")
    ap.add_argument(
        "--dry-run", action="store_true", help="print the equivalent curl, send nothing"
    )
    ap.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="debug logging to stderr (method/url/status)",
    )
    ap.add_argument(
        "--http-timeout", type=float, help="HTTP timeout seconds (default API_TIMEOUT)"
    )
    sp = ap.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("endpoints", help="list every documented endpoint (offline)")
    s.add_argument("grep", nargs="?", help="case-insensitive filter")

    s = sp.add_parser(
        "call", help="raw request: call METHOD PATH  ({ws_id} auto-filled)"
    )
    s.add_argument("method")
    s.add_argument("path")
    s.add_argument("--q", help="RQL JSON (or @file)")
    s.add_argument("--data", help="JSON body (or @file)")
    s.add_argument("--param", action="append", default=[], help="extra query param k=v")

    sp.add_parser("workspaces", help="GET /user-workspaces")
    sp.add_parser("roles", help="GET /tenant/roles")

    for name, path in [
        ("playbooks", "/workspace/{ws_id}/playbooks"),
        ("executions", "/workspace/{ws_id}/executions"),
        ("connections", "/workspace/{ws_id}/connections"),
        ("connection-types", "/connection_types"),
    ]:
        s = sp.add_parser(name, help=f"GET {path}")
        s.add_argument("--q", help="RQL JSON (or @file)")
        s.set_defaults(list_path=path)

    s = sp.add_parser(
        "draft-validate",
        help="check a YAML file with the editor's validate route (writes nothing)",
    )
    s.add_argument("file", help="playbook YAML file, inside the current directory")

    s = sp.add_parser(
        "draft-save",
        help="save a YAML file over a playbook's draft (editor route, undocumented)",
    )
    s.add_argument("id", help="playbook id")
    s.add_argument("file", help="playbook YAML file, inside the current directory")
    s.add_argument("--name", help="version name: makes a new named draft version, like the UI's manual save")
    s.add_argument("--description", help="version description (needs --name)")
    s.add_argument("--yes", action="store_true", help="confirm overwriting the draft")

    s = sp.add_parser(
        "draft-create",
        help="create a playbook as the UI does: draft only, no public version (editor route, undocumented)",
    )
    s.add_argument("name", help="playbook name")
    s.add_argument("file", help="playbook YAML file, inside the current directory")
    s.add_argument("--pack", help="pack id (the UI sends one; its Workflows pack id)")
    s.add_argument("--tag", action="append", help="tag (repeatable)")
    s.add_argument("--yes", action="store_true", help="confirm creating the playbook")

    s = sp.add_parser("playbook", help="get a playbook")
    s.add_argument("id")

    s = sp.add_parser("run", help="execute a playbook")
    s.add_argument("id", help="playbook id")
    s.add_argument(
        "--input", action="append", help="input value key=value (repeatable)"
    )
    s.add_argument("--inputs", help="input_values as JSON (or @file)")
    s.add_argument("--body", help="full execute body JSON (event, runner, callback...)")
    s.add_argument(
        "--sync", action="store_true", help="run_sync=true: block and return output"
    )
    s.add_argument("--timeout", type=int, help="seconds to wait when --sync")

    s = sp.add_parser(
        "execution", help="get an execution (or its outputs/steps/inputs)"
    )
    s.add_argument("id")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--outputs", action="store_true")
    g.add_argument("--steps", action="store_true")
    g.add_argument("--inputs", action="store_true")

    s = sp.add_parser(
        "records",
        help="list case-management records (cases|alerts|tasks|observables|attachments)",
    )
    s.add_argument("table")
    s.add_argument(
        "--q", help="RQL JSON (default {limit:25,offset:0}; this endpoint requires q)"
    )
    s.add_argument(
        "--fields", action="store_true", help="list the table's fields instead"
    )

    s = sp.add_parser("table", help="list records of a (non case-mgmt) table")
    s.add_argument("table")
    s.add_argument("--q", help="RQL JSON (or @file)")

    a = ap.parse_args()
    c = a.cmd
    try:  # offline commands (endpoints) must work without the required BLINK_* settings
        level = get_settings().log_level.upper()
    except ValidationError:
        level = "INFO"
    if a.verbose:
        level = "DEBUG"
    logging.basicConfig(
        level=level, format="blink: %(levelname)s %(message)s", stream=sys.stderr
    )
    if c == "endpoints":
        for m, p, d in ENDPOINTS:
            line = f"{m:6} {p:72} {d}"
            if not a.grep or a.grep.lower() in line.lower():
                print(line)
    elif c == "call":
        params = {}
        for kv in a.param:
            if "=" not in kv:
                die(f"--param expects key=value, got {kv!r}")
            k, v = kv.split("=", 1)
            params[k] = v
        request(
            a,
            a.method.upper(),
            a.path,
            load_json(a.q, "--q"),
            load_json(a.data, "--data"),
            params,
        )
    elif c == "workspaces":
        request(a, "GET", "/user-workspaces")
    elif c == "roles":
        request(a, "GET", "/tenant/roles")
    elif hasattr(a, "list_path"):
        request(a, "GET", a.list_path, rql(a))
    elif c == "draft-validate":
        draft_validate(a)
    elif c == "draft-save":
        draft_save(a)
    elif c == "draft-create":
        draft_create(a)
    elif c == "playbook":
        request(a, "GET", f"/workspace/{{ws_id}}/playbooks/{seg(a.id)}")
    elif c == "run":
        body = load_json(a.body, "--body") or {}
        iv = dict(load_json(a.inputs, "--inputs") or {})
        iv.update(parse_kv(a.input))
        if iv:
            body.setdefault("input_values", {}).update(iv)
        params = {}
        if a.sync:
            params["run_sync"] = "true"
            if a.timeout:
                params["timeout"] = str(a.timeout)
        # a synchronous run can take up to --timeout seconds, so don't let the HTTP timeout cut it short
        request(
            a,
            "POST",
            f"/workspace/{{ws_id}}/playbooks/{seg(a.id)}/execute",
            body=body,
            params=params,
            min_timeout=(a.timeout + 10) if a.sync and a.timeout else None,
        )
    elif c == "execution":
        sfx = (
            "/outputs"
            if a.outputs
            else "/steps"
            if a.steps
            else "/context/inputs"
            if a.inputs
            else ""
        )
        request(a, "GET", f"/workspace/{{ws_id}}/executions/{seg(a.id)}{sfx}")
    elif c == "records":
        base = f"/workspace/{{ws_id}}/case_management/table/{seg(a.table)}"
        if a.fields:
            request(a, "GET", base + "/fields")
        else:
            request(a, "GET", base, rql(a, default_limit=25))
    elif c == "table":
        request(a, "GET", f"/workspace/{{ws_id}}/table/{seg(a.table)}", rql(a))


if __name__ == "__main__":
    main()
