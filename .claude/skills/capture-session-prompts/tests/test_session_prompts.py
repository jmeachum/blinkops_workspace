import json

import pytest
import session_prompts as sp


def user(text, ts="2026-12-07T10:00:00Z", kind="human", **extra):
    d = {"type": "user", "timestamp": ts, "isSidechain": False, "message": {"role": "user", "content": text}}
    if kind:
        d["origin"] = {"kind": kind}
    d.update(extra)
    return d


def write(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A fake home with one repo transcript dir and an empty docs dir."""
    monkeypatch.setattr(sp, "REPO", tmp_path / "repo")
    monkeypatch.setattr(sp, "DOCS", tmp_path / "repo" / "docs" / "session-prompts")
    monkeypatch.setattr(sp.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    sp.DOCS.mkdir(parents=True)
    tdir = sp.transcript_dir()
    tdir.mkdir(parents=True)
    return tdir


# ---- clean ----

def test_clean_plain_text():
    assert sp.clean("  hello  ") == "hello"


def test_clean_strips_harness_blocks_keeps_words():
    c = [{"type": "text", "text": "<ide_opened_file>x</ide_opened_file>real prompt"},
         {"type": "text", "text": "<system-reminder>\nnoise\n</system-reminder>"}]
    assert sp.clean(c) == "real prompt"


def test_clean_slash_command_with_args():
    s = ("<command-message>m</command-message>\n<command-name>/blink-sync</command-name>\n"
         "<command-args>pull it</command-args>")
    assert sp.clean(s) == "/blink-sync pull it"


def test_clean_slash_command_without_args():
    s = "<command-message>m</command-message>\n<command-name>/capture-session-prompts</command-name>"
    assert sp.clean(s) == "/capture-session-prompts"


def test_clean_only_noise_is_empty():
    assert sp.clean("<ide_selection>a</ide_selection>") == ""


# ---- answers ----

def test_answers_picks_ask_user_question_results():
    block = [{"type": "tool_result", "content": "User has answered your questions: \"A\"=\"B\"."},
             {"type": "tool_result", "content": "ls output"}]
    assert sp.answers(block) == ['User has answered your questions: "A"="B".']


def test_answers_handles_text_block_content_and_str():
    block = [{"type": "tool_result", "content": [{"type": "text", "text": "User has answered your questions: x"}]}]
    assert len(sp.answers(block)) == 1
    assert sp.answers("plain string") == []


# ---- extract ----

def test_extract_keeps_only_human_prompts(tmp_path):
    p = write(tmp_path / "s.jsonl", [
        user("first", ts="2026-12-07T10:00:00Z"),
        user([{"type": "tool_result", "content": "out"}], kind=None),
        user("meta", isMeta=True),
        user("side", isSidechain=True),
        {"type": "assistant", "message": {"content": "hi"}},
        user("second", ts="2026-12-07T11:00:00Z", gitBranch="feat"),
    ])
    r = sp.extract(p)
    assert [x["text"] for x in r["prompts"]] == ["first", "second"]
    assert r["first"] == "2026-12-07T10:00:00Z"
    assert r["last"] == "2026-12-07T11:00:00Z"
    assert r["branch"] == "feat"
    assert r["session"] == "s"


def test_extract_since_drops_earlier_prompts(tmp_path):
    p = write(tmp_path / "s.jsonl", [user("old", ts="2026-12-06T10:00:00Z"), user("new", ts="2026-12-07T10:00:00Z")])
    r = sp.extract(p, since="2026-12-07T00:00:00Z")
    assert [x["text"] for x in r["prompts"]] == ["new"]
    assert r["first"] == "2026-12-07T10:00:00Z"


def test_extract_flags_images(tmp_path):
    content = [{"type": "text", "text": "look"}, {"type": "image", "source": {}}]
    p = write(tmp_path / "s.jsonl", [user(content)])
    assert sp.extract(p)["prompts"][0]["has_image"] is True


def test_extract_reports_answers_separately(tmp_path):
    ans = [{"type": "tool_result", "content": "User has answered your questions: q"}]
    p = write(tmp_path / "s.jsonl", [user("go"), user(ans, kind=None)])
    kinds = [x["kind"] for x in sp.extract(p)["prompts"]]
    assert kinds == ["prompt", "answer"]


def test_extract_skips_prompts_that_are_only_noise(tmp_path):
    p = write(tmp_path / "s.jsonl", [user("<system-reminder>x</system-reminder>")])
    assert sp.extract(p)["prompts"] == []


def test_extract_preserves_multiline_and_typos(tmp_path):
    text = "line one  teh\n\nline three"
    p = write(tmp_path / "s.jsonl", [user(text)])
    assert sp.extract(p)["prompts"][0]["text"] == text


# ---- find_transcript ----

def test_find_transcript_defaults_to_newest(env):
    import os
    old = write(env / "old.jsonl", [user("a")])
    new = write(env / "new.jsonl", [user("b")])
    os.utime(old, (1, 1))
    assert sp.find_transcript(None) == new


def test_find_transcript_by_session(env):
    write(env / "abc.jsonl", [user("a")])
    assert sp.find_transcript("abc").name == "abc.jsonl"


def test_find_transcript_unknown_session_exits(env):
    with pytest.raises(SystemExit):
        sp.find_transcript("nope")


def test_find_transcript_empty_dir_exits(env):
    with pytest.raises(SystemExit):
        sp.find_transcript(None)


# ---- CLI ----

def test_cli_extract_prints_prompts_and_docs(env, capsys):
    write(env / "s.jsonl", [user("hello world"), user("/x", kind="human")])
    (sp.DOCS / "prompts-a-b.md").write_text("# Session prompts: a\n")
    sp.main(["extract", "--session", "s"])
    out = capsys.readouterr().out
    assert "--- 1." in out and "hello world" in out
    assert "prompts-a-b.md" in out


def test_cli_extract_json(env, capsys):
    write(env / "s.jsonl", [user("hi")])
    sp.main(["extract", "--session", "s", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["prompts"][0]["text"] == "hi"
    assert data["existing_docs"] == []


def test_cli_list(env, capsys):
    (sp.DOCS / "prompts-a-b.md").write_text("# Session prompts: a b\n\nx\n")
    sp.main(["list"])
    assert "prompts-a-b.md\t# Session prompts: a b" in capsys.readouterr().out


# ---- check ----

GOOD = "# Session prompts: a thing\n\nOverview text.\n\nKeywords: a, b\n\n## 1. Title\n\n> prompt\n"


def run_check(path):
    with pytest.raises(SystemExit) as e:
        sp.main(["check", str(path)])
    return e.value.code


def test_check_accepts_good_file(tmp_path, capsys):
    f = tmp_path / "prompts-good-thing.md"
    f.write_text(GOOD)
    assert not run_check(f)
    assert "ok" in capsys.readouterr().out


BAD_NAMES = ["notes.md", "prompts-Bad.md", "prompts-.md", "prompts-a-b-c-d-e-f-g.md", "prompts-a_b.md"]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_check_rejects_bad_names(tmp_path, name, capsys):
    f = tmp_path / name
    f.write_text(GOOD)
    assert run_check(f)
    assert "name must match" in capsys.readouterr().out


@pytest.mark.parametrize("text,msg", [
    ("# Session prompts\n\nO\n\nKeywords: a\n\n## 1. T\n\n> p\n", "first line"),
    ("# Session prompts: a\n\n## 1. T\n\n> p\n", "overview"),
    ("# Session prompts: a\n\nO\n\n## 1. T\n\n> p\n", "Keywords"),
    ("# Session prompts: a\n\nO\n\nKeywords: a\n\n> p\n", "numbered"),
    ("# Session prompts: a\n\nO\n\nKeywords: a\n\n## 1. T\n\nno quote\n", "quoted"),
])
def test_check_rejects_bad_structure(tmp_path, text, msg, capsys):
    f = tmp_path / "prompts-good-thing.md"
    f.write_text(text)
    assert run_check(f)
    assert msg in capsys.readouterr().out


def test_check_missing_file_fails(tmp_path):
    assert run_check(tmp_path / "prompts-no-file.md")


def test_check_existing_docs_follow_rules_except_keywords():
    """The repo's own newest doc (written by this skill) must pass."""
    f = sp.DOCS / "prompts-session-prompts-capture-skill.md"
    if f.exists():
        assert not run_check(f)


def test_missing_origin_counts_as_human_and_bad_rows_are_skipped(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text(
        json.dumps(user("old transcript prompt", kind=None)) + "\n\n"
        + json.dumps({"type": "user", "timestamp": "2026-12-07T10:00:00Z"}) + "\n"
        + '{"type": "user", "trunc'
    )
    assert [x["text"] for x in sp.extract(p)["prompts"]] == ["old transcript prompt"]


def test_secrets_are_redacted_everywhere():
    tok = "ghp_" + "A" * 22
    assert tok not in sp.clean(f"use {tok}")
    assert tok not in sp.clean(f"<command-name>/x</command-name><command-args>{tok}</command-args>")
    assert "abc123" not in sp.clean("BLINK_API_KEY=abc123")


def test_pasted_command_tag_does_not_replace_prompt():
    assert sp.clean("see <command-name>/foo</command-name> here") == "see <command-name>/foo</command-name> here"


def test_session_id_rejects_path_traversal():
    with pytest.raises(SystemExit):
        sp.find_transcript("../../x")


# ---- edge cases ----

def test_answers_ignores_blocks_that_are_not_tool_results():
    assert sp.answers([{"type": "text", "text": "User has answered x"}]) == []


def test_utc_normalises_and_rejects_bad_timestamps():
    assert sp._utc("2026-12-07T10:00:00Z") == sp._utc("2026-12-07T10:00:00+00:00")
    assert sp._utc("2026-12-07T10:00:00").tzinfo is not None
    with pytest.raises(SystemExit):
        sp._utc("not a time")


def test_pad_adds_an_hour_and_tolerates_bad_input():
    assert sp._pad("2026-12-07T10:00:00Z").startswith("2026-12-07T11:00:00")
    assert sp._pad("junk") == "junk"
    assert sp._pad(None) is None


def test_git_log_without_a_first_timestamp_is_empty():
    assert sp.git_log(None, None) == []


def test_git_log_runs_git_in_the_repo(monkeypatch, tmp_path):
    seen = {}

    class R:
        stdout = "abc1234 one\ndef5678 two\n"

    def fake_run(cmd, **kw):
        seen["cmd"], seen["cwd"] = cmd, kw["cwd"]
        return R()

    monkeypatch.setattr(sp.subprocess, "run", fake_run)
    monkeypatch.setattr(sp, "REPO", tmp_path)
    assert sp.git_log("2026-12-07T10:00:00Z", "2026-12-07T11:00:00Z") == ["abc1234 one", "def5678 two"]
    assert seen["cwd"] == tmp_path and "--since=2026-12-07T10:00:00Z" in seen["cmd"]


def test_cli_extract_labels_answers_and_images(env, capsys):
    ask = {
        "type": "user", "timestamp": "2026-12-07T10:05:00Z", "isSidechain": False,
        "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "User has answered your questions: pick A"}]},
    }
    write(env / "s.jsonl", [user("first"), ask])
    sp.main(["extract", "--session", "s"])
    out = capsys.readouterr().out
    assert "answer to a Claude question" in out and "pick A" in out
