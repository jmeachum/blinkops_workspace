import json
from pathlib import Path

from blink_context import make_context
from uar_dispatcher import campaign_key, refresh, select

MOCK = Path(__file__).resolve().parents[4] / "uar-workflow-updated/draft/uar_mock_data.json"
START = 1796900000000  # 2026-12-10


def test_campaign_key_defaults_to_the_quarter():
    assert campaign_key(make_context(metadata={"start_time": START})) == "2026-Q4"
    assert campaign_key(make_context(inputs={"campaign_key": " 2026-Q3 "})) == "2026-Q3"


def test_refresh_builds_batches_from_the_mock(capsys):
    out = refresh(make_context(metadata={"start_time": START}), MOCK.read_text())
    assert json.loads(capsys.readouterr().out) == out
    assert out["campaign_key"] == "2026-Q4"
    assert [b["table"] for b in out["batches"]] == ["uar_campaigns", "uar_identities", "uar_entitlements",
                                                   "uar_reviews", "uar_review_items"]
    assert out["summary"]["items"] == 18


def test_select_skips_waiting_forms(capsys):
    open_rows = {"results": [{"review_key": "2026-Q4|a@x.com"}, {"review_key": "2026-Q4|b@x.com"}]}
    reviews = {"results": [{"review_key": "2026-Q4|a@x.com", "status": "Awaiting User",
                            "form_expires_at": "2026-12-20T00:00:00Z"}]}
    out = select(make_context(metadata={"start_time": START}), open_rows, reviews)
    capsys.readouterr()
    assert out["count"] == 1 and out["reviews"][0]["identity_key"] == "b@x.com"
