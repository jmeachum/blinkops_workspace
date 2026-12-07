"""Fixtures shared by the blink_sync tests: a throwaway git repo and an in-memory fake of the Blink API."""

import re
import subprocess

import blink_sync as bs
import pytest


class FakeBlink:
    """Answers the endpoints blink_sync calls, from dicts."""

    def __init__(self):
        self.workspaces = {"ws1": {"name": "WS One", "display_name": "WS One"}}
        self.docs: dict[str, list[dict]] = {}  # playbook id -> version documents
        self.names: dict[str, str] = {}  # playbook id -> current list name
        self.mocks: dict[tuple, object] = {}  # (pid, step, action, state) -> output
        self.posts: list[tuple] = []
        self.calls: list[tuple] = []
        self.created_id: str | None = "new1"

    def add(self, pid, branch, vid, yaml="a: 1\n", name=None, state="signed", created_at=None, **extra):
        name = name or self.names.get(pid) or pid
        self.names[pid] = name
        doc = {
            "version_id": vid,
            "branch": branch,
            "name": name,
            "playbook": yaml,
            "state": state,
            "created_at": created_at if created_at is not None else vid * 1000,
            "created_by": "ann@example.com",
            "updated_at": 0,
            "updated_by": "",
            "source": "ui",
            "description": f"{branch} {vid}",
            "tags": [],
            **extra,
        }
        self.docs.setdefault(pid, []).append(doc)
        return doc

    def drop_branch(self, pid, branch):
        self.docs[pid] = [d for d in self.docs[pid] if d["branch"] != branch]

    def __call__(self, method, path, ws=None, **kw):
        self.calls.append((method, path, kw))
        if path == "/user-workspaces":
            return self.workspaces
        if path == "/workspace/{ws_id}/playbooks":
            if method == "POST":
                self.posts.append((path, kw.get("body")))
                return {"id": self.created_id} if self.created_id else "ok"
            q = kw["q"]
            items = [{"id": p, "name": self.names[p]} for p in self.docs]
            return {"results": items[q["offset"] : q["offset"] + q["limit"]], "total": len(items)}
        m = re.fullmatch(r"/workspace/\{ws_id\}/playbooks/([^/]+)/versions", path)
        if m:
            keys = ("version_id", "branch", "state", "created_at", "created_by", "description", "source")
            return [{k: d[k] for k in keys} for d in self.docs[m.group(1)]]
        m = re.fullmatch(r"/workspace/\{ws_id\}/playbooks/([^/]+)/version/(\w+)/(\d+)", path)
        if m:
            pid, branch, vid = m.group(1), m.group(2), int(m.group(3))
            return next(d for d in self.docs[pid] if d["branch"] == branch and d["version_id"] == vid)
        m = re.fullmatch(r"/workspace/\{ws_id\}/playbooks/([^/]+)/(draft|public)", path)
        if m:
            docs = [d for d in self.docs[m.group(1)] if d["branch"] == m.group(2)]
            return max(docs, key=lambda d: d["version_id"]) if docs else {"version_id": 0}
        m = re.fullmatch(r"/workspace/\{ws_id\}/playbooks/([^/]+)/([^/]+)/mock_output(?:/([^/]+)/(\w+))?", path)
        if m:
            pid, step, action, state = m.groups()
            if method == "POST":
                self.posts.append((pid, step, kw["body"]))
                return {}
            return self.mocks.get((pid, step, action, state), "")
        raise AssertionError(f"unexpected API call {method} {path}")


@pytest.fixture
def blink(monkeypatch):
    fake = FakeBlink()
    monkeypatch.setattr(bs, "api", fake)

    class Settings:
        BLINK_WS_ID = "ws1"

    monkeypatch.setattr(bs, "load_settings", lambda: Settings())
    return fake


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """An empty git repo that blink_sync treats as the repo root."""
    root = tmp_path / "repo"
    root.mkdir()

    def run(*a):
        subprocess.run(["git", *a], cwd=root, check=True, capture_output=True)

    run("init", "-q", "-b", "main")
    run("config", "user.name", "Test")
    run("config", "user.email", "test@example.com")
    run("config", "commit.gpgsign", "false")
    (root / "README.md").write_text("x\n")
    run("add", ".")
    run("commit", "-q", "-m", "init")
    monkeypatch.setattr(bs, "REPO_ROOT", root)
    monkeypatch.setattr(bs, "WORKSPACES", root / "workspaces")
    return root


@pytest.fixture
def git_out():
    def run(root, *a):
        return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True).stdout

    return run
