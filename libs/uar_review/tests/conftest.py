import json
import sys
from pathlib import Path

import pytest

# Make the lib importable without installing it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REPO = Path(__file__).resolve().parents[3]
MOCK = REPO / "workspaces/joshua-meachum-gmail-com/playbooks/uar-workflow-updated/draft/uar_mock_data.json"
NOW = "2026-12-10T09:00:00+00:00"


@pytest.fixture
def mock_doc():
    return json.loads(MOCK.read_text())
