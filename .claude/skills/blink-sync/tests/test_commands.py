"""status/lint, promote, mock pull/push, create, helpers and the CLI entry point."""

import argparse
import json
import subprocess
import sys

import blink_sync as bs
import pytest

SHA = "0123abc"
PKG = "workspaces/ws-one/playbooks/hello"


def pip(ref="v1", sub=f"{PKG}/public/package", host="github.com/jmeachum/blinkops_workspace.git"):
    ref = f"@{ref}" if ref else ""
    sub = f"#subdirectory={sub}" if sub else ""
    return f"cmd: pip install git+https://{host}{ref}{sub}\n"


@pytest.fixture
def pb(repo):
    """A synced-looking playbook folder: workspace.json, metadata.json, draft/playbook.yaml."""
    root = repo / "workspaces" / "ws-one"
    bs.write_json(root / "workspace.json", {"id": "ws1", "name": "WS One", "display_name": "WS One"})
    d = root / "playbooks" / "hello"
    bs.write_json(d / "metadata.json", {"id": "pb1", "name": "Hello", "draft": {"version_id": 1, "state": "signed"}})
    (d / "draft").mkdir()
    (d / "draft" / "playbook.yaml").write_text("a: 1\n")
    return d


# ------------------------------------------------------------------ small helpers


def test_slugify():
    assert bs.slugify("Hello, World!") == "hello-world"
    assert bs.slugify("") == "unnamed" and bs.slugify(None) == "unnamed" and bs.slugify("!!!") == "unnamed"


def test_normalize_yaml():
    assert bs.normalize_yaml(None) == "\n"
    assert bs.normalize_yaml("a") == "a\n" and bs.normalize_yaml("a\n") == "a\n"


def test_write_text_only_reports_real_changes(tmp_path):
    p = tmp_path / "d" / "f.txt"
    assert bs.write_text(p, "x") is True
    assert bs.write_text(p, "x") is False
    assert bs.write_text(p, "y") is True


def test_write_json_is_sorted_and_stable(tmp_path):
    p = tmp_path / "f.json"
    bs.write_json(p, {"b": 1, "a": "é"})
    assert p.read_text() == '{\n  "a": "é",\n  "b": 1\n}\n'
    assert bs.write_json(p, {"a": "é", "b": 1}) is False


def test_read_json_missing_is_none(tmp_path):
    assert bs.read_json(tmp_path / "nope.json") is None


def test_version_doc_drops_the_playbook_key():
    assert bs.version_doc({"playbook": "x", "name": "n"}) == {"name": "n"}


def test_remove_empty_dirs(tmp_path):
    (tmp_path / "top" / "a" / "b").mkdir(parents=True)
    (tmp_path / "top" / "keep").mkdir()
    (tmp_path / "top" / "keep" / "f").write_text("x")
    bs.remove_empty_dirs(tmp_path / "top")
    assert not (tmp_path / "top" / "a").exists() and (tmp_path / "top" / "keep" / "f").exists()
    bs.remove_empty_dirs(tmp_path / "missing")
    (tmp_path / "solo" / "x").mkdir(parents=True)
    bs.remove_empty_dirs(tmp_path / "solo")
    assert not (tmp_path / "solo").exists()


def test_playbook_dir_for_collisions(repo):
    ws = repo / "workspaces" / "ws-one"
    assert bs.playbook_dir_for(ws, "Hello", "abcdef123", None) == ws / "playbooks" / "hello"
    (ws / "playbooks" / "hello").mkdir(parents=True)
    assert bs.playbook_dir_for(ws, "Hello", "abcdef123", None) == ws / "playbooks" / "hello-abcdef12"
    assert bs.playbook_dir_for(ws, "Hello", "abcdef123", ws / "playbooks" / "hello") == ws / "playbooks" / "hello"


def test_find_workspace_dir_and_local_playbooks(pb):
    ws = pb.parent.parent
    assert bs.find_workspace_dir("ws1") == ws and bs.find_workspace_dir("zzz") is None
    (ws / "playbooks" / "empty").mkdir()
    bs.write_json(ws / "playbooks" / "empty" / "metadata.json", {"name": "no id"})
    index = bs.local_playbooks(ws)
    assert list(index) == ["pb1"] and index["pb1"].dir == pb


def test_check_for_tokens():
    bs.check_for_tokens("nothing here", "x")
    for tok in ("ghp_" + "a" * 25, "github_pat_" + "b" * 25, "gho_" + "c" * 25):
        with pytest.raises(SystemExit):
            bs.check_for_tokens(f"x {tok} y", "where")


def test_die_and_info_write_to_stderr(capsys):
    bs.info("hi")
    with pytest.raises(SystemExit) as e:
        bs.die("bad", 3)
    assert e.value.code == 3 and capsys.readouterr().err == "hi\nblink_sync: bad\n"


def test_git_failure_dies(repo):
    with pytest.raises(SystemExit) as e:
        bs.git("not-a-command")
    assert e.value.code == 1
    assert bs.git("not-a-command", check=False) == ""


def test_api_wrapper_turns_blink_errors_into_exit(monkeypatch):
    monkeypatch.undo()  # use the real bs.api

    def raise_it(*a, **k):
        raise bs.BlinkError("down", 500)

    monkeypatch.setattr(bs, "api_call", raise_it)
    with pytest.raises(SystemExit) as e:
        bs.api("GET", "/x")
    assert e.value.code == 1
    monkeypatch.setattr(bs, "api_call", lambda m, p, ws=None, retries=0, **kw: (m, p, ws, retries))
    assert bs.api("GET", "/x", ws="w") == ("GET", "/x", "w", 3)


# ------------------------------------------------------------------ packages_differ / drift


def test_packages_differ(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    assert bs.packages_differ(a, b) is False  # neither exists
    a.mkdir()
    assert bs.packages_differ(a, b) is True  # only one exists
    b.mkdir()
    for d in (a, b):
        (d / "sub").mkdir()
        (d / "sub" / "m.py").write_text("x = 1\n")
    assert bs.packages_differ(a, b) is False
    (b / "sub" / "m.py").write_text("x = 2\n")
    assert bs.packages_differ(a, b) is True
    (b / "sub" / "m.py").write_text("x = 1\n")
    (b / "sub" / "__pycache__").mkdir()
    (b / "sub" / "m.pyc").write_bytes(b"x")
    assert bs.packages_differ(a, b) is False  # caches and .pyc are ignored
    (b / "extra.py").write_text("")
    assert bs.packages_differ(a, b) is True


def test_drift_report(pb):
    assert any("never published" in line for line in bs.drift_report())
    (pb / "public").mkdir()
    (pb / "public" / "playbook.yaml").write_text("a: 2\n")
    assert any("draft differs from public" in line for line in bs.drift_report())
    (pb / "public" / "playbook.yaml").write_text("a: 1\n")
    assert bs.drift_report() == []
    (pb / "draft" / "package").mkdir()
    assert any("package differs" in line for line in bs.drift_report())
    meta = bs.read_json(pb / "metadata.json")
    meta["draft"]["state"] = "active_edit"
    bs.write_json(pb / "metadata.json", meta)
    assert any("still open for editing" in line for line in bs.drift_report())
    assert bs.drift_report(["other-ws"]) == []


def test_drift_report_flags_playbook_deleted_in_blink(pb):
    (pb / "metadata.json").unlink()
    assert any("not synced from Blink" in line for line in bs.drift_report())


# ------------------------------------------------------------------ status / lint


def lint(pb, text, branch="public", tags=()):
    f = pb / branch / "playbook.yaml"
    f.parent.mkdir(exist_ok=True)
    f.write_text(text)
    return bs.lint_pip_lines(f, branch, set(tags))


def test_lint_accepts_pinned_public_package(pb):
    (pb / "public" / "package").mkdir(parents=True)
    assert lint(pb, pip("v1"), tags={"v1"}) == []
    assert lint(pb, pip(SHA)) == []


def test_lint_unpinned_ref_is_error_on_public_warning_on_draft(pb):
    (pb / "public" / "package").mkdir(parents=True)
    (pb / "draft" / "package").mkdir(parents=True)
    out = lint(pb, pip("main"))
    assert out[0][0] == "error" and "unpinned" in out[0][1]
    assert lint(pb, pip(None), )[0][0] == "error"
    out = lint(pb, pip("main", f"{PKG}/draft/package"), branch="draft")
    assert out == [("warning", out[0][1])]


def test_lint_public_must_not_install_draft_package(pb):
    (pb / "draft" / "package").mkdir(parents=True)
    out = lint(pb, pip("v1", f"{PKG}/draft/package"), tags={"v1"})
    assert [lvl for lvl, _ in out] == ["error"] and "DRAFT" in out[0][1]


def test_lint_missing_subdirectory_and_whole_repo_warn(pb):
    assert lint(pb, pip("v1", "no/such/dir"), tags={"v1"})[0][0] == "warning"
    out = lint(pb, pip("v1", None), tags={"v1"})
    assert out and "whole repo" in out[0][1]


def test_lint_follows_the_origin_remote_and_token_urls(pb, repo):
    subprocess.run(["git", "remote", "add", "origin", "git@github.com:acme/widgets.git"], cwd=repo, check=True)
    (pb / "public" / "package").mkdir(parents=True)
    other_repo = pip("main", host="github.com/jmeachum/blinkops_workspace.git")
    assert lint(pb, other_repo) == []  # a different repo than origin: not linted
    own = pip("main", host="tok@github.com/acme/widgets.git")
    assert lint(pb, own)[0][0] == "error"


def test_status_prints_and_exits_1_on_errors(pb, capsys):
    (pb / "public").mkdir()
    (pb / "public" / "playbook.yaml").write_text(pip("main"))
    with pytest.raises(SystemExit) as e:
        bs.cmd_status(argparse.Namespace(ws=None))
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert "error:" in out and "unpinned" in out


def test_status_clean(pb, capsys):
    (pb / "public").mkdir()
    (pb / "public" / "playbook.yaml").write_text("a: 1\n")
    bs.cmd_status(argparse.Namespace(ws=None))
    assert "no unpublished work" in capsys.readouterr().out


# ------------------------------------------------------------------ promote


def promote(pb, force=False):
    bs.cmd_promote(argparse.Namespace(playbook_dir=str(pb), force=force))


def test_promote_copies_draft_package_and_skips_caches(pb, capsys):
    src = pb / "draft" / "package"
    (src / "pkg").mkdir(parents=True)
    (src / "pkg" / "m.py").write_text("x = 1\n")
    (src / "pkg" / "__pycache__").mkdir()
    (src / "pkg" / "__pycache__" / "m.pyc").write_bytes(b"x")
    promote(pb)
    assert (pb / "public" / "package" / "pkg" / "m.py").read_text() == "x = 1\n"
    assert not (pb / "public" / "package" / "pkg" / "__pycache__").exists()
    assert "copied" in capsys.readouterr().out


def test_promote_replaces_existing_public_package(pb):
    (pb / "draft" / "package").mkdir()
    (pb / "draft" / "package" / "new.py").write_text("")
    (pb / "public" / "package").mkdir(parents=True)
    (pb / "public" / "package" / "old.py").write_text("")
    promote(pb, force=True)
    assert (pb / "public" / "package" / "new.py").exists() and not (pb / "public" / "package" / "old.py").exists()


def test_promote_refuses_uncommitted_public_changes_unless_forced(pb, repo):
    (pb / "draft" / "package").mkdir()
    (pb / "draft" / "package" / "m.py").write_text("v = 1\n")
    (pb / "public" / "package").mkdir(parents=True)
    (pb / "public" / "package" / "m.py").write_text("v = 0\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)
    (pb / "public" / "package" / "m.py").write_text("hand edit\n")
    with pytest.raises(SystemExit):
        promote(pb)
    promote(pb, force=True)
    assert (pb / "public" / "package" / "m.py").read_text() == "v = 1\n"


def test_promote_validates_the_folder(pb, tmp_path):
    with pytest.raises(SystemExit):
        promote(pb)  # no draft/package
    with pytest.raises(SystemExit):
        promote(tmp_path)  # not a playbook folder


# ------------------------------------------------------------------ mock outputs


STEPS_YAML = """\
workflow:
  steps:
    - action: slack.post
      id: S1
      mock_output_enabled: true
    - action: http.get
      id: 'S2'
      mock_output_enabled: false
    - action: run_python
      id: S3
      parameters:
        id: not-a-step-id
        mock_output_enabled: true
    - action: orphan
"""


def test_mock_steps_scans_ids_and_flags():
    assert bs.mock_steps(STEPS_YAML) == [
        ("S1", "slack.post", True),
        ("S2", "http.get", False),
        ("S3", "run_python", False),
    ]


def test_mock_path_encodes_segments():
    assert bs.mock_path("p", "s", "a/b") == "/workspace/{ws_id}/playbooks/p/s/mock_output"
    assert bs.mock_path("p", "s", "a/b", "failed").endswith("/mock_output/a%2Fb/failed")


def test_playbook_target(pb):
    assert bs.playbook_target(str(pb)) == (pb.resolve(), "ws1", "pb1")
    with pytest.raises(SystemExit):
        bs.playbook_target(str(pb.parent))


def mock_args(action, d=None, dry_run=False):
    return argparse.Namespace(action=action, playbook_dir=str(d) if d else None, dry_run=dry_run)


def test_mock_pull_saves_enabled_steps_only(pb, blink, capsys):
    (pb / "draft" / "playbook.yaml").write_text(STEPS_YAML)
    blink.mocks[("pb1", "S1", "slack.post", "completed")] = {"ok": True}
    blink.mocks[("pb1", "S1", "slack.post", "failed")] = ""  # nothing saved for this state
    bs.cmd_mock(mock_args("pull", pb))
    saved = json.loads((pb / "draft" / "mock_outputs.json").read_text())
    assert saved == {"S1": {"slack.post": {"completed": {"ok": True}}}}
    assert "wrote" in capsys.readouterr().out
    assert not any("S2" in c[1] for c in blink.calls)
    capsys.readouterr()
    bs.cmd_mock(mock_args("pull", pb))  # unchanged: nothing to report
    assert capsys.readouterr().out == ""


def test_mock_pull_dry_run_prints_instead_of_writing(pb, blink, capsys):
    (pb / "draft" / "playbook.yaml").write_text(STEPS_YAML)
    blink.mocks[("pb1", "S1", "slack.post", "timeout")] = "late"
    bs.cmd_mock(mock_args("pull", pb, dry_run=True))
    assert '"timeout": "late"' in capsys.readouterr().out
    assert not (pb / "draft" / "mock_outputs.json").exists()


def test_mock_pull_without_mocks_or_yaml_writes_nothing(pb, blink):
    bs.cmd_mock(mock_args("pull", pb))  # a: 1 has no steps
    (pb / "draft" / "playbook.yaml").unlink()
    bs.cmd_mock(mock_args("pull", pb))
    assert not (pb / "draft" / "mock_outputs.json").exists()


def test_mock_pull_defaults_to_every_synced_playbook(pb, blink):
    (pb / "draft" / "playbook.yaml").write_text(STEPS_YAML)
    blink.mocks[("pb1", "S1", "slack.post", "completed")] = 1
    bs.cmd_mock(mock_args("pull"))
    assert (pb / "draft" / "mock_outputs.json").exists()


def test_mock_pull_everything_needs_synced_playbooks(repo):
    with pytest.raises(SystemExit):
        bs.cmd_mock(mock_args("pull"))


def test_mock_push_sends_each_state(pb, blink, capsys):
    bs.write_json(pb / "draft" / "mock_outputs.json", {"S1": {"slack.post": {"completed": {"a": 1}, "failed": "x"}}})
    bs.cmd_mock(mock_args("push", pb))
    assert blink.posts == [
        ("pb1", "S1", {"state": "completed", "output": {"a": 1}, "action_name": "slack.post"}),
        ("pb1", "S1", {"state": "failed", "output": "x", "action_name": "slack.post"}),
    ]
    assert "enable the mock" in capsys.readouterr().out


def test_mock_push_dry_run_sends_nothing(pb, blink, capsys):
    bs.write_json(pb / "draft" / "mock_outputs.json", {"S1": {"a": {"completed": 1}}})
    bs.cmd_mock(mock_args("push", pb, dry_run=True))
    assert blink.posts == [] and "would set S1 a completed" in capsys.readouterr().out


def test_mock_push_errors(pb, blink):
    with pytest.raises(SystemExit):
        bs.cmd_mock(mock_args("push", pb))  # no file
    bs.write_json(pb / "draft" / "mock_outputs.json", {"S1": {"a": {"bogus": 1}}})
    with pytest.raises(SystemExit):
        bs.cmd_mock(mock_args("push", pb))
    with pytest.raises(SystemExit):
        bs.cmd_mock(mock_args("push"))  # push needs a folder
    assert blink.posts == []


# ------------------------------------------------------------------ create


def create_args(yaml_file, **kw):
    base = dict(name="New", ws=None, tags=None, pack=None, yes=False, dry_run=False)
    return argparse.Namespace(yaml_file=str(yaml_file), **{**base, **kw})


@pytest.fixture
def yaml_file(tmp_path):
    f = tmp_path / "pb.yaml"
    f.write_text("a: 1\n")
    return f


def test_create_dry_run_shows_the_request(blink, yaml_file, capsys):
    bs.cmd_create(create_args(yaml_file, dry_run=True, tags=["t"], pack="p1"))
    req = json.loads(capsys.readouterr().out)
    assert req["path"] == "/workspace/ws1/playbooks"
    assert req["body"] == {"name": "New", "playbook": "a: 1\n", "tags": ["t"], "pack_id": "p1"}
    assert blink.posts == []


def test_create_requires_confirmation(blink, yaml_file):
    with pytest.raises(SystemExit):
        bs.cmd_create(create_args(yaml_file))
    assert blink.posts == []


def test_create_posts_then_pulls_that_playbook(blink, yaml_file, monkeypatch, capsys):
    pulled = []
    monkeypatch.setattr(bs, "check_preconditions", lambda: None)  # git state is covered elsewhere; CI is detached
    monkeypatch.setattr(bs, "cmd_pull", pulled.append)
    bs.cmd_create(create_args(yaml_file, yes=True, ws="ws9"))
    assert blink.posts[0][1]["name"] == "New"
    assert "id='new1'" not in capsys.readouterr().out
    assert pulled[0].ws == ["ws9"] and pulled[0].playbook == ["new1"] and pulled[0].no_prune is True


def test_create_without_returned_id_skips_pull(blink, yaml_file, monkeypatch, capsys):
    blink.created_id = None
    monkeypatch.setattr(bs, "check_preconditions", lambda: None)  # CI checks out a detached HEAD
    monkeypatch.setattr(bs, "cmd_pull", lambda a: pytest.fail("should not pull"))
    bs.cmd_create(create_args(yaml_file, yes=True))
    assert "id=None" in capsys.readouterr().out


def test_create_rejects_missing_file_and_tokens(blink, tmp_path):
    with pytest.raises(SystemExit):
        bs.cmd_create(create_args(tmp_path / "missing.yaml", yes=True))
    leaky = tmp_path / "leaky.yaml"
    leaky.write_text("t: ghp_" + "z" * 30)
    with pytest.raises(SystemExit):
        bs.cmd_create(create_args(leaky, yes=True))
    assert blink.posts == []


# ------------------------------------------------------------------ CLI entry point


@pytest.mark.parametrize(
    "argv,func",
    [
        (["pull", "--dry-run", "--ws", "a", "--ws", "b"], "cmd_pull"),
        (["status"], "cmd_status"),
        (["promote", "some/dir", "--force"], "cmd_promote"),
        (["mock", "pull"], "cmd_mock"),
        (["create", "f.yaml", "--name", "N", "--tags", "a", "b", "--yes"], "cmd_create"),
    ],
)
def test_main_dispatches_subcommands(monkeypatch, argv, func):
    seen = []
    # The parser binds the function objects at call time, so patch the module attribute.
    monkeypatch.setattr(bs, func, seen.append)
    monkeypatch.setattr(sys, "argv", ["blink_sync.py", *argv])
    bs.main()
    assert len(seen) == 1


def test_main_requires_a_subcommand(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["blink_sync.py"])
    with pytest.raises(SystemExit) as e:
        bs.main()
    assert e.value.code == 2


# ------------------------------------------------------------------ regressions from code review


def test_ignorable_top_level_difference_does_not_hide_a_real_one(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        (d / "pkg").mkdir(parents=True)
        (d / "pkg" / "m.py").write_text("x = 1\n")
    (a / "pkg" / "m.py").write_text("x = 2\n")
    (a / "leftover.egg-info").mkdir()
    assert bs.packages_differ(a, b) is True


def test_lint_never_echoes_url_credentials_and_stops_ref_at_quotes(pb):
    (pb / "public" / "package").mkdir(parents=True)
    text = 'cmd: "pip install git+https://s3cr3t@github.com/jmeachum/blinkops_workspace.git@v1.0"\n'
    out = lint(pb, text, tags={"v1.0"})
    assert out == [("warning", out[0][1])] and "whole repo" in out[0][1]  # the v1.0 ref was recognised as a tag
    assert "s3cr3t" not in out[0][1]


def test_create_checks_git_state_before_publishing(repo, blink, yaml_file):
    (repo / "x.txt").write_text("x")
    subprocess.run(["git", "add", "x.txt"], cwd=repo, check=True)
    with pytest.raises(SystemExit):
        bs.cmd_create(create_args(yaml_file, yes=True))
    assert blink.posts == []


def test_mock_pull_warns_when_the_saved_file_may_be_stale(pb, blink, capsys):
    bs.write_json(pb / "draft" / "mock_outputs.json", {"S1": {"a": {"completed": 1}}})
    bs.cmd_mock(mock_args("pull", pb))
    assert "may be stale" in capsys.readouterr().err
