"""Quality gate logic, tested without dbt or DuckDB."""

import pytest
import yaml

from de_power.quality_gate import THRESHOLDS_PATH, attribute_tests, evaluate


@pytest.fixture
def thresholds():
    return yaml.safe_load(THRESHOLDS_PATH.read_text())


def series(feed, key, completeness=100.0, gap=0):
    return {
        "feed": feed,
        "series_key": key,
        "completeness_pct": completeness,
        "longest_unaccepted_missing_run_hours": gap,
    }


ALL_SERIES = [
    series("smard_generation", "solar"),
    series("smard_consumption", "grid_load"),
    series("smard_price", "day_ahead_price"),
    series("open_meteo", "kassel"),
]


def t(feed, status="pass", name=None):
    return {"test": name or f"t_{feed}_{status}", "feed": feed, "status": status, "failures": 0}


def test_all_good_passes(thresholds):
    report = evaluate([t("smard_price"), t("cross")], [], ALL_SERIES, [], thresholds)
    assert report["passed"]
    assert report["feeds"]["smard_price"]["test_pass_rate_pct"] == 100.0


def test_one_failed_test_fails_only_its_feed(thresholds):
    tests = [t("smard_price", "fail", "gap_test"), t("smard_price"), t("smard_generation")]
    report = evaluate(tests, [], ALL_SERIES, [], thresholds)
    assert not report["passed"]
    assert not report["feeds"]["smard_price"]["passed"]
    assert report["feeds"]["smard_generation"]["passed"]
    assert report["feeds"]["smard_price"]["test_pass_rate_pct"] == 50.0
    assert "gap_test" in report["feeds"]["smard_price"]["breaches"][0]


def test_skipped_test_is_not_a_pass(thresholds):
    report = evaluate([t("cross", "skipped")], [], ALL_SERIES, [], thresholds)
    assert not report["feeds"]["cross"]["passed"]


def test_warn_counts_as_pass_but_is_reported(thresholds):
    report = evaluate([t("cross", "warn")], [], ALL_SERIES, [], thresholds)
    assert report["passed"]
    assert report["feeds"]["cross"]["tests_warned"] == 1


def test_low_completeness_breaches(thresholds):
    bad = [
        *ALL_SERIES[:2],
        series("smard_price", "day_ahead_price", completeness=95.0),
        ALL_SERIES[3],
    ]
    report = evaluate([], [], bad, [], thresholds)
    assert not report["feeds"]["smard_price"]["passed"]


def test_long_unaccepted_gap_breaches(thresholds):
    bad = [series("smard_generation", "solar", gap=3), *ALL_SERIES[1:]]
    report = evaluate([], [], bad, [], thresholds)
    assert any(
        "consecutive missing hours" in b for b in report["feeds"]["smard_generation"]["breaches"]
    )


def test_feed_without_series_breaches(thresholds):
    report = evaluate([], [], ALL_SERIES[:3], [], thresholds)  # no weather at all
    assert not report["feeds"]["open_meteo"]["passed"]


def test_weather_ingest_failure_breaches(thresholds):
    report = evaluate([], [], ALL_SERIES, [{"feed": "open_meteo", "note": "HTTP 429"}], thresholds)
    assert not report["feeds"]["open_meteo"]["passed"]


def test_attribution_requires_exactly_one_feed_tag():
    manifest = {
        "nodes": {
            "test.p.a": {"name": "a", "tags": ["feed_smard_price"]},
            "test.p.b": {"name": "b", "tags": []},
            "test.p.c": {"name": "c", "tags": ["feed_cross", "feed_smard_price"]},
        },
        "unit_tests": {"unit_test.p.m.u": {"name": "u", "config": {"tags": ["feed_cross"]}}},
    }
    run_results = {
        "results": [
            {"unique_id": "test.p.a", "status": "pass"},
            {"unique_id": "test.p.b", "status": "pass"},
            {"unique_id": "test.p.c", "status": "pass"},
            {"unique_id": "unit_test.p.m.u", "status": "pass"},
            {"unique_id": "model.p.x", "status": "success"},
        ]
    }
    rows, problems = attribute_tests(run_results, manifest)
    assert [r["test"] for r in rows] == ["a", "u"]
    assert len(problems) == 2


def test_unattributed_tests_fail_the_gate(thresholds):
    report = evaluate([], ["test b has feed tags []"], ALL_SERIES, [], thresholds)
    assert not report["passed"]
