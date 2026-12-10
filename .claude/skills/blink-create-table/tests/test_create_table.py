"""Tests for create_table.py: request bodies match the UI recording, writes are gated, errors surface."""

import json

import create_table as ct
import pytest
from blink import BlinkError


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no stray .env
    monkeypatch.setenv("BLINK_TENANT", "m1234")
    monkeypatch.setenv("BLINK_API_KEY", "secret-key")
    monkeypatch.setenv("BLINK_WS_ID", "ws1")


@pytest.fixture
def api(monkeypatch):
    """Replace api_call; records (method, path, kwargs). The create response carries the derived slug."""
    calls = []

    def fake(method, path, **kw):
        calls.append((method, path, kw))
        if method == "POST" and path.endswith("/table"):
            return {"table": {"name": "test_table"}}
        if path.endswith("/fields") and method == "POST":
            return {"name": kw["body"]["display_name"].lower().replace(" ", "_")}
        if path.endswith("/post_query"):
            return {"total": 2, "results": [{"id": "1", "name": None, "number": None}]}
        return {}

    monkeypatch.setattr(ct, "api_call", fake)
    return calls


def run(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["create_table.py", *argv])
    ct.main()


# ------------------------------------------------------------------ field bodies


def test_field_body_defaults_match_ui():
    assert ct.field_body("Text", "text") == {
        "type": "text",
        "display_name": "Text",
        "attributes": {"options": [], "is_unique": False},
    }


def test_rich_text_is_long_text_with_flag():
    b = ct.field_body("Notes", "rich-text")
    assert b["type"] == "long-text"
    assert b["attributes"]["is_rich_text"] is True


def test_attributes_are_merged():
    b = ct.field_body("Risk", "risk-level", {"default_value": 1})
    assert b["attributes"] == {"options": [], "is_unique": False, "default_value": 1}


def test_unknown_type_exits():
    with pytest.raises(SystemExit, match="unknown field type"):
        ct.field_body("A", "bogus")


# The 15 types the Tables UI offers, as (UI type we accept, API `type` it must send).
UI_TYPES = [
    ("text", "text"), ("long-text", "long-text"), ("number", "number"), ("list", "list"),
    ("single-select", "single-select"), ("multi-select", "multi-select"), ("checkbox", "checkbox"),
    ("toggle", "checkbox"), ("date", "date"), ("user", "user"), ("vendor", "vendor"),
    ("risk-level", "risk-level"), ("attachment", "attachment"),
]


@pytest.mark.parametrize(("ui", "api_type"), UI_TYPES)
def test_every_simple_ui_type_maps_to_its_api_type(ui, api_type):
    assert ct.field_body("F", ui)["type"] == api_type


def test_toggle_is_a_checkbox_with_istoggle():
    b = ct.field_body("On", "toggle")
    assert b["type"] == "checkbox" and b["attributes"]["isToggle"] is True
    assert "isToggle" not in ct.field_body("On", "checkbox")["attributes"]


def test_file_and_date_time_aliases():
    assert ct.field_body("F", "file")["type"] == "attachment"
    assert ct.field_body("D", "date-time")["type"] == "date"


def test_multi_vendor_uses_vendors_type():
    assert ct.field_body("V", "vendors")["type"] == "vendors"


def test_select_options_and_date_time_pass_through():
    b = ct.field_body("S", "single-select", {"options": ["a", "b"], "options_order": "manual"})
    assert b["attributes"]["options"] == ["a", "b"] and b["attributes"]["options_order"] == "manual"
    assert ct.field_body("When", "date", {"include_time": True})["attributes"]["include_time"] is True


def test_reference_requires_table_and_display_column():
    with pytest.raises(SystemExit, match="table_reference"):
        ct.field_body("Owner", "reference")
    with pytest.raises(SystemExit, match="table_reference"):
        ct.field_body("Owner", "reference", {"table_reference": {"table_name": "users"}})
    ref = {"table_reference": {"table_name": "users", "display_name_field": "name"}}
    assert ct.field_body("Owner", "reference", ref)["attributes"]["table_reference"]["table_name"] == "users"


def test_button_requires_actions():
    with pytest.raises(SystemExit, match="actions"):
        ct.field_body("Go", "button")
    action = {"name": "run", "type": "custom", "display_name": "Run"}
    assert ct.field_body("Go", "button", {"actions": [action]})["attributes"]["actions"] == [action]


def test_types_command_lists_every_type_offline(monkeypatch, capsys):
    for var in ("BLINK_TENANT", "BLINK_API_KEY", "BLINK_WS_ID"):
        monkeypatch.delenv(var)
    run(monkeypatch, "types")
    out = capsys.readouterr().out
    assert all(t in out for t in ct.TYPES) and "toggle" in out


# ------------------------------------------------------------------ create


def test_create_posts_table_then_fields_in_order(api, monkeypatch, capsys):
    run(monkeypatch, "--yes", "create", "Test Table", "--description", "A test table",
        "--field", "Text:text", "--field", "Second Number:number")
    assert [(m, p) for m, p, _ in api] == [
        ("POST", "/workspace/{ws_id}/table"),
        ("POST", "/workspace/{ws_id}/table/test_table/fields"),
        ("POST", "/workspace/{ws_id}/table/test_table/fields"),
    ]
    assert api[0][2]["body"] == {
        "display_name": "Test Table",
        "description": "A test table",
        "options": ["with_default_fields", "with_default_records"],
    }
    assert [c[2]["body"]["type"] for c in api[1:]] == ["text", "number"]
    assert json.loads(capsys.readouterr().out) == {"table": "test_table", "fields": ["Text", "Second Number"]}


@pytest.mark.parametrize(
    ("flags", "options"),
    [
        ([], ["with_default_fields", "with_default_records"]),
        (["--no-defaults"], []),
        (["--no-default-fields"], ["with_default_records"]),
        (["--no-default-records"], ["with_default_fields"]),
        (["--no-default-fields", "--no-default-records"], []),
    ],
)
def test_default_options(api, monkeypatch, flags, options):
    run(monkeypatch, "--yes", "create", "T", *flags)
    assert api[0][2]["body"]["options"] == options


def test_no_defaults_with_fields_creates_them_in_order(api, monkeypatch):
    run(monkeypatch, "--yes", "create", "T", "--no-defaults", "--field", "Name:text", "--field", "Number:number")
    assert api[0][2]["body"]["options"] == []
    assert [c[2]["body"]["display_name"] for c in api[1:]] == ["Name", "Number"]


def test_field_name_may_contain_colons(api, monkeypatch):
    run(monkeypatch, "--yes", "create", "T", "--field", "Ratio: a:b:number")
    assert api[1][2]["body"]["display_name"] == "Ratio: a:b"


def test_create_uses_fields_file(api, monkeypatch, tmp_path):
    spec = [{"name": "Tags", "type": "list", "attributes": {"default_value": ["a", "b"]}}]
    (tmp_path / "f.json").write_text(json.dumps(spec))
    run(monkeypatch, "--yes", "create", "T", "--fields", "f.json")
    body = api[1][2]["body"]
    assert body["type"] == "list" and body["attributes"]["default_value"] == ["a", "b"]


def test_slug_is_percent_encoded(api, monkeypatch):
    def fake(method, path, **kw):
        api.append((method, path, kw))
        return {"table": {"name": "a/../b"}} if path.endswith("/table") else {}

    monkeypatch.setattr(ct, "api_call", fake)
    run(monkeypatch, "--yes", "create", "T", "--field", "X:text")
    assert "a/../b" not in api[-1][1]
    assert "a%2F..%2Fb" in api[-1][1]


@pytest.mark.parametrize("bad", ["NoType", ":text"])
def test_bad_field_shorthand_exits(api, monkeypatch, bad):
    with pytest.raises(SystemExit, match="NAME:TYPE"):
        run(monkeypatch, "--yes", "create", "T", "--field", bad)
    assert api == []  # nothing was sent before the input was validated


# ------------------------------------------------------------------ write gating


def test_write_without_yes_refuses_and_sends_nothing(api, monkeypatch):
    with pytest.raises(SystemExit, match="--yes"):
        run(monkeypatch, "create", "T")
    assert api == []


def test_dry_run_sends_nothing_and_prints_requests(api, monkeypatch, capsys):
    run(monkeypatch, "--dry-run", "create", "T", "--field", "A:text")
    assert api == []
    err = capsys.readouterr().err
    assert "POST /workspace/{ws_id}/table" in err and "/fields" in err


def test_dry_run_needs_no_yes_for_delete(api, monkeypatch):
    run(monkeypatch, "--dry-run", "delete-field", "t", "f")
    assert api == []


# ------------------------------------------------------------------ other commands


def test_add_field(api, monkeypatch):
    run(monkeypatch, "--yes", "add-field", "test_table", "--field", "Notes:rich-text")
    method, path, kw = api[0]
    assert (method, path) == ("POST", "/workspace/{ws_id}/table/test_table/fields")
    assert kw["body"]["attributes"]["is_rich_text"] is True


def test_delete_field(api, monkeypatch):
    run(monkeypatch, "--yes", "delete-field", "test_table", "risk_measurement")
    assert api[0][:2] == ("DELETE", "/workspace/{ws_id}/table/test_table/fields/risk_measurement")
    assert api[0][2].get("body") is None


def test_show_is_read_only_and_needs_no_yes(api, monkeypatch, capsys):
    run(monkeypatch, "show", "test_table")
    method, path, kw = api[0]
    assert path == "/workspace/{ws_id}/table/test_table/post_query"
    assert kw["params"] == {"user_table": "true"}
    out = json.loads(capsys.readouterr().out)
    assert out == {"total": 2, "columns": ["id", "name", "number"]}


def test_ws_flag_is_passed_through(api, monkeypatch):
    run(monkeypatch, "--ws", "other", "--yes", "delete-field", "t", "f")
    assert api[0][2]["ws"] == "other"


# ------------------------------------------------------------------ errors


def test_api_error_becomes_clean_exit(monkeypatch):
    def boom(*a, **kw):
        raise BlinkError("HTTP 400 Bad Request\nfield 'number' already exists in table 'test_table'", 400, "")

    monkeypatch.setattr(ct, "api_call", boom)
    with pytest.raises(SystemExit, match="already exists"):
        run(monkeypatch, "--yes", "add-field", "test_table", "--field", "Number:number")


def test_missing_settings_fail_before_any_request(api, monkeypatch):
    monkeypatch.delenv("BLINK_API_KEY")
    with pytest.raises(SystemExit):
        run(monkeypatch, "--dry-run", "create", "T")
    assert api == []
