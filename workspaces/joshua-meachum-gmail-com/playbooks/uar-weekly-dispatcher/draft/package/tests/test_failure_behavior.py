"""Failure-path tests for the dispatcher: what S4 `refresh` and S22 `select` do with the outputs that the failed,
timeout and empty mocks (S1, S20, S21; see ../../mock_outputs.json) would hand them, plus the retry settings in
playbook.yaml. Results are written up in ../../tests/testing_results.md."""

import json
import re
from pathlib import Path

import pytest
from blink_context import make_context
from uar_dispatcher import refresh, select

DRAFT = Path(__file__).resolve().parents[2]
MOCKS = json.loads((DRAFT / "mock_outputs.json").read_text())
YAML = (DRAFT / "playbook.yaml").read_text()
CTX = make_context(metadata={"start_time": 1796900000000})
NO_DATA = "no access data"


def test_mock_file_has_failed_and_timeout_states():
    assert {"completed", "failed", "timeout"} <= set(MOCKS["S1"]["core.pythonV2"])
    assert "failed" in MOCKS["S20"]["tables.GetRecordsV3"] and "failed" in MOCKS["S21"]["tables.GetRecordsV3"]


@pytest.mark.parametrize("state", ["failed", "timeout"])
def test_refresh_rejects_the_s1_failure_mocks(state):
    with pytest.raises(ValueError, match=NO_DATA):
        refresh(CTX, MOCKS["S1"]["core.pythonV2"][state])


@pytest.mark.parametrize("bad", ["", None, "<html>503</html>", "[1, 2]", '{"users": []}', '{"users": "x"}'])
def test_refresh_rejects_empty_or_malformed_s1_output(bad):
    with pytest.raises(ValueError, match=NO_DATA):
        refresh(CTX, bad)


def test_refresh_rejects_a_user_without_an_email():
    with pytest.raises(ValueError, match="has no email"):
        refresh(CTX, json.dumps({"aws": {"user": {}}}))


def test_s1_placeholder_raises_when_its_mock_is_off():
    code = re.search(r"code: \|-\n((?:            .*\n?)+)", YAML).group(1)
    with pytest.raises(NotImplementedError, match="enable the mock output"):
        exec(compile("\n".join(line[12:] for line in code.splitlines()), "S1", "exec"), {})


def test_select_treats_error_shaped_s20_as_no_open_reviews():
    """Documents a gap: a failed S20 that still produced an output starts nothing, and nothing is logged."""
    failed = json.loads(MOCKS["S20"]["tables.GetRecordsV3"]["failed"])
    assert select(CTX, failed, {"results": []})["count"] == 0


def test_select_with_error_shaped_s21_ignores_waiting_forms():
    """Documents a gap: a failed S21 hides the 'form still waiting' rows, so the review would be started again."""
    failed = json.loads(MOCKS["S21"]["tables.GetRecordsV3"]["failed"])
    open_rows = {"results": [{"review_key": "2026-Q4|a@x.com"}]}
    assert select(CTX, open_rows, failed)["count"] == 1


def _step(step_id: str) -> str:
    m = re.search(rf"        id: {step_id}\n(.*?)(?=\n      - action:|\n          - action:|\Z)", YAML, re.S)
    return m.group(1)


@pytest.mark.parametrize("step_id", ["S20", "S21"])
def test_query_steps_retry_on_429_and_5xx_with_backoff(step_id):
    s = _step(step_id)
    assert "retry: true" in s and "max_retries: 3" in s and "interval_type: exponential" in s
    assert '"429"' in s and "500-599" in s


@pytest.mark.parametrize("step_id", ["S1", "S3", "S4", "S10", "S11", "S12", "S13", "S14", "S22", "S24"])
def test_other_steps_have_no_retry(step_id):
    """Documents the current config: only S20 and S21 retry."""
    assert "retry:" not in _step(step_id)
