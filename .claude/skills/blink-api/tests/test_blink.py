"""Tests for the Blink API client: URL building, path safety, retries, and the CLI."""

import json
import sys

import blink
import pytest
import requests
from config import Settings, get_settings


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no stray .env
    monkeypatch.setenv("BLINK_TENANT", "m1234")
    monkeypatch.setenv("BLINK_API_KEY", "secret-key")
    monkeypatch.setenv("BLINK_WS_ID", "ws1")
    monkeypatch.setattr(blink.time, "sleep", lambda s: None)


class FakeResp:
    def __init__(self, status=200, payload=None, text="", reason="OK"):
        self.status_code, self._payload, self.text, self.reason = status, payload, text, reason
        self.ok = status < 400
        self.url = "https://x"

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def fake_requests(monkeypatch, *responses):
    calls = []
    queue = list(responses)

    def fake(method, url, **kw):
        calls.append((method, url, kw))
        r = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(blink.requests, "request", fake)
    return calls


# ------------------------------------------------------------------ config


def test_settings_load_and_hide_the_key():
    cfg = get_settings()
    assert isinstance(cfg, Settings)
    assert cfg.BLINK_TENANT == "m1234" and cfg.api_timeout == 30
    assert "secret-key" not in repr(cfg)
    assert cfg.BLINK_API_KEY.get_secret_value() == "secret-key"


def test_load_settings_dies_on_missing_config(monkeypatch, capsys):
    monkeypatch.delenv("BLINK_API_KEY")
    with pytest.raises(SystemExit) as e:
        blink.load_settings()
    assert e.value.code == 2
    assert "BLINK_API_KEY" in capsys.readouterr().err


# ------------------------------------------------------------------ url / path safety


def test_base_url_normalises_tenant():
    assert blink.base_url(get_settings()) == "https://m1234.app.blinkops.com/api/v1"


@pytest.mark.parametrize("tenant", ["evil.com/x", "a@b", "m1234.example.com", "-bad", "", "a b", "x:8080"])
def test_base_url_rejects_non_label_tenants(monkeypatch, tenant):
    monkeypatch.setenv("BLINK_TENANT", tenant)
    with pytest.raises(SystemExit):
        blink.base_url(get_settings())


def test_seg_encodes_and_rejects_dot_segments():
    assert blink.seg("a/b?c#d") == "a%2Fb%3Fc%23d"
    assert blink.seg(7) == "7"
    for bad in ("", ".", ".."):
        with pytest.raises(SystemExit):
            blink.seg(bad)


def test_fill_path():
    assert blink.fill_path("/w/{ws_id}/p", "ws1") == "/w/ws1/p"
    assert blink.fill_path("no/slash", None) == "/no/slash"


@pytest.mark.parametrize(
    "path,ws",
    [
        ("/w/{ws_id}/p", None),  # needs a workspace
        ("/w/{other}/p", "ws1"),  # unfilled placeholder
        ("/a?b=1", None),
        ("/a#frag", None),
        ("/a\\b", None),
        ("/a/../b", None),
        ("/a/./b", None),
    ],
)
def test_fill_path_rejects_unsafe_paths(path, ws):
    with pytest.raises(SystemExit):
        blink.fill_path(path, ws)


def test_build_url_adds_q_and_params():
    url, qp = blink.build_url(get_settings(), "/workspace/{ws_id}/playbooks", q={"limit": 1}, params={"a": "b"})
    assert url == "https://m1234.app.blinkops.com/api/v1/workspace/ws1/playbooks"
    assert qp == {"a": "b", "q": '{"limit":1}'}
    _, qp = blink.build_url(get_settings(), "/tenant/roles")
    assert qp == {}


# ------------------------------------------------------------------ json / @file arguments


def test_load_json_inline_none_and_invalid():
    assert blink.load_json(None, "--q") is None
    assert blink.load_json('{"a": 1}', "--q") == {"a": 1}
    with pytest.raises(SystemExit):
        blink.load_json("{nope", "--q")


def test_load_json_reads_files_inside_cwd_only(tmp_path):
    (tmp_path / "q.json").write_text('{"x": 2}')
    assert blink.load_json("@q.json", "--q") == {"x": 2}
    with pytest.raises(SystemExit):
        blink.load_json("@../outside.json", "--q")
    with pytest.raises(SystemExit):
        blink.load_json("@/etc/passwd", "--q")
    with pytest.raises(SystemExit):
        blink.load_json("@missing.json", "--q")


def test_read_local_file_blocks_symlink_escape(tmp_path):
    outside = tmp_path.parent / "outside-secret.json"
    outside.write_text("{}")
    (tmp_path / "link.json").symlink_to(outside)
    with pytest.raises(SystemExit):
        blink.read_local_file("link.json", "--data")


def test_parse_kv_types_values():
    assert blink.parse_kv(["a=1", "b=true", "c=hi", "d={\"k\": 1}", "e=x=y"]) == {
        "a": 1,
        "b": True,
        "c": "hi",
        "d": {"k": 1},
        "e": "x=y",
    }
    assert blink.parse_kv(None) == {}
    with pytest.raises(SystemExit):
        blink.parse_kv(["novalue"])


# ------------------------------------------------------------------ api_call


def test_api_call_sends_key_header_and_returns_json(monkeypatch):
    calls = fake_requests(monkeypatch, FakeResp(payload={"ok": True}))
    assert blink.api_call("GET", "/tenant/roles") == {"ok": True}
    method, url, kw = calls[0]
    assert method == "GET" and url.endswith("/api/v1/tenant/roles")
    assert kw["headers"]["BLINK-API-KEY"] == "secret-key"
    assert kw["timeout"] == 30


def test_api_call_returns_text_when_not_json(monkeypatch):
    fake_requests(monkeypatch, FakeResp(text="plain"))
    assert blink.api_call("GET", "/tenant/roles") == "plain"


def test_api_call_raises_with_status_and_401_hint(monkeypatch):
    fake_requests(monkeypatch, FakeResp(401, text="nope", reason="Unauthorized"))
    with pytest.raises(blink.BlinkError) as e:
        blink.api_call("GET", "/tenant/roles")
    assert e.value.status == 401 and e.value.body == "nope"
    assert "BLINK_API_KEY" in str(e.value)


def test_get_retries_on_5xx_then_succeeds(monkeypatch):
    calls = fake_requests(monkeypatch, FakeResp(503, reason="x"), FakeResp(payload={"ok": 1}))
    assert blink.api_call("GET", "/tenant/roles", retries=2) == {"ok": 1}
    assert len(calls) == 2


def test_get_gives_up_after_retries(monkeypatch):
    calls = fake_requests(monkeypatch, FakeResp(500, reason="boom"))
    with pytest.raises(blink.BlinkError) as e:
        blink.api_call("GET", "/tenant/roles", retries=2)
    assert e.value.status == 500 and len(calls) == 3


def test_post_is_never_retried(monkeypatch):
    calls = fake_requests(monkeypatch, FakeResp(503, reason="x"))
    with pytest.raises(blink.BlinkError):
        blink.api_call("POST", "/tenant/roles", retries=3)
    assert len(calls) == 1


def test_network_error_retried_for_get_then_raised(monkeypatch):
    calls = fake_requests(monkeypatch, requests.exceptions.ConnectionError("down"))
    with pytest.raises(blink.BlinkError) as e:
        blink.api_call("GET", "/tenant/roles", retries=1)
    assert e.value.status is None and "network error" in str(e.value) and len(calls) == 2


def test_proxy_403_gets_allowlist_hint(monkeypatch):
    fake_requests(monkeypatch, requests.exceptions.ProxyError("Tunnel connection failed: 403 Forbidden"))
    with pytest.raises(blink.BlinkError) as e:
        blink.api_call("GET", "/tenant/roles")
    assert "allowed-domains.txt" in str(e.value) and "m1234.app.blinkops.com" in str(e.value)


def test_proxy_error_without_403_has_no_hint(monkeypatch):
    fake_requests(monkeypatch, requests.exceptions.ProxyError("other"))
    with pytest.raises(blink.BlinkError) as e:
        blink.api_call("GET", "/tenant/roles")
    assert "allowed-domains" not in str(e.value)


# ------------------------------------------------------------------ CLI


def run_cli(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["blink.py", *argv])
    blink.main()


def test_cli_endpoints_works_offline_and_filters(monkeypatch, capsys):
    for k in ("BLINK_TENANT", "BLINK_API_KEY", "BLINK_WS_ID"):
        monkeypatch.delenv(k)
    run_cli(monkeypatch, "endpoints", "ROLES")
    out = capsys.readouterr().out
    assert "/tenant/roles" in out and "/user-workspaces" not in out
    run_cli(monkeypatch, "endpoints")
    assert len(capsys.readouterr().out.splitlines()) == len(blink.ENDPOINTS)


def test_cli_dry_run_prints_curl_without_sending(monkeypatch, capsys):
    calls = fake_requests(monkeypatch, FakeResp(payload={}))
    run_cli(monkeypatch, "--dry-run", "run", "pb1", "--input", "a=1", "--sync", "--timeout", "5")
    out = capsys.readouterr().out
    assert calls == []
    assert "curl" in out and "$BLINK_API_KEY" in out and "secret-key" not in out
    assert "run_sync=true" in out and "timeout=5" in out and '"input_values"' in out


def test_cli_dry_run_get_has_no_body(monkeypatch, capsys):
    run_cli(monkeypatch, "--dry-run", "workspaces")
    out = capsys.readouterr().out
    assert "--data" not in out and "/user-workspaces" in out


@pytest.mark.parametrize(
    "argv,method,suffix",
    [
        (["workspaces"], "GET", "/user-workspaces"),
        (["roles"], "GET", "/tenant/roles"),
        (["playbooks"], "GET", "/workspace/ws1/playbooks"),
        (["connection-types"], "GET", "/connection_types"),
        (["playbook", "pb1"], "GET", "/workspace/ws1/playbooks/pb1"),
        (["execution", "e1"], "GET", "/workspace/ws1/executions/e1"),
        (["execution", "e1", "--outputs"], "GET", "/executions/e1/outputs"),
        (["execution", "e1", "--steps"], "GET", "/executions/e1/steps"),
        (["execution", "e1", "--inputs"], "GET", "/executions/e1/context/inputs"),
        (["records", "cases"], "GET", "/case_management/table/cases"),
        (["records", "cases", "--fields"], "GET", "/case_management/table/cases/fields"),
        (["table", "t1"], "GET", "/workspace/ws1/table/t1"),
        (["call", "get", "/tenant/roles"], "GET", "/tenant/roles"),
        (["--ws", "other", "playbooks"], "GET", "/workspace/other/playbooks"),
    ],
)
def test_cli_routes_commands(monkeypatch, capsys, argv, method, suffix):
    calls = fake_requests(monkeypatch, FakeResp(payload={"ok": True}))
    run_cli(monkeypatch, *argv)
    assert calls[0][0] == method and calls[0][1].endswith(suffix)
    assert json.loads(capsys.readouterr().out) == {"ok": True}


def test_cli_records_defaults_to_a_limit(monkeypatch):
    calls = fake_requests(monkeypatch, FakeResp(payload={}))
    run_cli(monkeypatch, "records", "alerts")
    assert json.loads(calls[0][2]["params"]["q"]) == {"limit": 25, "offset": 0}


def test_cli_run_merges_inputs_and_extends_timeout(monkeypatch):
    calls = fake_requests(monkeypatch, FakeResp(payload={}))
    run_cli(
        monkeypatch,
        "run", "pb1",
        "--inputs", '{"a": 1}', "--input", "b=2", "--body", '{"runner": "r"}',
        "--sync", "--timeout", "120",
    )  # fmt: skip
    kw = calls[0][2]
    assert kw["json"] == {"runner": "r", "input_values": {"a": 1, "b": 2}}
    assert kw["params"] == {"run_sync": "true", "timeout": "120"}
    assert kw["timeout"] == 130


def test_cli_call_passes_params_and_body(monkeypatch):
    calls = fake_requests(monkeypatch, FakeResp(payload={}))
    run_cli(monkeypatch, "call", "post", "/workspace/{ws_id}/x", "--param", "k=v", "--data", '{"d": 1}')
    kw = calls[0][2]
    assert calls[0][0] == "POST" and kw["params"] == {"k": "v"} and kw["json"] == {"d": 1}


def test_cli_call_rejects_bad_param(monkeypatch):
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, "call", "get", "/tenant/roles", "--param", "nokv")
    assert e.value.code == 2


def test_cli_prints_text_results_raw(monkeypatch, capsys):
    fake_requests(monkeypatch, FakeResp(text="hello"))
    run_cli(monkeypatch, "roles")
    assert capsys.readouterr().out.strip() == "hello"


def test_cli_http_error_exits_1_with_body(monkeypatch, capsys):
    fake_requests(monkeypatch, FakeResp(404, text="missing", reason="Not Found"))
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, "roles")
    assert e.value.code == 1 and "404" in capsys.readouterr().err


def test_cli_network_error_exits_1(monkeypatch, capsys):
    fake_requests(monkeypatch, requests.exceptions.ConnectionError("down"))
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, "roles")
    assert e.value.code == 1 and "network error" in capsys.readouterr().err


def test_cli_verbose_sets_debug_logging(monkeypatch):
    fake_requests(monkeypatch, FakeResp(payload={}))
    seen = {}
    monkeypatch.setattr(blink.logging, "basicConfig", lambda **kw: seen.update(kw))
    run_cli(monkeypatch, "-v", "roles")
    assert seen["level"] == "DEBUG"


def test_cli_uses_info_level_when_config_is_missing(monkeypatch):
    monkeypatch.delenv("BLINK_API_KEY")
    seen = {}
    monkeypatch.setattr(blink.logging, "basicConfig", lambda **kw: seen.update(kw))
    run_cli(monkeypatch, "endpoints")
    assert seen["level"] == "INFO"


# ------------------------------------------------------------------ draft-validate / draft-save


def write_yaml(tmp_path, text="name: X\n"):
    (tmp_path / "pb.yaml").write_text(text)


def test_cli_draft_validate_posts_yaml(monkeypatch, tmp_path):
    write_yaml(tmp_path)
    calls = fake_requests(monkeypatch, FakeResp(text=""))
    run_cli(monkeypatch, "draft-validate", "pb.yaml")
    method, url, kw = calls[0]
    assert (method, url.endswith("/workspace/ws1/playbooks/validate")) == ("POST", True)
    assert kw["json"] == {"playbook": "name: X\n", "advanced": False}


def test_cli_draft_save_reads_the_draft_then_saves(monkeypatch, tmp_path, capsys):
    write_yaml(tmp_path)
    draft = {"branch": "draft", "playbook_version_id": "uuid-1", "playbook_version_generation_id": 7}
    saved = {"id": "uuid-1", "version_id": 15, "generation_id": 8, "Playbook": {}, "updated_at": 1}
    calls = fake_requests(monkeypatch, FakeResp(payload=draft), FakeResp(payload=saved))
    run_cli(monkeypatch, "draft-save", "pb1", "pb.yaml", "--yes")
    assert [c[0] for c in calls] == ["GET", "POST"]
    assert calls[0][1].endswith("/playbooks/pb1/draft")
    assert calls[1][1].endswith("/playbooks/pb1/versions/uuid-1/save")
    assert calls[1][2]["json"] == {"playbook": "name: X\n", "generation_id": 7}
    out = json.loads(capsys.readouterr().out)
    assert out == {"id": "uuid-1", "version_id": 15, "generation_id": 8}


def test_cli_draft_save_needs_yes_and_sends_nothing(monkeypatch, tmp_path, capsys):
    write_yaml(tmp_path)
    calls = fake_requests(monkeypatch, FakeResp(payload={}))
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, "draft-save", "pb1", "pb.yaml")
    assert e.value.code == 2 and calls == []
    assert "--yes" in capsys.readouterr().err


def test_cli_draft_save_dry_run_sends_nothing(monkeypatch, tmp_path, capsys):
    write_yaml(tmp_path)
    calls = fake_requests(monkeypatch, FakeResp(payload={}))
    run_cli(monkeypatch, "--dry-run", "draft-save", "pb1", "pb.yaml")
    out = capsys.readouterr().out
    assert calls == [] and "/versions/VERSION_UUID/save" in out and "secret-key" not in out


def test_cli_draft_save_refuses_when_there_is_no_draft(monkeypatch, tmp_path):
    write_yaml(tmp_path)
    calls = fake_requests(monkeypatch, FakeResp(payload={"branch": "public", "version_id": 0}))
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, "draft-save", "pb1", "pb.yaml", "--yes")
    assert e.value.code == 1 and [c[0] for c in calls] == ["GET"]


def test_cli_draft_commands_reject_files_outside_cwd(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, "draft-validate", "../x.yaml")
    assert e.value.code == 2


def test_cli_draft_create_makes_the_playbook_then_saves_the_first_draft(monkeypatch, tmp_path, capsys):
    write_yaml(tmp_path)
    calls = fake_requests(
        monkeypatch,
        FakeResp(payload={"id": "pb9"}),
        FakeResp(payload={"id": "uuid-1"}),
        FakeResp(payload={"branch": "draft", "version_id": 1}),
    )
    run_cli(monkeypatch, "draft-create", "My PB", "pb.yaml", "--pack", "pk1", "--yes")
    assert [c[0] for c in calls] == ["POST", "POST", "GET"]
    assert calls[0][1].endswith("/workspace/ws1/playbooks/ui")
    assert calls[0][2]["json"]["name"] == "My PB" and calls[0][2]["json"]["pack_id"] == "pk1"
    assert calls[1][1].endswith("/playbooks/pb9/versions/new/save")
    assert calls[1][2]["json"] == {"playbook": "name: X\n", "generation_id": 0}
    assert json.loads(capsys.readouterr().out) == {"id": "pb9", "branch": "draft", "version_id": 1}


def test_cli_draft_create_needs_yes_and_dry_run_sends_nothing(monkeypatch, tmp_path, capsys):
    write_yaml(tmp_path)
    calls = fake_requests(monkeypatch, FakeResp(payload={}))
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, "draft-create", "My PB", "pb.yaml")
    assert e.value.code == 2 and calls == []
    run_cli(monkeypatch, "--dry-run", "draft-create", "My PB", "pb.yaml")
    out = capsys.readouterr().out
    assert calls == [] and "/playbooks/ui" in out and "/versions/new/save" in out


def test_cli_draft_create_reports_the_id_when_the_first_save_fails(monkeypatch, tmp_path, capsys):
    write_yaml(tmp_path)
    fake_requests(monkeypatch, FakeResp(payload={"id": "pb9"}), FakeResp(status=500, payload={"error": "x"}))
    with pytest.raises(SystemExit):
        run_cli(monkeypatch, "draft-create", "My PB", "pb.yaml", "--yes")
    assert "pb9" in capsys.readouterr().err


def test_cli_draft_save_with_a_version_name_sends_the_manual_save_fields(monkeypatch, tmp_path):
    write_yaml(tmp_path)
    draft = {"branch": "draft", "playbook_version_id": "uuid-1", "playbook_version_generation_id": 7}
    calls = fake_requests(monkeypatch, FakeResp(payload=draft), FakeResp(payload={"id": "uuid-1"}))
    run_cli(monkeypatch, "draft-save", "pb1", "pb.yaml", "--name", "v name", "--description", "why", "--yes")
    assert calls[1][2]["json"] == {
        "playbook": "name: X\n", "generation_id": 7,
        "version_name": "v name", "version_description": "why", "source": "manual",
    }  # fmt: skip


def test_cli_draft_save_description_without_a_name_is_refused(monkeypatch, tmp_path):
    write_yaml(tmp_path)
    calls = fake_requests(monkeypatch, FakeResp(payload={}))
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, "draft-save", "pb1", "pb.yaml", "--description", "why", "--yes")
    assert e.value.code == 2 and calls == []
