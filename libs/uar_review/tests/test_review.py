import json

import pytest
from uar_review import review, transform

NOW = "2026-12-10T09:00:00+00:00"
LATER = "2026-12-12T09:00:00+00:00"


@pytest.fixture
def items(mock_doc):
    """The items as the per-user run reads them from the table: data fields plus the state defaults."""
    recs = transform.build(mock_doc, "2026-Q4", NOW)["tables"]["uar_review_items"]
    return [{**r, "user_decision": "Pending", "manager_review_required": False, "manager_decision": "Pending",
             "manager_justification": "", "final_decision": "Pending", "remediation_status": "Not Required"}
            for r in recs]


RK = "2026-Q4|emma.wilson@example.com"


def answer_all(form, value):
    return {k: value for k in form["field_map"]}


def test_user_form_lists_every_open_item_flagged_first(items):
    f = review.user_form(items, "Emma Wilson", "2026-Q4")
    assert f["count"] == 18 and len(f["form"]) == 18
    first = f["form"]["p001"]
    assert first["type"] == "single-select" and first["required"] is True
    assert first["options"] == ["Keep", "Revoke"] and first["options_type"] == "static"
    assert first["enforce_connection_types"] is None
    assert first["display_name"].startswith("#1 ⚠ HIGH · ")
    assert sum("⚠" in v["display_name"] for v in f["form"].values()) == 8
    assert all(len(v["display_name"]) <= 80 for v in f["form"].values())
    assert "8 marked" in f["description"] and f["header"] == "Access review 2026-Q4: Emma Wilson"


def test_default_decision_by_risk():
    assert review.default_decision({"risk_level": "HIGH"}) == "Revoke"
    assert review.default_decision({"risk_level": "MEDIUM"}) == "Keep"
    assert review.default_decision({"risk_level": "low"}) == "Keep"
    assert review.default_decision({}) == "Revoke"  # unknown risk: the safer choice
    assert review.default_decision({"risk_level": "MEDIUM", "over_privileged": True}) == "Revoke"


def test_forms_are_prefilled_by_risk(items):
    f = review.user_form(items, "Emma Wilson", "2026-Q4")
    by_key = {i["item_key"]: i for i in items}
    for key, field in f["form"].items():
        it = by_key[f["field_map"][key]]
        assert field["default"] == ("Revoke" if it["risk_level"] == "HIGH" else "Keep")
        assert field["default"] in field["options"]
    assert sum(v["default"] == "Revoke" for v in f["form"].values()) == 8
    assert "prefilled" in f["description"]
    kept = review.apply_user_review(items, answer_all(f, "Keep"), f["field_map"], RK, NOW)["items"]
    m = review.manager_form(kept)
    assert {v["default"] for k, v in m["form"].items() if not k.endswith("_justification")} == {"Revoke"}
    assert {v["default"] for k, v in m["form"].items() if k.endswith("_justification")} == {""}


def test_details_table_numbers_match_form_labels(items):
    f = review.user_form(items, "Emma Wilson", "2026-Q4")
    html = f["table_html"]
    assert html.startswith("<table") and html.count("<tr>") == 19  # header + 18 rows
    first = f["form"]["p001"]["display_name"]
    assert ">1 ⚠</td>" in html and first.split(" · ")[-1] in html
    assert "Why flagged" not in html


def test_details_table_escapes_html():
    html = review.details_html([(1, {"permission_name": "<script>x</script>", "scope": "a&b"})])
    assert "<script>" not in html and "&lt;script&gt;" in html and "a&amp;b" in html


def test_manager_table_adds_reason(items):
    f = review.user_form(items)
    out = review.apply_user_review(items, answer_all(f, "Keep"), f["field_map"], RK, LATER)
    m = review.manager_form(out["items"])
    assert "Why flagged" in m["table_html"] and m["table_html"].count("<tr>") == 9
    assert m["form"]["m001_justification"]["display_name"] == "#1 justification (required to keep)"


def test_user_keeps_everything_sends_flagged_to_manager(items):
    f = review.user_form(items)
    out = review.apply_user_review(items, answer_all(f, "Keep"), f["field_map"], RK, LATER)
    assert out["stage"] == "manager" and out["stop"] is False
    assert out["review"] == {"review_key": RK, "status": "Awaiting Manager", "items_open": 8,
                             "user_responded_at": LATER}
    assert len(out["updates"]) == 18
    assert {tuple(sorted(u)) for u in out["updates"]} == {tuple(sorted(out["updates"][0]))}  # uniform
    m = review.manager_form(out["items"], "Emma Wilson", "2026-Q4")
    assert m["count"] == 8 and len(m["form"]) == 16
    assert m["form"]["m001_justification"]["required"] is False
    assert m["form"]["m001_justification"]["placeholder"]  # the over-privileged reason
    normal = [u for u in out["updates"] if not u["manager_review_required"]]
    assert all(u["manager_decision"] == "Not Required" and u["final_decision"] == "Keep" for u in normal)


def test_user_revokes_flagged_needs_no_manager(items):
    f = review.user_form(items)
    resp = {k: ("Revoke" if items_by_key(items)[v]["over_privileged"] else "Keep")
            for k, v in f["field_map"].items()}
    out = review.apply_user_review(items, resp, f["field_map"], RK, LATER)
    assert out["stage"] == "complete" and out["stop"] is True
    assert out["review"]["status"] == "Complete" and out["review"]["items_open"] == 0
    assert review.manager_form(out["items"])["count"] == 0
    revoked = [u for u in out["updates"] if u["user_decision"] == "Revoke"]
    assert len(revoked) == 8 and all(u["remediation_status"] == "Pending" for u in revoked)


def test_user_timeout_records_no_response_and_stops(items):
    f = review.user_form(items)
    out = review.apply_user_review(items, None, f["field_map"], RK, LATER, timed_out=True)
    assert out["stop"] is True and out["stage"] == "user"
    assert out["review"] == {"review_key": RK, "status": "User No Response", "items_open": 18}
    assert all(u["user_decision"] == "No Response" for u in out["updates"])
    # next week the form is sent again with the same items
    assert review.user_form(out["items"])["count"] == 18


def test_manager_decisions_and_justification(items):
    f = review.user_form(items)
    after_user = review.apply_user_review(items, answer_all(f, "Keep"), f["field_map"], RK, LATER)["items"]
    m = review.manager_form(after_user)
    keys = list(m["field_map"])
    resp = {keys[0]: "Revoke", keys[1]: "Keep", f"{keys[1]}_justification": "On-call SRE this quarter",
            keys[2]: "Keep", f"{keys[2]}_justification": "  "}
    resp.update({k: "Keep" for k in keys[3:]})
    resp.update({f"{k}_justification": "needed" for k in keys[3:]})
    out = review.apply_manager_review(after_user, resp, m["field_map"], RK, LATER, attempt=1)
    assert out["resend"] is True and out["stop"] is False
    assert out["missing_justification"] == [m["field_map"][keys[2]]]
    assert out["review"]["status"] == "Awaiting Manager" and out["review"]["items_open"] == 1
    by = {u["item_key"]: u for u in out["updates"]}
    assert by[m["field_map"][keys[0]]]["final_decision"] == "Revoke"
    assert by[m["field_map"][keys[1]]]["manager_justification"] == "On-call SRE this quarter"
    # the form comes back with only the item that lacked a justification
    again = review.manager_form(out["items"])
    assert again["count"] == 1
    k = next(iter(again["field_map"]))
    done = review.apply_manager_review(out["items"], {k: "Keep", f"{k}_justification": "ok"},
                                       again["field_map"], RK, LATER, attempt=2)
    assert done["review"]["status"] == "Complete" and done["stop"] is True


def test_manager_keep_without_justification_after_last_attempt_is_no_response(items):
    f = review.user_form(items)
    after_user = review.apply_user_review(items, answer_all(f, "Keep"), f["field_map"], RK, LATER)["items"]
    m = review.manager_form(after_user)
    out = review.apply_manager_review(after_user, answer_all(m, "Keep"), m["field_map"], RK, LATER, attempt=3)
    assert out["resend"] is False and out["review"]["status"] == "Manager No Response"
    assert all(u["manager_decision"] == "No Response" for u in out["updates"])


def test_manager_timeout(items):
    f = review.user_form(items)
    after_user = review.apply_user_review(items, answer_all(f, "Keep"), f["field_map"], RK, LATER)["items"]
    m = review.manager_form(after_user)
    out = review.apply_manager_review(after_user, {}, m["field_map"], RK, LATER, timed_out=True)
    assert out["review"] == {"review_key": RK, "status": "Manager No Response", "items_open": 8}
    assert review.next_stage(out["items"]) == "manager"  # asked again next week


@pytest.mark.parametrize("shape", [
    lambda a: a,
    lambda a: {"response": {"inputs": a}},
    lambda a: [{"name": k, "value": [v]} for k, v in a.items()],
    lambda a: {"data": [{"name": k, "value": {"value": v.lower()}} for k, v in a.items()]},
])
def test_answers_found_in_any_response_shape(items, shape):
    f = review.user_form(items)
    out = review.apply_user_review(items, shape(answer_all(f, "Revoke")), f["field_map"], RK, LATER)
    assert all(u["user_decision"] == "Revoke" for u in out["updates"])


def test_answers_unrelated_response():
    assert review.answers({"x": {"y": [1, {"z": 2}]}}, {"p001": "k"}) == {}
    assert review.answers([{"name": "a", "value": 1}], {"p001": "k"}) == {}


def test_apply_ignores_unknown_items_and_stage_helpers(items):
    assert review.next_stage([]) == "complete"
    out = review.apply_user_review(items, {"p001": "Keep"}, {"p001": "missing"}, RK, LATER)
    assert out["updates"] == []
    out = review.apply_manager_review(items, {"m001": "Keep"}, {"m001": "missing"}, RK, LATER)
    assert out["updates"] == []


def test_form_sent_sets_expiry_and_attempts():
    r = review.form_sent({"review_key": RK, "user_attempts": 2}, "user", NOW, 160, "exec-1")
    assert r == {"review_key": RK, "status": "Awaiting User", "form_expires_at": "2026-12-17T01:00:00+00:00",
                 "user_form_sent_at": NOW, "user_attempts": 3, "last_execution_id": "exec-1"}
    m = review.form_sent({"review_key": RK}, "manager", NOW)
    assert m["status"] == "Awaiting Manager" and m["manager_attempts"] == 1


def test_form_sent_counts_each_resend_in_one_run():
    """The manager loop reads the review row once, then sends up to three forms: the count must still grow."""
    row = {"review_key": RK, "manager_attempts": 1}  # one manager form in an earlier run
    assert [review.form_sent(row, "manager", NOW, attempt=n)["manager_attempts"] for n in (1, 2, 3)] == [2, 3, 4]
    assert review.form_sent(row, "manager", NOW, attempt=0)["manager_attempts"] == 2


def test_review_summary_after_manager_keeps_one_with_justification(items):
    u = review.apply_user_review(items, answer_all(review.user_form(items), "Keep"),
                                 review.user_form(items)["field_map"], RK, NOW)
    mf = review.manager_form(u["items"])
    resp = answer_all(mf, "Revoke")
    first = next(iter(mf["field_map"]))
    resp[first], resp[f"{first}_justification"] = "Keep", "Needed for the infra on-call rota"
    m = review.apply_manager_review(u["items"], resp, mf["field_map"], RK, LATER)
    row = {"review_key": RK, "status": m["review"]["status"], "user_attempts": 1, "manager_attempts": 2}
    out = review.review_summary(row, m["items"])
    assert out["status"] == "Complete" and out["items_total"] == 18 and out["items_open"] == 0
    assert out["final_decisions"] == {"Keep": 11, "Revoke": 7}
    assert out["manager_decisions"] == {"Keep": 1, "Not Required": 10, "Revoke": 7}
    assert out["awaiting_revocation"] == 7
    text = out["text"]
    assert text.startswith(f"USER ACCESS REVIEW {RK}\nStatus: Complete   Open items: 0 of 18")
    assert "Manager attempts: 2" in text and "Over-privileged items (8):" in text
    assert "justification: Needed for the infra on-call rota" in text
    assert text.count("manager Revoke, final Revoke") == 7


def test_review_summary_empty_review():
    out = review.review_summary({}, [])
    assert out["items_total"] == 0 and out["final_decisions"] == {}
    assert "User decisions: none" in out["text"] and "Over-privileged" not in out["text"]


def test_select_reviews_skips_active_forms():
    open_rows = [{"review_key": "2026-Q4|a@x.com"}, {"review_key": "2026-Q4|a@x.com"},
                 {"review_key": "2026-Q4|b@x.com"}, {"review_key": "2026-Q4|c@x.com"}, {}]
    reviews = [
        {"review_key": "2026-Q4|a@x.com", "status": "Awaiting User", "form_expires_at": "2026-12-15T00:00:00Z"},
        {"review_key": "2026-Q4|b@x.com", "status": "Awaiting Manager", "form_expires_at": "2026-12-01T00:00:00Z"},
        {"review_key": "2026-Q4|c@x.com", "status": "User No Response", "form_expires_at": "2026-12-15T00:00:00Z"},
    ]
    got = review.select_reviews(open_rows, reviews, NOW)
    assert got == [
        {"review_key": "2026-Q4|b@x.com", "campaign_key": "2026-Q4", "identity_key": "b@x.com"},
        {"review_key": "2026-Q4|c@x.com", "campaign_key": "2026-Q4", "identity_key": "c@x.com"},
    ]
    assert review.select_reviews(None, None, NOW) == []


def items_by_key(items):
    return {i["item_key"]: i for i in items}


def test_real_blink_form_output_shape(items):
    """The web form step's output after submission (seen 2026-12-10, run 97876e07): a JSON string with the answers
    under ``response``. Before submission the same output is the form URL, which reads as no answers."""
    f = review.user_form(items)
    real = json.dumps({"result": "OK", "response": {k: "Keep" for k in f["field_map"]},
                       "metadata": {"user": "u@example.com", "timestamp": "2026-12-10T07:53:33Z", "session_id": "s"}})
    assert review.answers(real, f["field_map"]) == {k: "Keep" for k in f["field_map"]}
    assert review.answers("https://m3680.app.blinkops.com/forms/x", f["field_map"]) == {}
    out = review.apply_user_review(items, real, f["field_map"], RK, LATER)
    assert out["stage"] == "manager" and out["review"]["status"] == "Awaiting Manager"
