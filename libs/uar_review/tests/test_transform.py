import copy

import pytest
from uar_review import schema, transform
from uar_review.util import chunks, iso, plain, quarter_key, quarter_start

NOW = "2026-12-10T09:00:00+00:00"


def items_by_name(out):
    return {i["permission_name"]: i for i in out["tables"]["uar_review_items"]}


def test_mock_document_fills_all_five_tables(mock_doc):
    out = transform.build(mock_doc, "2026-Q4", NOW)
    t = out["tables"]
    assert out["summary"] == {"campaign_key": "2026-Q4", "identities": 1, "entitlements": 18, "items": 18,
                              "over_privileged_items": 8, "batches": 5}
    assert t["uar_campaigns"] == [{"campaign_key": "2026-Q4", "campaign_name": "User Access Review 2026-Q4",
                                   "started_at": "2026-10-01T00:00:00+00:00",
                                   "systems": ["AWS", "GitHub", "Entra ID"]}]
    ident = t["uar_identities"][0]
    assert ident["identity_key"] == "emma.wilson@example.com"
    assert ident["manager_key"] == "david.miller@example.com"
    assert ident["github_login"] == "emma-wilson" and ident["aws_principal"].endswith("user/emma.wilson")
    assert t["uar_reviews"] == [{"review_key": "2026-Q4|emma.wilson@example.com", "campaign_key": "2026-Q4",
                                 "identity_key": "emma.wilson@example.com",
                                 "manager_key": "david.miller@example.com", "items_total": 18, "items_flagged": 8}]


def test_records_have_exactly_the_data_columns_and_valid_values(mock_doc):
    out = transform.build(mock_doc, "2026-Q4", NOW)
    for table, recs in out["tables"].items():
        cols = schema.data_fields(table)
        for r in recs:
            assert list(r) == cols, table
            for name, v in r.items():
                f = schema.field(table, name)
                opts = f["attributes"].get("options")
                if f["type"] == "single-select":
                    assert v in opts, (table, name, v)
                elif f["type"] == "multi-select":
                    assert set(v) <= set(opts)
                elif f["type"] == "checkbox":
                    assert isinstance(v, bool)
                elif f["type"] == "number":
                    assert isinstance(v, int)
                else:
                    assert isinstance(v, str) and (v or f["role"] != "key")


def test_upsert_never_sends_decisions(mock_doc):
    out = transform.build(mock_doc, "2026-Q4", NOW)
    state = set(schema.fields("uar_review_items", "state")) | set(schema.fields("uar_reviews", "state"))
    for b in out["batches"]:
        assert b["key"] == schema.TABLES[b["table"]]["key"]
        assert not state & set(b["records"][0])
        keys = [r[b["key"]] for r in b["records"]]
        assert len(keys) == len(set(keys)) and all(keys)
    assert [b["table"] for b in out["batches"]] == schema.WRITE_ORDER


def test_keys_are_natural_and_stable(mock_doc):
    a = transform.build(mock_doc, "2026-Q4", NOW)
    b = transform.build(mock_doc, "2026-Q4", "2026-12-17T09:00:00+00:00")
    c = transform.build(mock_doc, "2027-Q1", NOW)
    ka = [i["item_key"] for i in a["tables"]["uar_review_items"]]
    assert ka == [i["item_key"] for i in b["tables"]["uar_review_items"]]
    assert not set(ka) & {i["item_key"] for i in c["tables"]["uar_review_items"]}
    ps = items_by_name(a)["PowerUser"]
    assert ps["entitlement_key"] == "aws|987654321000|permission_set|arn:aws:sso:::permissionSet/ps-prod-poweruser-003"
    assert ps["item_key"] == f"2026-Q4|emma.wilson@example.com|{ps['entitlement_key']}"
    repo = items_by_name(a)["acme-corp/infra-prod"]
    assert repo["entitlement_key"] == "github|acme-corp|repo|acme-corp/infra-prod|admin"


def test_two_users_share_entitlement_rows(mock_doc):
    other = copy.deepcopy(mock_doc)
    other["entra"]["user"]["mail"] = "sam.lee@example.com"
    out = transform.build({"users": [mock_doc, other]}, "2026-Q4", NOW)
    assert out["summary"]["identities"] == 2
    assert out["summary"]["entitlements"] == 18
    assert out["summary"]["items"] == 36
    assert len(out["tables"]["uar_reviews"]) == 2


def test_same_entitlement_by_two_paths_is_one_item(mock_doc):
    doc = copy.deepcopy(mock_doc)
    doc["aws"]["iamPermissions"]["attachedUserPolicies"].append(
        {"policyName": "AmazonEC2FullAccess", "arn": "arn:aws:iam::aws:policy/AmazonEC2FullAccess",
         "overPrivileged": False})
    out = transform.build(doc, "2026-Q4", NOW)
    ec2 = items_by_name(out)["AmazonEC2FullAccess"]
    assert out["summary"]["items"] == 18
    assert ec2["granted_via"] == "Attached to IAM user; IAM group PlatformTeam"
    assert ec2["over_privileged"] is True and ec2["over_privileged_reason"]


def test_item_details(mock_doc):
    items = items_by_name(transform.build(mock_doc, "2026-Q4", NOW))
    assert items["PowerUser"]["scope"] == "AWS account 987654321000 (prod-main, OU Production)"
    assert items["PowerUser"]["risk_level"] == "HIGH"
    assert items["ReadOnlyAccess"]["risk_level"] == "LOW"
    assert items["Global Reader"]["risk_level"] == "LOW"
    assert items["acme-corp/platform-tools"]["risk_level"] == "MEDIUM"
    assert items["Security Admins"]["permission_type"] == "GitHub Team"
    assert {i["permission_type"] for i in items.values()} == set(schema.PERMISSION_TYPES)


def test_input_shapes_and_errors(mock_doc):
    assert transform.build([mock_doc], "K", NOW)["summary"]["items"] == 18
    assert transform.build(iso_json(mock_doc), "K", NOW)["summary"]["items"] == 18
    assert transform.build(mock_doc, "custom", NOW)["tables"]["uar_campaigns"][0]["started_at"] == NOW
    with pytest.raises(ValueError, match="campaign_key"):
        transform.build(mock_doc, "", NOW)
    with pytest.raises(ValueError, match="no access data"):
        transform.build({"other": 1}, "K", NOW)
    with pytest.raises(ValueError, match="no email"):
        transform.build({"github": {"user": {}}}, "K", NOW)


def test_disabled_identity_center_and_missing_blocks():
    doc = {"aws": {"user": {"email": "X@Example.com"}, "identityCenterAssignments": {
        "enabled": False, "accounts": [{"permissionSets": [{"name": "Admin"}]}]}}}
    out = transform.build(doc, "K", NOW)
    assert out["summary"]["items"] == 0
    assert out["tables"]["uar_identities"][0]["identity_key"] == "x@example.com"


def iso_json(doc):
    import json
    return json.dumps(doc)


@pytest.mark.parametrize(("ts", "want"), [
    ("2026-12-10T09:00:00Z", "2026-Q4"), ("2026-01-01T00:00:00+00:00", "2026-Q1"),
    ("2026-06-30T23:00:00+00:00", "2026-Q2"), (1783000000000, "2026-Q3"),
])
def test_quarter_key(ts, want):
    assert quarter_key(ts) == want


def test_util_helpers():
    assert quarter_start("2027-Q2", "x") == "2027-04-01T00:00:00+00:00"
    assert [len(c) for c in chunks(list(range(2500)))] == [1000, 1000, 500]
    assert iso(0) == "1970-01-01T00:00:00+00:00"
    assert plain("not json") == "not json" and plain("{bad") == "{bad"
    assert iso()  # now


def test_rows_shapes():
    from uar_review.util import rows
    assert rows([{"a": 1}, "x"]) == [{"a": 1}]
    assert rows({"records": [{"a": 1}, 2]}) == [{"a": 1}]
    assert rows({"a": 1}) == [{"a": 1}]
    assert rows({}) == [] and rows(None) == [] and rows("[]") == []
