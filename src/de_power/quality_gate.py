"""Quality gate. Runs after `dbt test` and decides whether a run may publish.

It reads three things:
  * dbt's run_results.json and manifest.json, to get each test's outcome and
    the feed tag on that test
  * quality.qa_series_metrics in the warehouse, for completeness and gaps
  * raw.ingest_log, for feeds that failed to download

It writes output/quality_report.json and exits 1 if any threshold in
config/quality_thresholds.yml is breached. Results are reported per feed,
because one overall pass rate hides which feed is broken.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any

import duckdb
import yaml

from de_power.config import DBT_DIR, OUTPUT_DIR, PROJECT_ROOT, WAREHOUSE_PATH

log = logging.getLogger(__name__)

THRESHOLDS_PATH = PROJECT_ROOT / "config" / "quality_thresholds.yml"
REPORT_PATH = OUTPUT_DIR / "quality_report.json"
FEED_TAG_PREFIX = "feed_"
FAILED_STATUSES = {"fail", "error"}


def attribute_tests(run_results: dict, manifest: dict) -> tuple[list[dict], list[str]]:
    """Map each test result to exactly one feed via its feed_* tag.

    Returns (test rows, problems). A test with zero or several feed tags is a
    problem: it would silently drop out of, or double count in, the report.
    """
    rows, problems = [], []
    for result in run_results["results"]:
        uid = result["unique_id"]
        if uid.startswith("test."):
            node = manifest["nodes"].get(uid, {})
        elif uid.startswith("unit_test."):
            node = manifest.get("unit_tests", {}).get(uid, {})
            node = {**node, "tags": node.get("tags") or node.get("config", {}).get("tags", [])}
        else:
            continue
        feeds = sorted(
            t[len(FEED_TAG_PREFIX) :] for t in node.get("tags", []) if t.startswith(FEED_TAG_PREFIX)
        )
        if len(feeds) != 1:
            problems.append(f"test {node.get('name', uid)} has feed tags {feeds}; expected one")
            continue
        rows.append(
            {
                "test": node.get("name", uid),
                "feed": feeds[0],
                "status": result["status"],
                "failures": result.get("failures"),
                "message": result.get("message"),
            }
        )
    return rows, problems


def evaluate(
    tests: list[dict],
    attribution_problems: list[str],
    series_metrics: list[dict],
    ingest_failures: list[dict],
    thresholds: dict,
) -> dict[str, Any]:
    """Pure function: inputs in, report out. Unit-tested without dbt or DuckDB."""
    feeds_cfg = thresholds["feeds"]
    by_feed: dict[str, dict] = {
        name: {
            "tests_total": 0,
            "tests_passed": 0,
            "tests_failed": [],
            "tests_warned": 0,
            "series": [],
            "breaches": [],
        }
        for name in feeds_cfg
    }
    global_breaches = list(attribution_problems)

    for t in tests:
        feed = by_feed.get(t["feed"])
        if feed is None:
            global_breaches.append(f"test {t['test']} has unknown feed '{t['feed']}'")
            continue
        feed["tests_total"] += 1
        if t["status"] == "pass":
            feed["tests_passed"] += 1
        elif t["status"] == "warn":
            feed["tests_passed"] += 1
            feed["tests_warned"] += 1
        elif t["status"] in FAILED_STATUSES:
            feed["tests_failed"].append({"test": t["test"], "failures": t["failures"]})
        else:  # skipped or unknown: not a pass
            feed["tests_failed"].append(
                {"test": t["test"], "failures": None, "status": t["status"]}
            )

    for m in series_metrics:
        feed = by_feed.get(m["feed"])
        if feed is None:
            global_breaches.append(f"series {m['series_key']} has unknown feed '{m['feed']}'")
            continue
        feed["series"].append(m)

    for f in ingest_failures:
        name = f["feed"].split(":", 1)[0]
        target = {"smard_api": None, "open_meteo": "open_meteo"}.get(name)
        msg = f"ingest of {f['feed']} failed: {f['note']}"
        if target:
            by_feed[target]["breaches"].append(msg)
        else:
            global_breaches.append(msg)

    for name, cfg in feeds_cfg.items():
        feed = by_feed[name]
        failed = len(feed["tests_failed"])
        if failed > cfg.get("max_failed_tests", 0):
            names = ", ".join(t["test"] for t in feed["tests_failed"])
            feed["breaches"].append(f"{failed} failed test(s): {names}")
        if "min_series_completeness_pct" in cfg:
            if not feed["series"]:
                feed["breaches"].append("no series metrics found (feed missing entirely?)")
            for s in feed["series"]:
                if s["completeness_pct"] < cfg["min_series_completeness_pct"]:
                    feed["breaches"].append(
                        f"{s['series_key']}: completeness {s['completeness_pct']}% "
                        f"< {cfg['min_series_completeness_pct']}%"
                    )
                limit = cfg.get("max_unaccepted_missing_run_hours")
                if limit is not None and s["longest_unaccepted_missing_run_hours"] > limit:
                    feed["breaches"].append(
                        f"{s['series_key']}: {s['longest_unaccepted_missing_run_hours']} "
                        f"consecutive missing hours > {limit}"
                    )
        total = feed["tests_total"]
        feed["test_pass_rate_pct"] = (
            round(100.0 * feed["tests_passed"] / total, 2) if total else None
        )
        feed["passed"] = not feed["breaches"]

    passed = not global_breaches and all(f["passed"] for f in by_feed.values())
    return {"passed": passed, "global_breaches": global_breaches, "feeds": by_feed}


def _load_json(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; run `dbt test` first")
    return json.loads(path.read_text())


def _query(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict]:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def _jsonable(value: Any) -> Any:
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return value


def build_report(warehouse: Path = WAREHOUSE_PATH, target_dir: Path = DBT_DIR / "target") -> dict:
    run_results = _load_json(target_dir / "run_results.json")
    manifest = _load_json(target_dir / "manifest.json")
    thresholds = yaml.safe_load(THRESHOLDS_PATH.read_text())

    con = duckdb.connect(str(warehouse), read_only=True)
    try:
        series = _query(con, "select * from quality.qa_series_metrics order by feed, series_key")
        ingest = _query(
            con,
            "select feed, status, row_count, note, ingested_at_utc "
            "from staging.stg_pipeline__ingest_log",
        )
        window = _query(con, "select * from intermediate.int_pipeline__window")[0]
        exceptions = _query(con, "select * from reference.known_source_gaps")
        ingested_at = max(r["ingested_at_utc"] for r in ingest)
    finally:
        con.close()

    tests, problems = attribute_tests(run_results, manifest)
    if run_results["args"].get("which") != "test":
        problems.append("run_results.json is not from `dbt test`")
    generated = dt.datetime.fromisoformat(
        run_results["metadata"]["generated_at"].replace("Z", "+00:00")
    ).replace(tzinfo=None)
    if generated < ingested_at:
        problems.append("dbt test results are older than the last ingest; run dbt again")
    if not tests:
        problems.append("no dbt test results found")

    report = evaluate(
        tests,
        problems,
        series,
        [r for r in ingest if r["status"] == "failed"],
        thresholds,
    )
    report.update(
        {
            "generated_at_utc": dt.datetime.now(dt.UTC).replace(tzinfo=None).isoformat(),
            "dbt_tests_generated_at_utc": generated.isoformat(),
            "window": {k: _jsonable(v) for k, v in window.items()},
            "ingest_log": [{k: _jsonable(v) for k, v in r.items()} for r in ingest],
            "accepted_exceptions": [{k: _jsonable(v) for k, v in r.items()} for r in exceptions],
            "tests": tests,
        }
    )
    for feed in report["feeds"].values():
        feed["series"] = [{k: _jsonable(v) for k, v in s.items()} for s in feed["series"]]
    return report


def print_summary(report: dict) -> None:
    print("\nQUALITY GATE")
    print(f"{'feed':20s} {'tests':>7s} {'pass %':>7s} {'series':>6s} {'min compl. %':>13s}  status")
    for name, f in report["feeds"].items():
        compl = min((s["completeness_pct"] for s in f["series"]), default=None)
        rate = "-" if f["test_pass_rate_pct"] is None else f"{f['test_pass_rate_pct']:.1f}"
        print(
            f"{name:20s} {f['tests_total']:>7d} {rate:>7s} {len(f['series']):>6d} "
            f"{'-' if compl is None else f'{compl:.3f}':>13s}  {'PASS' if f['passed'] else 'FAIL'}"
        )
        for b in f["breaches"]:
            print(f"    breach: {b}")
    for b in report["global_breaches"]:
        print(f"breach: {b}")
    for e in report["accepted_exceptions"]:
        print(
            f"accepted exception: {e['series_key']} {e['first_local_date']}..{e['last_local_date']}"
        )
    print(f"\nGATE {'PASSED' if report['passed'] else 'FAILED'}\n")


def main() -> int:
    try:
        report = build_report()
    except Exception as exc:  # noqa: BLE001 - any failure to evaluate is a failed gate
        log.error("quality gate could not evaluate: %s", exc)
        report = {
            "passed": False,
            "global_breaches": [f"gate could not evaluate: {exc}"],
            "feeds": {},
            "accepted_exceptions": [],
        }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, default=str))
    print_summary(report)
    log.info("wrote %s", REPORT_PATH)
    return 0 if report["passed"] else 1
