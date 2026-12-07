"""Mock outputs: reading the enabled steps out of a playbook YAML."""

import blink_sync as bs

YAML = """name: Hello World
workflow:
  - section: Steps
    steps:
      - action: core.bash
        id: S2
        name: Run Bash Script
        inputs:
          code: echo hi
      - action: core.pythonV2
        id: S4
        mock_output_enabled: true
        selected_mock_output_state: completed
        inputs:
          id: not-a-step-id
          cli_version: 3.13.9
      - action: core.pythonV2
        name: Disabled
        id: S5
        mock_output_enabled: false
"""


def test_mock_steps():
    assert bs.mock_steps(YAML) == [
        ("S2", "core.bash", False),
        ("S4", "core.pythonV2", True),
        ("S5", "core.pythonV2", False),
    ]


def test_mock_path():
    assert bs.mock_path("pb", "S4", "core.pythonV2", "failed").endswith("/pb/S4/mock_output/core.pythonV2/failed")
    assert bs.mock_path("pb", "S4", "core.pythonV2").endswith("/pb/S4/mock_output")
