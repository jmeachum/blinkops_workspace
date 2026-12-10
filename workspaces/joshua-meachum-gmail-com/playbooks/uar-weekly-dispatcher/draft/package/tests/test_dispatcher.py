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
    assert out["summary"]["items"] == 18
    assert list(out["by_table"]) == ["uar_campaigns", "uar_identities", "uar_entitlements", "uar_reviews",
                                     "uar_review_items"]
    assert [len(b) for b in out["by_table"]["uar_review_items"]] == [18]
    assert "campaign_key = '2026-Q4' AND final_decision = 'Pending'" in out["open_sql"]
    assert out["reviews_sql"].endswith("WHERE campaign_key = '2026-Q4'")


def test_refresh_quotes_the_campaign_key(capsys):
    out = refresh(make_context(inputs={"campaign_key": "Q'4"}), MOCK.read_text())
    capsys.readouterr()
    assert "campaign_key = 'Q''4'" in out["open_sql"]


def test_select_skips_waiting_forms(capsys):
    open_rows = {"results": [{"review_key": "2026-Q4|a@x.com"}, {"review_key": "2026-Q4|b@x.com"}]}
    reviews = {"results": [{"review_key": "2026-Q4|a@x.com", "status": "Awaiting User",
                            "form_expires_at": "2026-12-20T00:00:00Z"}]}
    out = select(make_context(metadata={"start_time": START}), open_rows, reviews)
    capsys.readouterr()
    assert out["count"] == 1 and out["reviews"][0]["identity_key"] == "b@x.com"
