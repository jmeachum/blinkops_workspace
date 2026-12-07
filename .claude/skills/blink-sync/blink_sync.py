#!/usr/bin/env python3
"""Sync Blink playbooks (draft + published versions) into this git repo.

Every Blink playbook version becomes its own git commit, oldest first. See
docs/playbook-sync-plan.md for the design and CLAUDE.md for day-to-day use.

  uv run .claude/skills/blink-sync/blink_sync.py pull [--ws ID ...] [--all-workspaces] [--playbook ID ...]
                                    [--no-prune] [--dry-run] [--no-commit] [--no-verify]
  uv run .claude/skills/blink-sync/blink_sync.py status [--ws ID ...]
  uv run .claude/skills/blink-sync/blink_sync.py promote <playbook-dir> [--force]
  uv run .claude/skills/blink-sync/blink_sync.py mock pull|push [<playbook-dir>] [--dry-run]
  uv run .claude/skills/blink-sync/blink_sync.py create <yaml-file> --name NAME [--ws ID] [--tags T ...] [--pack ID]
                                      [--yes] [--dry-run]

Exit codes: 0 ok, 1 API error or lint errors, 2 usage/precondition error.
Config (BLINK_TENANT, BLINK_API_KEY, BLINK_WS_ID) comes from the environment or the repo-root .env.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .claude/skills/blink-sync/ -> repo root
SKILL_DIR = REPO_ROOT / ".claude" / "skills" / "blink-api"
WORKSPACES = REPO_ROOT / "workspaces"
BRANCHES = ("draft", "public")
GENERATED_GLOBS = (
    ":(glob)workspaces/*/workspace.json",
    ":(glob)workspaces/*/playbooks/*/metadata.json",
    ":(glob)workspaces/*/playbooks/*/draft/playbook.yaml",
    ":(glob)workspaces/*/playbooks/*/draft/full_playbook.json",
    ":(glob)workspaces/*/playbooks/*/public/playbook.yaml",
    ":(glob)workspaces/*/playbooks/*/public/full_playbook.json",
)
# Generated files inside each <branch>/ folder.
BRANCH_FILES = ("playbook.yaml", "full_playbook.json")
# Fields copied from a version response into metadata.json, per branch.
VERSION_FIELDS = (
    "name",
    "pack_id",
    "tags",
    "active",
    "automation_type",
    "runner",
    "used_connections",
    "used_subflows",
    "used_tables",
    "used_global_variables",
    "state",
    "updated_at",
)
# A version in any other state (e.g. "active_edit", the draft open in the editor) can still change in place:
# Blink autosaves and "Restore" rewrite it without creating a new version_id.
FINAL_STATE = "signed"
# Keys that change on every autosave; ignored when deciding whether an in-place update changed anything.
VOLATILE_KEYS = ("state", "updated_at", "updated_by")
TOKEN_RE = re.compile(r"\b(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|gh[ousr]_[A-Za-z0-9]{20,})")
PACKAGE_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info", ".pytest_cache", "build", "dist")

os.chdir(REPO_ROOT)  # config.py reads .env from the current directory
sys.path.insert(0, str(SKILL_DIR))
try:
    from blink import BlinkError, api_call, load_settings, seg  # noqa: E402
except SystemExit:
    raise
except ImportError as e:  # pragma: no cover
    sys.exit(f"blink_sync: cannot import the blink-api skill ({e}); run `uv sync` in the repo root")


# --------------------------------------------------------------------------- helpers


def die(msg: str, code: int = 2):
    print(f"blink_sync: {msg}", file=sys.stderr)
    sys.exit(code)


def info(msg: str):
    print(msg, file=sys.stderr, flush=True)


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "unnamed"


def git(*args: str, env: dict | None = None, check: bool = True) -> str:
    r = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
    )
    if check and r.returncode != 0:
        die(f"git {' '.join(args)} failed:\n{r.stdout}{r.stderr}", 1)
    return r.stdout


def rel(p: Path) -> str:
    return str(p.relative_to(REPO_ROOT))


def read_json(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def write_text(p: Path, text: str) -> bool:
    """Write only when the content changed. Returns True if the file changed."""
    if p.exists() and p.read_text(encoding="utf-8") == text:
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return True


def write_json(p: Path, data: dict) -> bool:
    return write_text(p, json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def api(method: str, path: str, ws: str | None = None, **kw):
    try:
        return api_call(method, path, ws=ws, retries=3, **kw)
    except BlinkError as e:
        die(str(e), 1)


def version_doc(v: dict) -> dict:
    """The version API response as stored in <branch>/full_playbook.json.

    The `playbook` key is left out: it is stored verbatim, unescaped, in <branch>/playbook.yaml.
    """
    return {k: val for k, val in v.items() if k != "playbook"}


def normalize_yaml(text: str | None) -> str:
    text = text or ""
    return text if text.endswith("\n") else text + "\n"


def remove_empty_dirs(top: Path):
    if not top.exists():
        return
    for d in sorted((p for p in top.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    if top.is_dir() and not any(top.iterdir()):
        top.rmdir()


# --------------------------------------------------------------------------- local index


@dataclass
class LocalPlaybook:
    dir: Path
    meta: dict


def find_workspace_dir(ws_id: str) -> Path | None:
    for p in WORKSPACES.glob("*/workspace.json"):
        meta = read_json(p)
        if meta and meta.get("id") == ws_id:
            return p.parent
    return None


def local_playbooks(ws_dir: Path) -> dict[str, LocalPlaybook]:
    out: dict[str, LocalPlaybook] = {}
    for p in sorted((ws_dir / "playbooks").glob("*/metadata.json")):
        meta = read_json(p) or {}
        if meta.get("id"):
            out[meta["id"]] = LocalPlaybook(p.parent, meta)
    return out


def playbook_dir_for(ws_dir: Path, name: str, pid: str, current: Path | None) -> Path:
    """The canonical dir for a playbook: slug of its name, or slug-<id8> on a collision."""
    base = ws_dir / "playbooks" / slugify(name)
    if base.exists() and base != current:
        return ws_dir / "playbooks" / f"{slugify(name)}-{pid[:8]}"
    return base


# --------------------------------------------------------------------------- git preconditions


def check_preconditions():
    if not git("symbolic-ref", "-q", "HEAD", check=False).strip():
        die("HEAD is detached; check out a branch before pulling")
    for marker in ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
        if (REPO_ROOT / git("rev-parse", "--git-path", marker).strip()).exists():
            die(f"a git operation is in progress ({marker}); finish or abort it first")
    if git("diff", "--cached", "--name-only").strip():
        die("the git index has staged changes; commit or unstage them first (pull makes its own commits)")
    dirty = git("status", "--porcelain", "--untracked-files=all", "--", *GENERATED_GLOBS).strip()
    if dirty:
        die(
            "generated files have uncommitted changes; discard them (git checkout / git clean) or commit them:\n"
            + dirty
        )


def commit(paths: list[str], subject: str, body: str, trailers: dict, author_ms: int | None, no_verify: bool):
    git("add", "-A", "--", *paths)
    msg = subject + "\n\n"
    if body.strip():
        msg += body.strip() + "\n\n"
    msg += "\n".join(f"{k}: {v}" for k, v in trailers.items() if v not in (None, "")) + "\n"
    env = {}
    if author_ms:
        env["GIT_AUTHOR_DATE"] = f"@{author_ms // 1000} +0000"
    args = ["commit", "--quiet", "--allow-empty", "-F", "-"]
    if no_verify:
        args.append("--no-verify")
    r = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, input=msg, text=True, capture_output=True, env={**os.environ, **env}
    )
    if r.returncode != 0:
        die(f"git commit failed for '{subject}':\n{r.stdout}{r.stderr}", 1)


# --------------------------------------------------------------------------- pull


@dataclass
class Pending:
    pid: str
    branch: str
    version_id: int
    created_at: int  # for an in-place update: the version's updated_at
    created_by: str
    description: str
    source: str
    update: bool = False  # True: version_id is already in git, but Blink changed it in place
    doc: dict | None = None  # the version response, when already fetched


def local_version_state(pb_dir: Path, meta: dict, branch: str) -> str | None:
    """The Blink `state` of the version last synced for this branch (metadata.json, else full_playbook.json)."""
    state = (meta.get(branch) or {}).get("state")
    if state is None:
        state = (read_json(pb_dir / branch / "full_playbook.json") or {}).get("state")
    return state


def changed_in_place(pb_dir: Path, branch: str, v: dict) -> bool:
    """True if version `v` differs from the copy in git, ignoring keys that change on every autosave."""
    yaml_path = pb_dir / branch / "playbook.yaml"
    local_yaml = yaml_path.read_text(encoding="utf-8") if yaml_path.exists() else None
    if local_yaml != normalize_yaml(v.get("playbook")):
        return True
    local_doc = read_json(pb_dir / branch / "full_playbook.json") or {}

    def strip(d: dict) -> dict:
        return {k: val for k, val in d.items() if k not in VOLATILE_KEYS}

    # Round-trip through JSON so the comparison matches what write_json would store.
    return strip(local_doc) != strip(json.loads(json.dumps(version_doc(v))))


def list_remote_playbooks(ws_id: str) -> list[dict]:
    out, offset = [], 0
    while True:
        page = api(
            "GET",
            "/workspace/{ws_id}/playbooks",
            ws=ws_id,
            q={"select": ["id", "name"], "limit": 1000, "offset": offset},
        )
        results = page.get("results") or []
        out.extend(results)
        offset += len(results)
        if not results or offset >= (page.get("total") or 0):
            return out


def list_versions(ws_id: str, pid: str) -> list[dict]:
    data = api("GET", f"/workspace/{{ws_id}}/playbooks/{seg(pid)}/versions", ws=ws_id)
    if isinstance(data, dict):  # the docs describe {"items": ...}; the live API returns a bare list
        data = data.get("items") or []
    return data or []


def resolve_workspaces(args) -> list[tuple[str, dict]]:
    all_ws = api("GET", "/user-workspaces")
    if args.all_workspaces:
        ids = list(all_ws)
    else:
        ids = args.ws or [load_settings().BLINK_WS_ID]
    out = []
    for ws_id in ids:
        if ws_id not in all_ws:
            die(f"workspace {ws_id} is not visible to this API key (list them with: blink.py workspaces)")
        out.append((ws_id, all_ws[ws_id]))
    return out


def sync_workspace_json(ws_id: str, ws_info: dict, commit_mode: bool, no_verify: bool) -> Path:
    ws_dir = find_workspace_dir(ws_id) or WORKSPACES / slugify(ws_info.get("name") or ws_id)
    data = {"id": ws_id, "name": ws_info.get("name"), "display_name": ws_info.get("display_name")}
    if write_json(ws_dir / "workspace.json", data) and commit_mode:
        commit(
            [rel(ws_dir / "workspace.json")],
            f"Workspace {data['display_name'] or data['name']} ({ws_dir.name}): metadata",
            "",
            {"Blink-Workspace-Id": ws_id},
            None,
            no_verify,
        )
    return ws_dir


def check_for_tokens(text: str, where: str):
    m = TOKEN_RE.search(text)
    if m:
        die(
            f"{where} contains what looks like a GitHub token ({m.group(0)[:8]}...). Refusing to commit it.\n"
            "  Remove it from the playbook in Blink (use a secret global variable instead), then pull again.",
            1,
        )


def fetch_version(ws_id: str, pid: str, branch: str, version_id: int) -> dict:
    return api("GET", f"/workspace/{{ws_id}}/playbooks/{seg(pid)}/version/{branch}/{version_id}", ws=ws_id)


def apply_version(ws_dir: Path, ws_id: str, pv: Pending, index: dict[str, LocalPlaybook], no_verify: bool):
    v = pv.doc or fetch_version(ws_id, pv.pid, pv.branch, pv.version_id)
    local = index.get(pv.pid)
    meta = dict(local.meta) if local else {"id": pv.pid, "workspace_id": ws_id}
    yaml_text = normalize_yaml(v.get("playbook"))
    check_for_tokens(json.dumps(v), f"{v.get('name')} {pv.branch} v{pv.version_id}")

    # The draft branch's name decides the folder; a published version never renames it.
    cur_dir = local.dir if local else None
    name_for_dir = v.get("name") if pv.branch == "draft" or not local else meta.get("name") or v.get("name")
    target = playbook_dir_for(ws_dir, name_for_dir, pv.pid, cur_dir)
    renamed = bool(cur_dir and cur_dir != target)
    if renamed and git("status", "--porcelain", "--untracked-files=all", "--", rel(cur_dir)).strip():
        die(
            f"{rel(cur_dir)} must be renamed to {rel(target)} (playbook renamed in Blink) but has uncommitted "
            "changes; commit or stash them, then pull again"
        )
    pb_dir = target
    try:
        if renamed:
            git("mv", rel(cur_dir), rel(target))  # stages the move of every tracked file, package/ included
        _write_and_commit(ws_dir, pv, v, meta, pb_dir, yaml_text, no_verify)
    except BaseException:
        # Interrupted (Ctrl-C), hook failure or git error: undo this version so the next pull resumes cleanly.
        info(f"rolling back {pv.branch} v{pv.version_id} of {v.get('name') or pv.pid}")
        git("reset", "-q", check=False)
        if renamed and target.exists() and not cur_dir.exists():
            target.rename(cur_dir)
        back = cur_dir if renamed else pb_dir
        for f in (back / "metadata.json", *(back / pv.branch / n for n in BRANCH_FILES)):
            if _in_head(f):
                git("checkout", "-q", "HEAD", "--", rel(f), check=False)
            else:
                f.unlink(missing_ok=True)
        if back.exists():
            remove_empty_dirs(back)
        raise
    index[pv.pid] = LocalPlaybook(pb_dir, meta)


def _in_head(f: Path) -> bool:
    return (
        subprocess.run(["git", "cat-file", "-e", f"HEAD:{rel(f)}"], cwd=REPO_ROOT, capture_output=True).returncode == 0
    )


def _write_and_commit(ws_dir: Path, pv: Pending, v: dict, meta: dict, pb_dir: Path, yaml_text: str, no_verify: bool):
    paths: list[str] = []
    write_text(pb_dir / pv.branch / "playbook.yaml", yaml_text)
    write_json(pb_dir / pv.branch / "full_playbook.json", version_doc(v))

    block = {k: v.get(k) for k in VERSION_FIELDS}
    for k in ("tags", "used_connections", "used_subflows", "used_tables", "used_global_variables"):
        block[k] = sorted(block[k] or [])
    # For an in-place update, pv carries updated_at/updated_by; keep the version's own creation fields.
    block.update(
        version_id=pv.version_id,
        created_at=(v.get("created_at") or pv.created_at) if pv.update else pv.created_at,
        created_by=(v.get("created_by") or pv.created_by) if pv.update else pv.created_by,
        source=v.get("source") or pv.source,
    )
    meta[pv.branch] = block
    if pv.branch == "draft" or "name" not in meta:
        meta["name"] = v.get("name")
    meta["has_published_version"] = bool(meta.get("public"))
    write_json(pb_dir / "metadata.json", meta)

    paths += [rel(pb_dir / "metadata.json")] + [rel(pb_dir / pv.branch / n) for n in BRANCH_FILES]
    name = v.get("name") or meta.get("name") or pv.pid
    commit(
        paths,
        f"{name} ({ws_dir.name}): {pv.branch} v{pv.version_id}" + (" (updated)" if pv.update else ""),
        pv.description,
        {
            "Blink-Playbook": name,
            "Blink-Playbook-Id": pv.pid,
            "Blink-Branch": pv.branch,
            "Blink-Version": pv.version_id,
            "Blink-Source": v.get("source") or pv.source,
            "Blink-Created-By": (v.get("created_by") or pv.created_by) if pv.update else pv.created_by,
            "Blink-Updated-At": v.get("updated_at") if pv.update else None,
            "Blink-Updated-By": v.get("updated_by") if pv.update else None,
        },
        pv.created_at,
        no_verify,
    )


def remove_generated(ws_dir: Path, lp: LocalPlaybook, reason: str, no_verify: bool, branches=BRANCHES) -> list[str]:
    """Delete generated files of a playbook (keeping any package/) and commit. Returns warnings."""
    warnings = []
    paths = []
    for b in branches:
        for n in BRANCH_FILES:
            f = lp.dir / b / n
            if f.exists():
                f.unlink()
                paths.append(rel(f))
        lp.meta.pop(b, None)
    meta_path = lp.dir / "metadata.json"
    if reason == "removed":
        meta_path.unlink(missing_ok=True)
    else:
        lp.meta["has_published_version"] = bool(lp.meta.get("public"))
        write_json(meta_path, lp.meta)
    paths.append(rel(meta_path))
    leftovers = [b for b in BRANCHES if (lp.dir / b / "package").exists()]
    if leftovers and reason == "removed":
        warnings.append(
            f"{rel(lp.dir)}: playbook was deleted in Blink; kept hand-written {', '.join(leftovers)} "
            "package(s). Delete the folder yourself if they are no longer needed."
        )
    remove_empty_dirs(lp.dir)
    name = lp.meta.get("name") or lp.meta.get("id")
    commit(
        paths,
        f"{name} ({ws_dir.name}): {reason}",
        "",
        {"Blink-Playbook": name, "Blink-Playbook-Id": lp.meta.get("id")},
        None,
        no_verify,
    )
    return warnings


def label(pv: Pending) -> str:
    return f"{pv.branch} v{pv.version_id}" + (" (updated in place)" if pv.update else "")


def check_in_place_update(ws_id: str, pid: str, branch: str, listed: dict, lp: LocalPlaybook) -> Pending | None:
    """A Pending update if the already-synced version `listed` was changed in place in Blink.

    Only versions that are not final (in Blink or in git) are fetched again, so a pull costs at most one
    extra API call per playbook branch that is being edited.
    """
    if listed.get("state") == FINAL_STATE and local_version_state(lp.dir, lp.meta, branch) == FINAL_STATE:
        return None
    v = fetch_version(ws_id, pid, branch, listed["version_id"])
    if not changed_in_place(lp.dir, branch, v):
        return None
    return Pending(
        pid,
        branch,
        listed["version_id"],
        v.get("updated_at") or listed.get("created_at") or 0,
        v.get("updated_by") or listed.get("created_by") or "",
        "",
        v.get("source") or listed.get("source") or "",
        update=True,
        doc=v,
    )


def cmd_pull(args):
    commit_mode = not (args.dry_run or args.no_commit)
    if commit_mode:
        check_preconditions()
    if args.no_verify and commit_mode:
        info("note: --no-verify: the pre-commit hook will NOT run on these commits")
    warnings: list[str] = []
    made: dict[str, int] = {}

    for ws_id, ws_info in resolve_workspaces(args):
        if commit_mode:
            ws_dir = sync_workspace_json(ws_id, ws_info, True, args.no_verify)
        else:
            ws_dir = find_workspace_dir(ws_id) or WORKSPACES / slugify(ws_info.get("name") or ws_id)
        info(f"workspace {ws_info.get('display_name') or ws_id} -> {rel(ws_dir)}")
        index = local_playbooks(ws_dir)
        remote = list_remote_playbooks(ws_id)
        if args.playbook:
            wanted = set(args.playbook)
            missing = wanted - {p["id"] for p in remote}
            if missing:
                die(f"playbook(s) not found in workspace {ws_id}: {', '.join(sorted(missing))}")
            remote = [p for p in remote if p["id"] in wanted]
        remote_names = {p["id"]: p.get("name") for p in remote}

        pending: list[Pending] = []
        unpublished: list[str] = []
        for p in remote:
            pid = p["id"]
            versions = list_versions(ws_id, pid)
            meta = index[pid].meta if pid in index else {}
            for b in BRANCHES:
                last = (meta.get(b) or {}).get("version_id", 0)
                branch_versions = [x for x in versions if x.get("branch") == b]
                if b == "public" and not branch_versions and meta.get("public"):
                    unpublished.append(pid)
                if branch_versions and last > max(x["version_id"] for x in branch_versions):
                    warnings.append(f"{remote_names[pid]}: local {b} v{last} is newer than anything in Blink")
                synced = next((x for x in branch_versions if x["version_id"] == last), None) if last else None
                if synced and pid in index:
                    upd = check_in_place_update(ws_id, pid, b, synced, index[pid])
                    if upd:
                        pending.append(upd)
                for x in branch_versions:
                    if x["version_id"] > last:
                        pending.append(
                            Pending(
                                pid,
                                b,
                                x["version_id"],
                                x.get("created_at") or 0,
                                x.get("created_by") or "",
                                x.get("description") or "",
                                x.get("source") or "",
                            )
                        )
        pending.sort(key=lambda x: (x.created_at, x.pid, x.branch, x.version_id))
        removed = [] if (args.playbook or args.no_prune) else [pid for pid in index if pid not in remote_names]

        if args.dry_run:
            for n, pv in enumerate(pending, 1):
                print(
                    f"[{n}/{len(pending)}] {remote_names[pv.pid]}: {label(pv)} ({pv.created_by}, {pv.source or 'n/a'})"
                )
            for pid in unpublished:
                print(f"unpublish: {remote_names[pid]}")
            for pid in removed:
                print(f"remove: {index[pid].meta.get('name')} ({rel(index[pid].dir)})")
            if not (pending or unpublished or removed):
                print(f"{rel(ws_dir)}: up to date")
            continue

        if args.no_commit:
            for p in remote:
                for b in BRANCHES:
                    v = api("GET", f"/workspace/{{ws_id}}/playbooks/{seg(p['id'])}/{b}", ws=ws_id)
                    if not v.get("version_id"):
                        continue  # never published: /public returns a placeholder with version_id 0
                    lp = index.get(p["id"])
                    pb_dir = lp.dir if lp else playbook_dir_for(ws_dir, p.get("name"), p["id"], None)
                    check_for_tokens(json.dumps(v), f"{p.get('name')} {b}")
                    changed = write_text(pb_dir / b / "playbook.yaml", normalize_yaml(v.get("playbook")))
                    changed |= write_json(pb_dir / b / "full_playbook.json", version_doc(v))
                    if changed:
                        info(f"wrote {rel(pb_dir / b)}/{{playbook.yaml,full_playbook.json}} (uncommitted)")
            info(
                "--no-commit: files left uncommitted and metadata.json unchanged; "
                "discard them (git checkout/clean) before the next normal pull"
            )
            continue

        for n, pv in enumerate(pending, 1):
            info(f"[{n}/{len(pending)}] {remote_names[pv.pid]}: {label(pv)}")
            apply_version(ws_dir, ws_id, pv, index, args.no_verify)
            made[remote_names[pv.pid]] = made.get(remote_names[pv.pid], 0) + 1
        for pid in unpublished:
            warnings += remove_generated(ws_dir, index[pid], "unpublished", args.no_verify, branches=("public",))
            made[remote_names[pid]] = made.get(remote_names[pid], 0) + 1
        for pid in removed:
            name = index[pid].meta.get("name") or pid
            warnings += remove_generated(ws_dir, index[pid], "removed", args.no_verify)
            made[name] = made.get(name, 0) + 1

    if commit_mode:
        if made:
            print("commits made:")
            for name, count in sorted(made.items()):
                print(f"  {count:4}  {name}")
        else:
            print("up to date: no new versions")
        for line in drift_report():
            print(line)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)


# --------------------------------------------------------------------------- status / lint


def packages_differ(a: Path, b: Path) -> bool:
    if a.exists() != b.exists():
        return True
    if not a.exists():
        return False
    ignore = ["__pycache__", ".pytest_cache", "build", "dist"]

    def walk(c: filecmp.dircmp) -> bool:
        if c.left_only or c.right_only or c.diff_files or c.funny_files:
            return any(not n.endswith((".pyc", ".egg-info")) for n in c.left_only + c.right_only + c.diff_files)
        return any(walk(s) for s in c.subdirs.values())

    return walk(filecmp.dircmp(a, b, ignore=ignore))


def all_playbook_dirs(ws_filter: list[str] | None) -> list[tuple[Path, Path]]:
    out = []
    for wj in sorted(WORKSPACES.glob("*/workspace.json")):
        ws = read_json(wj) or {}
        if ws_filter and ws.get("id") not in ws_filter:
            continue
        for d in sorted((wj.parent / "playbooks").glob("*")):
            if d.is_dir():
                out.append((wj.parent, d))
    return out


def drift_report(ws_filter: list[str] | None = None) -> list[str]:
    lines = []
    for _, d in all_playbook_dirs(ws_filter):
        draft, public = d / "draft" / "playbook.yaml", d / "public" / "playbook.yaml"
        if not (d / "metadata.json").exists():
            lines.append(f"  {rel(d)}: deleted in Blink; only hand-written package(s) remain")
            continue
        notes = []
        if draft.exists() and not public.exists():
            notes.append("never published")
        elif draft.exists() and public.exists() and draft.read_text() != public.read_text():
            notes.append("draft differs from public")
        if packages_differ(d / "draft" / "package", d / "public" / "package"):
            notes.append("draft/package differs from public/package")
        meta = read_json(d / "metadata.json") or {}
        state = local_version_state(d, meta, "draft") if draft.exists() else None
        if state and state != FINAL_STATE:
            v = (meta.get("draft") or {}).get("version_id")
            notes.append(f"draft v{v} is still open for editing in Blink ({state}); pull may update it in place")
        if notes:
            lines.append(f"  {rel(d)}: {'; '.join(notes)}")
    return (["unpublished work:"] + lines) if lines else []


def repo_url_pattern() -> re.Pattern:
    url = git("remote", "get-url", "origin", check=False).strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?$", url)
    owner, repo = (m.group(1), m.group(2)) if m else ("jmeachum", "blinkops_workspace")
    return re.compile(
        rf"git\+(?:https?|ssh)://(?:[^@\s/]+@)?github\.com[:/]{re.escape(owner)}/{re.escape(repo)}(?:\.git)?"
        r"(?:@(?P<ref>[^#\s]+))?(?:#subdirectory=(?P<sub>[^\s&\"']+))?",
        re.IGNORECASE,
    )


def lint_pip_lines(path: Path, branch: str, tags: set[str]) -> list[tuple[str, str]]:
    """Return (level, message) pairs for Pip Install lines in a playbook.yaml that point at this repo."""
    out = []
    text = path.read_text(encoding="utf-8")
    for m in repo_url_pattern().finditer(text):
        ref, sub = m.group("ref"), m.group("sub")
        line = m.group(0)
        pinned = bool(ref) and (ref in tags or re.fullmatch(r"[0-9a-f]{7,40}", ref) is not None)
        if not pinned:
            out.append(
                (
                    "error" if branch == "public" else "warning",
                    f"unpinned ref '{ref or '(none)'}' — pin a tag or commit SHA: {line}",
                )
            )
        if branch == "public" and sub and "/draft/package" in sub:
            out.append(("error", f"published playbook installs the DRAFT package: {line}"))
        if sub and not (REPO_ROOT / sub).is_dir():
            out.append(("warning", f"subdirectory '{sub}' does not exist in this repo: {line}"))
        if not sub:
            out.append(("warning", f"installs the whole repo (no #subdirectory=): {line}"))
    return out


def cmd_status(args):
    for line in drift_report(args.ws) or ["no unpublished work"]:
        print(line)
    tags = set(git("tag", "-l").split())
    errors = 0
    for _, d in all_playbook_dirs(args.ws):
        for b in BRANCHES:
            f = d / b / "playbook.yaml"
            if not f.exists():
                continue
            for level, msg in lint_pip_lines(f, b, tags):
                errors += level == "error"
                print(f"{level}: {rel(f)}: {msg}")
    if errors:
        sys.exit(1)


# --------------------------------------------------------------------------- promote


def cmd_promote(args):
    d = Path(args.playbook_dir).resolve()
    src, dst = d / "draft" / "package", d / "public" / "package"
    if not (d / "metadata.json").exists() or WORKSPACES not in d.parents:
        die(f"{args.playbook_dir} is not a playbook folder under workspaces/")
    if not src.is_dir():
        die(f"{rel(src)} does not exist; nothing to promote")
    if dst.exists() and not args.force:
        dirty = git("status", "--porcelain", "--untracked-files=all", "--", rel(dst)).strip()
        if dirty:
            die(f"{rel(dst)} has uncommitted changes (use --force to overwrite):\n{dirty}")
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=PACKAGE_IGNORE)
    print(f"copied {rel(src)} -> {rel(dst)}")
    print(
        "next: commit and tag, point the Pip Install line at @<tag>#subdirectory="
        + rel(dst)
        + ", publish in Blink, then pull"
    )


# --------------------------------------------------------------------------- mock outputs

# Blink stores a step's mock output outside the playbook YAML (only the enable flags are in the YAML), behind an
# undocumented endpoint, one value per step/action/state. They live in <pb>/draft/mock_outputs.json, hand-written:
#   {"<step id>": {"<action name>": {"completed": <output>, "failed": <output>, "timeout": <output>}}}
MOCK_STATES = ("completed", "failed", "timeout")
MOCK_FILE = "mock_outputs.json"
_STEP_RE = re.compile(r"^(\s*)- action:\s*(\S+)\s*$")
_KEY_RE = re.compile(r"^(\s*)(id|mock_output_enabled):\s*(.*?)\s*$")


def mock_steps(yaml_text: str) -> list[tuple[str, str, bool]]:
    """(step id, action name, mock_output_enabled) for every step in a playbook YAML.

    A line scan, not a YAML parse (the project has no YAML library): a step starts at `- action: X` and its own
    keys are the ones indented like `action`.
    """
    steps: list[tuple[str, str, bool]] = []
    cur: dict | None = None
    for line in yaml_text.splitlines():
        m = _STEP_RE.match(line)
        if m:
            cur = {"action": m.group(2), "indent": len(m.group(1)) + 2, "id": None, "mock": False}
            steps.append(cur)  # type: ignore[arg-type]
            continue
        k = _KEY_RE.match(line)
        if cur and k and len(k.group(1)) == cur["indent"]:
            if k.group(2) == "id":
                cur["id"] = k.group(3).strip("\"'")
            else:
                cur["mock"] = k.group(3).lower() == "true"
    return [(c["id"], c["action"], c["mock"]) for c in steps if c["id"]]  # type: ignore[index]


def playbook_target(playbook_dir: str) -> tuple[Path, str, str]:
    """(playbook folder, workspace id, playbook id) for a folder under workspaces/."""
    d = Path(playbook_dir).resolve()
    meta = read_json(d / "metadata.json")
    ws = read_json(d.parent.parent / "workspace.json")
    if not meta or not ws or WORKSPACES not in d.parents:
        die(f"{playbook_dir} is not a playbook folder under workspaces/")
    return d, ws["id"], meta["id"]


def mock_path(pid: str, step: str, action: str, state: str | None = None) -> str:
    base = f"/workspace/{{ws_id}}/playbooks/{seg(pid)}/{seg(step)}/mock_output"
    return base if state is None else f"{base}/{seg(action)}/{state}"


def mock_pull(d: Path, ws_id: str, pid: str, dry_run: bool):
    yaml_file = d / "draft" / "playbook.yaml"
    if not yaml_file.exists():
        return
    found: dict = {}
    for step, action, enabled in mock_steps(yaml_file.read_text()):
        if not enabled:
            continue
        for state in MOCK_STATES:
            out = api("GET", mock_path(pid, step, action, state), ws=ws_id)
            if out not in ("", None):  # "" = no mock saved for that state
                found.setdefault(step, {}).setdefault(action, {})[state] = out
    if not found:
        return
    if dry_run:
        print(f"{rel(d / 'draft' / MOCK_FILE)}:\n{json.dumps(found, indent=2, sort_keys=True, ensure_ascii=False)}")
    elif write_json(d / "draft" / MOCK_FILE, found):
        print(f"wrote {rel(d / 'draft' / MOCK_FILE)}")


def save_draft(ws_id: str, pid: str, dry_run: bool):
    """Do what the editor's save button does: sign the current draft as it is (undocumented endpoint)."""
    drafts = [v for v in list_versions(ws_id, pid) if v.get("branch") == "draft"]
    if not drafts:
        die("no draft version to save")
    latest = max(drafts, key=lambda v: v["version_id"])
    doc = fetch_version(ws_id, pid, "draft", latest["version_id"])
    print(f"{'would save' if dry_run else 'save'} draft v{latest['version_id']}")
    if dry_run:
        return
    body = {
        "playbook": doc.get("playbook"),
        "generation_id": doc.get("playbook_version_generation_id"),
        "version_name": "Mock outputs",
        "version_description": "Saved by blink-sync mock push",
        "source": "manual",
    }
    api("POST", f"/workspace/{{ws_id}}/playbooks/{seg(pid)}/versions/{seg(latest['id'])}/save", ws=ws_id, body=body)


def mock_push(d: Path, ws_id: str, pid: str, dry_run: bool, save: bool = False):
    f = d / "draft" / MOCK_FILE
    data = read_json(f)
    if data is None:
        die(f"{rel(f)} does not exist; nothing to push")
    sends = []
    for step, actions in data.items():
        for action, states in actions.items():
            for state, out in states.items():
                if state not in MOCK_STATES:
                    die(f"{rel(f)}: unknown state {state!r} for {step}/{action} (use {', '.join(MOCK_STATES)})")
                sends.append((step, action, state, out))
    for step, action, state, out in sends:
        print(f"{'would set' if dry_run else 'set'} {step} {action} {state}")
        if not dry_run:
            body = {"state": state, "output": out, "action_name": action}
            api("POST", mock_path(pid, step, action), ws=ws_id, body=body)
    if save:
        save_draft(ws_id, pid, dry_run)
    else:
        print("note: enable the mock on the step in the Blink editor; the flags are part of the playbook YAML")
        print("note: the editor may not show it until the draft is saved; use --save")


def cmd_mock(args):
    if args.playbook_dir:
        targets = [playbook_target(args.playbook_dir)]
    elif args.action == "pull":  # every playbook already synced into the repo
        targets = []
        for ws_dir, d in all_playbook_dirs(None):
            targets.append((d, read_json(ws_dir / "workspace.json")["id"], read_json(d / "metadata.json")["id"]))
        if not targets:
            die("no playbooks in workspaces/ yet; run `pull` first")
    else:
        die("push needs a playbook folder")
    for d, ws_id, pid in targets:
        if args.action == "pull":
            mock_pull(d, ws_id, pid, args.dry_run)
        else:
            mock_push(d, ws_id, pid, args.dry_run, args.save)


# --------------------------------------------------------------------------- create


def cmd_create(args):
    path = Path(args.yaml_file)
    if not path.is_file():
        die(f"{args.yaml_file} is not a file")
    text = path.read_text(encoding="utf-8")
    check_for_tokens(text, args.yaml_file)
    body = {"name": args.name, "playbook": text}
    if args.tags:
        body["tags"] = args.tags
    if args.pack:
        body["pack_id"] = args.pack
    ws = args.ws or load_settings().BLINK_WS_ID
    if args.dry_run:
        print(json.dumps({"method": "POST", "path": f"/workspace/{ws}/playbooks", "body": body}, indent=2))
        return
    if not args.yes:
        die(
            "creating a playbook in Blink PUBLISHES it immediately. Re-run with --yes to confirm "
            "(or --dry-run to see the request)."
        )
    created = api("POST", "/workspace/{ws_id}/playbooks", ws=ws, body=body)
    pid = created.get("id") if isinstance(created, dict) else None
    print(f"created playbook {args.name!r} id={pid}")
    if pid:
        print(f"pulling it: uv run .claude/skills/blink-sync/blink_sync.py pull --ws {ws} --playbook {pid}")
        cmd_pull(
            argparse.Namespace(
                ws=[ws],
                all_workspaces=False,
                playbook=[pid],
                no_prune=True,
                dry_run=False,
                no_commit=False,
                no_verify=False,
            )
        )


# --------------------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser(description="Sync Blink playbooks into git, one commit per Blink version.")
    sp = ap.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("pull", help="commit every new Blink version, oldest first")
    s.add_argument("--ws", action="append", help="workspace id (repeatable; default $BLINK_WS_ID)")
    s.add_argument("--all-workspaces", action="store_true", help="every workspace the API key can see")
    s.add_argument("--playbook", action="append", help="only this playbook id (repeatable; disables prune)")
    s.add_argument("--no-prune", action="store_true", help="keep playbooks that were deleted in Blink")
    s.add_argument("--dry-run", action="store_true", help="list the versions that would be committed")
    s.add_argument("--no-commit", action="store_true", help="write the latest YAML only; no commits")
    s.add_argument("--no-verify", action="store_true", help="skip the pre-commit hook (explicit opt-in)")
    s.set_defaults(func=cmd_pull)

    s = sp.add_parser("status", help="unpublished work and Pip Install line lint (offline)")
    s.add_argument("--ws", action="append", help="workspace id (repeatable; default all)")
    s.set_defaults(func=cmd_status)

    s = sp.add_parser("promote", help="copy draft/package to public/package (offline)")
    s.add_argument("playbook_dir")
    s.add_argument("--force", action="store_true", help="overwrite uncommitted changes in public/package")
    s.set_defaults(func=cmd_promote)

    s = sp.add_parser("mock", help="save step mock outputs (undocumented API) to / from draft/mock_outputs.json")
    s.add_argument("action", choices=("pull", "push"))
    s.add_argument("playbook_dir", nargs="?", help="playbook folder (pull: default every synced playbook)")
    s.add_argument("--dry-run", action="store_true", help="pull: print instead of writing; push: send nothing")
    s.add_argument("--save", action="store_true", help="push: also save the draft, like the editor's save button")
    s.set_defaults(func=cmd_mock)

    s = sp.add_parser("create", help="create (and publish!) a new playbook from a YAML file")
    s.add_argument("yaml_file")
    s.add_argument("--name", required=True)
    s.add_argument("--ws", help="workspace id (default $BLINK_WS_ID)")
    s.add_argument("--tags", nargs="*")
    s.add_argument("--pack", help="automation pack id")
    s.add_argument("--yes", action="store_true", help="confirm: the new playbook is published immediately")
    s.add_argument("--dry-run", action="store_true", help="print the request; send nothing")
    s.set_defaults(func=cmd_create)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
