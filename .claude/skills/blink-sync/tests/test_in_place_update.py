"""In-place updates: Blink can rewrite a draft version (state "active_edit") without a new version_id."""

import json

import blink_sync as bs
import pytest

YAML_V2 = 'workflow:\n  code: print("hello")\n'
YAML_V3 = 'workflow:\n  code: print("hello")\n  extra: print("Unpublished change")\n'


def version(yaml=YAML_V3, state="active_edit", updated_at=2000, **extra):
    return {
        "version_id": 3,
        "branch": "draft",
        "name": "Hello World",
        "playbook": yaml,
        "state": state,
        "created_at": 1000,
        "created_by": "creator@example.com",
        "updated_at": updated_at,
        "updated_by": "editor@example.com",
        "source": "autosave",
        **extra,
    }


def write_local(pb_dir, v, meta_state="active_edit"):
    (pb_dir / "draft").mkdir(parents=True)
    (pb_dir / "draft" / "playbook.yaml").write_text(bs.normalize_yaml(v["playbook"]))
    bs.write_json(pb_dir / "draft" / "full_playbook.json", bs.version_doc(v))
    meta = {"id": "pb1", "draft": {"version_id": 3}}
    if meta_state is not None:
        meta["draft"]["state"] = meta_state
    bs.write_json(pb_dir / "metadata.json", meta)
    return bs.LocalPlaybook(pb_dir, meta)


def test_unchanged_version_is_not_an_update(tmp_path):
    write_local(tmp_path, version())
    assert not bs.changed_in_place(tmp_path, "draft", version())


def test_autosave_timestamp_alone_is_not_an_update(tmp_path):
    write_local(tmp_path, version())
    assert not bs.changed_in_place(tmp_path, "draft", version(updated_at=9999, state="signed"))


def test_yaml_rewritten_in_place_is_an_update(tmp_path):
    write_local(tmp_path, version())
    assert bs.changed_in_place(tmp_path, "draft", version(yaml=YAML_V2, updated_at=3000))


def test_metadata_change_is_an_update(tmp_path):
    write_local(tmp_path, version())
    assert bs.changed_in_place(tmp_path, "draft", version(tags=["new"]))


def test_local_state_falls_back_to_full_playbook_json(tmp_path):
    lp = write_local(tmp_path, version(state="active_edit"), meta_state=None)
    assert bs.local_version_state(tmp_path, lp.meta, "draft") == "active_edit"
    lp.meta["draft"]["state"] = "signed"
    assert bs.local_version_state(tmp_path, lp.meta, "draft") == "signed"


@pytest.fixture
def fetches(monkeypatch):
    calls = []

    def install(v):
        def fake(ws_id, pid, branch, version_id):
            calls.append((pid, branch, version_id))
            return v

        monkeypatch.setattr(bs, "fetch_version", fake)
        return calls

    return install


def test_signed_everywhere_is_not_fetched(tmp_path, fetches):
    lp = write_local(tmp_path, version(state="signed"), meta_state="signed")
    calls = fetches(version(yaml=YAML_V2))
    listed = {"version_id": 3, "state": "signed", "created_at": 1000}
    assert bs.check_in_place_update("ws", "pb1", "draft", listed, lp) is None
    assert calls == []


def test_restore_in_ui_becomes_an_update(tmp_path, fetches):
    lp = write_local(tmp_path, version())
    calls = fetches(version(yaml=YAML_V2, updated_at=3000))
    listed = {"version_id": 3, "state": "active_edit", "created_at": 1000, "created_by": "creator@example.com"}
    pv = bs.check_in_place_update("ws", "pb1", "draft", listed, lp)
    assert calls == [("pb1", "draft", 3)]
    assert pv.update and pv.version_id == 3 and pv.created_at == 3000
    assert pv.created_by == "editor@example.com"
    assert json.loads(json.dumps(pv.doc))["playbook"] == YAML_V2
    assert bs.label(pv) == "draft v3 (updated in place)"


def test_locally_active_edit_is_rechecked_after_blink_signs_it(tmp_path, fetches):
    lp = write_local(tmp_path, version())  # git has a mid-edit snapshot
    fetches(version(yaml=YAML_V2, state="signed", updated_at=3000))
    listed = {"version_id": 3, "state": "signed", "created_at": 1000}
    assert bs.check_in_place_update("ws", "pb1", "draft", listed, lp) is not None
