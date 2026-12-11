"""A failed quality gate must block the dashboard."""

import json

import pytest

from de_power import dashboard


def test_failed_gate_blocks_dashboard(tmp_path, monkeypatch):
    report = tmp_path / "quality_report.json"
    report.write_text(json.dumps({"passed": False, "feeds": {}, "global_breaches": ["x"]}))
    monkeypatch.setattr(dashboard, "REPORT_PATH", report)
    with pytest.raises(RuntimeError, match="refusing to publish"):
        dashboard.build()
    assert dashboard.main() == 1


def test_missing_report_blocks_dashboard(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "REPORT_PATH", tmp_path / "absent.json")
    with pytest.raises(RuntimeError, match="no quality report"):
        dashboard.build()
