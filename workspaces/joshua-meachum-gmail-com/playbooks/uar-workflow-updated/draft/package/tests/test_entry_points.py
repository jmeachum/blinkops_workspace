import json
from pathlib import Path

import pytest
from blink_context import make_context
from uar_review import transform
from uar_user_review import after_manager, after_user, form_sent, rows, start, summary

HERE = Path(__file__).resolve()
MOCK = HERE.parents[2] / "uar_mock_data.json"
NOW = "2026-12-10T09:00:00+00:00"
RK = "2026-Q4|emma.wilson@example.com"


@pytest.fixture
def table():
    out = transform.build(json.loads(MOCK.read_text()), "2026-Q4", NOW)["tables"]
    items = [{**r, "user_decision": "Pending", "manager_review_required": False, "manager_decision": "Pending",
              "manager_justification": "", "final_decision": "Pending"} for r in out["uar_review_items"]]
    return {"items": {"results": items}, "reviews": {"results": out["uar_reviews"]}}


def ctx(**inputs):
    base = {"campaign_key": "2026-Q4", "identity_key": "Emma.Wilson@example.com"}
    return make_context(inputs={**base, **inputs}, metadata={"execution_id": "exec-1"})


def test_start_user_stage(table, capsys):
    out = start(ctx(), table["reviews"], table["items"])
    assert json.loads(capsys.readouterr().out) == out
    assert out["stage"] == "user" and out["count"] == 18 and out["review_key"] == RK
    assert out["user_email"] == "emma.wilson@example.com" and out["manager_email"] == "david.miller@example.com"


def test_full_user_then_manager_flow(table, capsys):
    s = start(ctx(), table["reviews"], table["items"])
    sent = form_sent(ctx(review_window_hours=24), s["review"], "user")
    assert sent["status"] == "Awaiting User" and sent["last_execution_id"] == "exec-1"
    resp = {k: "Keep" for k in s["field_map"]}
    u = after_user(ctx(), s["items"], json.dumps({"response": resp}), s["field_map"], "false")
    assert u["stage"] == "manager"
    m = start(ctx(), table["reviews"], u["items"])
    assert m["stage"] == "manager" and m["count"] == 8
    resp = {k: "Revoke" for k in m["field_map"]}
    done = after_manager(ctx(), m["items"], resp, m["field_map"], False, "1")
    assert done["review"]["status"] == "Complete"
    final = start(ctx(), table["reviews"], done["items"])
    assert final["stage"] == "complete" and final["count"] == 0
    capsys.readouterr()


def test_user_timeout(table, capsys):
    s = start(ctx(), table["reviews"], table["items"])
    u = after_user(ctx(), s["items"], None, s["field_map"], "true")
    assert u["review"]["status"] == "User No Response" and u["stop"] is True
    capsys.readouterr()


def test_no_items_is_complete_and_inputs_required(capsys):
    assert start(ctx(), [], [])["stage"] == "complete"
    with pytest.raises(ValueError, match="campaign_key and identity_key"):
        start(make_context(inputs={"campaign_key": "2026-Q4"}), [], [])
    capsys.readouterr()


def test_rows_shapes():
    assert rows([{"a": 1}, "x"]) == [{"a": 1}]
    assert rows({"records": [{"a": 1}]}) == [{"a": 1}]
    assert rows({"a": 1}) == [{"a": 1}]
    assert rows({}) == [] and rows(None) == [] and rows("[]") == []


def test_queries_quote_values(capsys):
    from uar_user_review import queries
    out = queries(ctx(identity_key="o'brien@x.com"))
    capsys.readouterr()
    assert out["items_sql"] == "SELECT * FROM uar_review_items WHERE review_key = '2026-Q4|o''brien@x.com'"
    assert out["review_sql"].startswith("SELECT * FROM uar_reviews WHERE review_key = ")


def test_outputs_for_blink_actions(table, capsys):
    from uar_user_review import manager_form
    s = start(ctx(), table["reviews"], table["items"])
    assert json.loads(s["form_json"]) == s["form"]
    assert s["manager_attempts"] == [1, 2, 3]
    sent = form_sent(ctx(), {}, "user")
    assert sent["records"] == [{k: v for k, v in sent.items() if k != "records"}]
    assert sent["review_key"] == RK
    u = after_user(ctx(), s["items"], {k: "Keep" for k in s["field_map"]}, s["field_map"])
    assert u["review_records"] == [u["review"]] and u["has_updates"] is True
    m = manager_form(ctx(), u["items"])
    assert m["count"] == 8 and json.loads(m["form_json"]) == m["form"]
    capsys.readouterr()


def test_override_emails_change_only_the_recipients(table, capsys):
    out = start(ctx(user_override_email=" tester@x.com ", manager_override_email="lead@x.com"),
                table["reviews"], table["items"])
    assert out["user_email"] == "tester@x.com" and out["manager_email"] == "lead@x.com"
    assert out["review_key"] == RK  # records stay keyed by the reviewed user
    blank = start(ctx(user_override_email="", manager_override_email=""), table["reviews"], table["items"])
    assert blank["user_email"] == "emma.wilson@example.com"
    assert blank["manager_email"] == "david.miller@example.com"
    capsys.readouterr()


def test_manager_resend_counts_attempts_and_summary(table, capsys):
    s = start(ctx(), table["reviews"], table["items"])
    u = after_user(ctx(), s["items"], {k: "Keep" for k in s["field_map"]}, s["field_map"])
    review_row = {**s["review"], "manager_attempts": 0}
    # S30 gets the loop item (S25.item) as the attempt number
    assert [form_sent(ctx(), review_row, "manager", n)["manager_attempts"] for n in ("1", "2")] == [1, 2]
    out = summary(ctx(), {"results": [{**review_row, "status": "Awaiting Manager", "manager_attempts": 2}]},
                  {"results": u["items"]})
    assert out["review_key"] == RK and out["items_open"] == 8 and out["status"] == "Awaiting Manager"
    assert "Manager attempts: 2" in out["text"]
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == out
