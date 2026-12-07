"""pull: git preconditions, one commit per Blink version, renames, removal, rollback."""

import argparse
import subprocess

import blink_sync as bs
import pytest


def pull_args(**kw):
    base = dict(
        ws=None, all_workspaces=False, playbook=None, no_prune=False, dry_run=False, no_commit=False, no_verify=False
    )
    return argparse.Namespace(**{**base, **kw})


def pull(**kw):
    bs.cmd_pull(pull_args(**kw))


def subjects(root):
    return subprocess.run(
        ["git", "log", "--format=%s"], cwd=root, check=True, capture_output=True, text=True
    ).stdout.splitlines()


def test_first_pull_makes_one_commit_per_version_oldest_first(repo, blink, capsys, git_out):
    blink.add("pb1", "draft", 1, "a: 1\n", name="Hello World", created_at=1_000_000)
    blink.add("pb1", "public", 1, "a: 1\n", created_at=2_000_000)
    blink.add("pb1", "draft", 2, "a: 2\n", created_at=3_000_000)
    pull()
    assert subjects(repo)[:4] == [
        "Hello World (ws-one): draft v2",
        "Hello World (ws-one): public v1",
        "Hello World (ws-one): draft v1",
        "Workspace WS One (ws-one): metadata",
    ]
    pb = repo / "workspaces" / "ws-one" / "playbooks" / "hello-world"
    assert (pb / "draft" / "playbook.yaml").read_text() == "a: 2\n"
    assert (pb / "public" / "playbook.yaml").read_text() == "a: 1\n"
    meta = bs.read_json(pb / "metadata.json")
    assert meta["name"] == "Hello World" and meta["has_published_version"] is True
    assert meta["draft"]["version_id"] == 2 and meta["public"]["version_id"] == 1
    body = git_out(repo, "log", "-1", "--format=%B", "--grep=draft v1")
    assert "Blink-Playbook-Id: pb1" in body and "Blink-Branch: draft" in body and "Blink-Created-By: ann" in body
    date = git_out(repo, "log", "-1", "--format=%at", "--grep=draft v1").strip()
    assert date == "1000"  # created_at is in ms
    assert "commits made:" in capsys.readouterr().out


def test_second_pull_is_up_to_date(repo, blink, capsys):
    blink.add("pb1", "draft", 1)
    pull()
    n = len(subjects(repo))
    capsys.readouterr()
    pull()
    assert len(subjects(repo)) == n
    assert "up to date" in capsys.readouterr().out


def test_new_version_is_pulled_incrementally(repo, blink):
    blink.add("pb1", "draft", 1)
    pull()
    blink.add("pb1", "draft", 2, "a: 2\n")
    pull()
    assert subjects(repo)[0].endswith("draft v2")


def test_in_place_update_is_committed_as_updated(repo, blink, git_out):
    blink.add("pb1", "draft", 1, "a: 1\n", state="active_edit")
    pull()
    blink.docs["pb1"][0].update(playbook="a: 2\n", updated_at=9_000_000, updated_by="bob@example.com")
    pull()
    assert subjects(repo)[0].endswith("draft v1 (updated)")
    assert "Blink-Updated-By: bob@example.com" in git_out(repo, "log", "-1", "--format=%B")


def test_dry_run_lists_versions_and_writes_nothing(repo, blink, capsys):
    blink.add("pb1", "draft", 1, name="Hello")
    blink.add("pb1", "public", 1)
    pull(dry_run=True)
    out = capsys.readouterr().out
    assert "[1/2] Hello: draft v1" in out and "public v1" in out
    assert subjects(repo) == ["init"]
    assert not (repo / "workspaces").exists()


def test_dry_run_reports_up_to_date_unpublish_and_remove(repo, blink, capsys):
    blink.add("pb1", "draft", 1, name="Keep")
    blink.add("pb1", "public", 1)
    blink.add("pb2", "draft", 1, name="Gone")
    pull()
    blink.drop_branch("pb1", "public")
    del blink.docs["pb2"]
    capsys.readouterr()
    pull(dry_run=True)
    out = capsys.readouterr().out
    assert "unpublish: Keep" in out and "remove: Gone" in out
    pull(dry_run=True, no_prune=True)
    assert "remove:" not in capsys.readouterr().out
    del blink.docs["pb1"]
    blink.add("pb3", "draft", 1)
    pull()  # sync everything, then nothing is pending
    capsys.readouterr()
    pull(dry_run=True)
    assert "up to date" in capsys.readouterr().out


def test_no_commit_writes_latest_files_only(repo, blink, capsys):
    blink.add("pb1", "draft", 2, "a: 9\n", name="Hello")
    pull(no_commit=True)
    pb = repo / "workspaces" / "ws-one" / "playbooks" / "hello"
    assert (pb / "draft" / "playbook.yaml").read_text() == "a: 9\n"
    assert not (pb / "public").exists()  # never published: placeholder version 0 is skipped
    assert not (pb / "metadata.json").exists()
    assert subjects(repo) == ["init"]
    assert "--no-commit" in capsys.readouterr().err


def test_unpublished_playbook_gets_an_unpublished_commit(repo, blink):
    blink.add("pb1", "draft", 1, name="Hello")
    blink.add("pb1", "public", 1)
    pull()
    blink.drop_branch("pb1", "public")
    pull()
    assert subjects(repo)[0] == "Hello (ws-one): unpublished"
    pb = repo / "workspaces" / "ws-one" / "playbooks" / "hello"
    assert not (pb / "public").exists() and (pb / "draft" / "playbook.yaml").exists()
    assert bs.read_json(pb / "metadata.json")["has_published_version"] is False


def test_deleted_playbook_is_removed_but_package_is_kept(repo, blink, capsys):
    blink.add("pb1", "draft", 1, name="Hello")
    pull()
    pkg = repo / "workspaces" / "ws-one" / "playbooks" / "hello" / "draft" / "package"
    pkg.mkdir()
    (pkg / "mod.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "package"], cwd=repo, check=True)
    del blink.docs["pb1"]
    pull()
    assert subjects(repo)[0] == "Hello (ws-one): removed"
    assert (pkg / "mod.py").exists()
    assert not (pkg.parent / "playbook.yaml").exists()
    assert "kept hand-written draft package" in capsys.readouterr().err


def test_deleted_playbook_without_package_leaves_no_folder(repo, blink):
    blink.add("pb1", "draft", 1, name="Hello")
    pull()
    del blink.docs["pb1"]
    pull()
    assert not (repo / "workspaces" / "ws-one" / "playbooks" / "hello").exists()


def test_no_prune_keeps_deleted_playbooks(repo, blink):
    blink.add("pb1", "draft", 1, name="Hello")
    pull()
    del blink.docs["pb1"]
    pull(no_prune=True)
    assert subjects(repo)[0].endswith("draft v1")


def test_playbook_filter_limits_sync_and_disables_prune(repo, blink):
    blink.add("pb1", "draft", 1, name="One")
    blink.add("pb2", "draft", 1, name="Two")
    pull(playbook=["pb2"])
    names = {p.name for p in (repo / "workspaces" / "ws-one" / "playbooks").iterdir()}
    assert names == {"two"}


def test_unknown_playbook_filter_dies(repo, blink):
    blink.add("pb1", "draft", 1)
    with pytest.raises(SystemExit):
        pull(playbook=["nope"])


def test_workspace_must_be_visible(repo, blink):
    with pytest.raises(SystemExit):
        pull(ws=["other"])


def test_all_workspaces_and_default_workspace(repo, blink):
    blink.workspaces["ws2"] = {"name": "Second", "display_name": None}
    blink.add("pb1", "draft", 1, name="Hello")
    pull(all_workspaces=True)
    assert {p.name for p in (repo / "workspaces").iterdir()} == {"ws-one", "second"}
    assert any("Workspace Second" in s for s in subjects(repo))


def test_same_name_collision_gets_id_suffix(repo, blink):
    blink.add("aaaaaaaa1", "draft", 1, name="Same")
    blink.add("bbbbbbbb2", "draft", 1, name="Same")
    pull()
    assert {p.name for p in (repo / "workspaces" / "ws-one" / "playbooks").iterdir()} == {"same", "same-bbbbbbbb"}


def test_github_token_in_yaml_is_refused(repo, blink, capsys):
    blink.add("pb1", "draft", 1, "token: ghp_" + "a" * 30 + "\n", name="Leaky")
    with pytest.raises(SystemExit) as e:
        pull()
    assert e.value.code == 1
    err = capsys.readouterr().err
    assert "GitHub token" in err and "a" * 30 not in err
    assert not (repo / "workspaces" / "ws-one" / "playbooks").exists()


def test_rename_in_blink_moves_the_folder_and_package(repo, blink):
    blink.add("pb1", "draft", 1, name="Old Name")
    pull()
    old = repo / "workspaces" / "ws-one" / "playbooks" / "old-name"
    (old / "draft" / "package").mkdir()
    (old / "draft" / "package" / "mod.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "package"], cwd=repo, check=True)
    blink.add("pb1", "draft", 2, name="New Name")
    pull()
    new = repo / "workspaces" / "ws-one" / "playbooks" / "new-name"
    assert (new / "draft" / "package" / "mod.py").exists() and not old.exists()
    assert subjects(repo)[0] == "New Name (ws-one): draft v2"


def test_rename_with_uncommitted_changes_dies(repo, blink):
    blink.add("pb1", "draft", 1, name="Old Name")
    pull()
    (repo / "workspaces" / "ws-one" / "playbooks" / "old-name" / "scratch.txt").write_text("wip")
    blink.add("pb1", "draft", 2, name="New Name")
    with pytest.raises(SystemExit):
        pull()


def test_published_version_does_not_rename_folder(repo, blink):
    blink.add("pb1", "draft", 1, name="Draft Name")
    pull()
    blink.add("pb1", "public", 1, name="Public Name")
    pull()
    assert {p.name for p in (repo / "workspaces" / "ws-one" / "playbooks").iterdir()} == {"draft-name"}


def test_failed_commit_is_rolled_back(repo, blink, monkeypatch, git_out):
    blink.add("pb1", "draft", 1, name="Hello")
    pull()  # first version committed normally
    blink.add("pb1", "draft", 2, "a: 2\n", name="Hello")

    def boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(bs, "commit", boom)
    with pytest.raises(KeyboardInterrupt):
        pull()
    pb = repo / "workspaces" / "ws-one" / "playbooks" / "hello"
    assert (pb / "draft" / "playbook.yaml").read_text() == "a: 1\n"
    assert git_out(repo, "status", "--porcelain") == ""


def test_failed_first_commit_removes_new_files(repo, blink, monkeypatch):
    blink.add("pb1", "draft", 1, name="Hello")
    real = bs.commit

    def commit_metadata_only(paths, subject, *a):
        return real(paths, subject, *a) if "metadata" in subject else 1 / 0

    monkeypatch.setattr(bs, "commit", commit_metadata_only)
    with pytest.raises(ZeroDivisionError):
        pull()
    assert not (repo / "workspaces" / "ws-one" / "playbooks" / "hello").exists()


def test_failed_rename_is_moved_back(repo, blink, monkeypatch):
    blink.add("pb1", "draft", 1, name="Old Name")
    pull()
    blink.add("pb1", "draft", 2, name="New Name")
    monkeypatch.setattr(bs, "commit", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        pull()
    assert (repo / "workspaces" / "ws-one" / "playbooks" / "old-name" / "draft" / "playbook.yaml").exists()
    assert not (repo / "workspaces" / "ws-one" / "playbooks" / "new-name").exists()


def test_local_version_newer_than_blink_warns(repo, blink, capsys):
    blink.add("pb1", "draft", 1, name="Hello")
    pull()
    meta_path = repo / "workspaces" / "ws-one" / "playbooks" / "hello" / "metadata.json"
    meta = bs.read_json(meta_path)
    meta["draft"]["version_id"] = 5
    bs.write_json(meta_path, meta)
    subprocess.run(["git", "commit", "-qam", "tamper"], cwd=repo, check=True)
    pull()
    assert "newer than anything in Blink" in capsys.readouterr().err


def test_no_verify_prints_a_note(repo, blink, capsys):
    blink.add("pb1", "draft", 1)
    pull(no_verify=True)
    assert "--no-verify" in capsys.readouterr().err


def test_commit_failure_dies(repo, blink):
    (repo / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\nexit 1\n")
    (repo / ".git" / "hooks" / "pre-commit").chmod(0o755)
    blink.add("pb1", "draft", 1)
    with pytest.raises(SystemExit) as e:
        pull()
    assert e.value.code == 1
    (repo / ".git" / "hooks" / "pre-commit").unlink()
    subprocess.run(["git", "reset", "-q"], cwd=repo, check=True)
    (repo / "workspaces" / "ws-one" / "workspace.json").unlink()
    pull()
    assert subjects(repo)[0].endswith("draft v1")


def test_paged_playbook_list(repo, blink):
    for i in range(3):
        blink.add(f"pb{i}", "draft", 1)
    assert [p["id"] for p in bs.list_remote_playbooks("ws1")] == ["pb0", "pb1", "pb2"]


def test_versions_endpoint_may_return_a_dict(monkeypatch):
    monkeypatch.setattr(bs, "api", lambda *a, **k: {"items": [{"version_id": 1}]})
    assert bs.list_versions("ws1", "pb1") == [{"version_id": 1}]
    monkeypatch.setattr(bs, "api", lambda *a, **k: None)
    assert bs.list_versions("ws1", "pb1") == []


# ------------------------------------------------------------------ preconditions


def test_preconditions_pass_on_a_clean_repo(repo):
    bs.check_preconditions()


def test_detached_head_is_refused(repo):
    subprocess.run(["git", "checkout", "-q", "--detach"], cwd=repo, check=True)
    with pytest.raises(SystemExit):
        bs.check_preconditions()


def test_staged_changes_are_refused(repo):
    (repo / "x.txt").write_text("x")
    subprocess.run(["git", "add", "x.txt"], cwd=repo, check=True)
    with pytest.raises(SystemExit):
        bs.check_preconditions()


def test_in_progress_merge_is_refused(repo):
    (repo / ".git" / "MERGE_HEAD").write_text("0" * 40 + "\n")
    with pytest.raises(SystemExit):
        bs.check_preconditions()


def test_edited_generated_files_are_refused(repo, blink):
    blink.add("pb1", "draft", 1, name="Hello")
    pull()
    (repo / "workspaces" / "ws-one" / "playbooks" / "hello" / "draft" / "playbook.yaml").write_text("edited\n")
    with pytest.raises(SystemExit):
        pull()
    pull(dry_run=True)  # read-only modes do not care


def test_in_place_update_is_committed_before_a_newer_version_with_an_earlier_clock(repo, blink):
    blink.add("pb1", "draft", 5, "a: 5\n", name="Hello", state="active_edit", created_at=1_000_000)
    pull()
    blink.docs["pb1"][0].update(playbook="a: 5b\n", updated_at=100_000_000)
    blink.add("pb1", "draft", 6, "a: 6\n", name="Hello", created_at=90_000_000)
    pull()
    assert subjects(repo)[:2] == ["Hello (ws-one): draft v6", "Hello (ws-one): draft v5 (updated)"]
    meta = bs.read_json(repo / "workspaces" / "ws-one" / "playbooks" / "hello" / "metadata.json")
    assert meta["draft"]["version_id"] == 6
