"""Command line entry point: `de-power <command>`.

de-power ingest      download SMARD and Open-Meteo, read CSVs, load raw tables
de-power transform   dbt build (models and tests)
de-power gate        quality gate, exits non-zero on a breach
de-power dashboard   write output/dashboard.html (refuses if the gate failed)
de-power run         all four, stopping at the first failure
de-power dst-demo    print what naive local-time handling would do to the data
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import subprocess
import sys

from de_power.config import DBT_DIR, DEFAULT_END, DEFAULT_START, WAREHOUSE_PATH

log = logging.getLogger("de_power")


def _date(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def cmd_ingest(args: argparse.Namespace) -> int:
    from de_power.ingest import IngestOptions, run_ingest
    from de_power.window import Window

    opts = IngestOptions(
        window=Window(args.start, args.end),
        warehouse=WAREHOUSE_PATH,
        use_smard_api=not args.no_smard_api,
        use_weather=not args.no_weather,
    )
    run_ingest(opts)
    return 0


def cmd_transform(_: argparse.Namespace) -> int:
    """dbt seed, run, then test.

    Not `dbt build`: build skips models downstream of a failing test, which
    would also skip the quality model, and then a failing run could not
    explain itself. Here every model is built, all tests run, and the quality
    gate decides whether anything is published.
    """
    env = {**os.environ, "DE_POWER_DB": str(WAREHOUSE_PATH)}
    common = ["--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)]
    for step in ("seed", "run", "test"):
        # Seeds are tiny; a full refresh avoids stale column types.
        extra = ["--full-refresh"] if step == "seed" else []
        cmd = ["dbt", step, *common, *extra]
        log.info("running: %s", " ".join(cmd))
        rc = subprocess.call(cmd, env=env)
        if rc and step != "test":
            return rc
        if step == "test":
            return rc
    return 0


def cmd_gate(_: argparse.Namespace) -> int:
    from de_power.quality_gate import main as gate_main

    return gate_main()


def cmd_dashboard(args: argparse.Namespace) -> int:
    from de_power.dashboard import main as dashboard_main

    return dashboard_main(allow_failed_gate=args.allow_failed_gate)


def cmd_dst_demo(_: argparse.Namespace) -> int:
    from de_power.dst_demo import main as demo_main

    return demo_main()


def cmd_run(args: argparse.Namespace) -> int:
    rc = cmd_ingest(args)
    if rc:
        return rc
    # The gate runs even if dbt fails: it reads dbt's results and writes the
    # quality report. The run still fails if either step failed.
    dbt_rc = cmd_transform(args)
    gate_rc = cmd_gate(args)
    if dbt_rc or gate_rc:
        log.error("not publishing: dbt exit code %s, gate exit code %s", dbt_rc, gate_rc)
        return dbt_rc or gate_rc
    return cmd_dashboard(args)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="de-power")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_ingest_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--start", type=_date, default=DEFAULT_START, help="first local day")
        p.add_argument("--end", type=_date, default=DEFAULT_END, help="last local day")
        p.add_argument("--no-smard-api", action="store_true", help="use only CSV files")
        p.add_argument("--no-weather", action="store_true", help="skip Open-Meteo")

    p_ingest = sub.add_parser("ingest")
    add_ingest_args(p_ingest)
    p_ingest.set_defaults(func=cmd_ingest)
    sub.add_parser("transform").set_defaults(func=cmd_transform)
    sub.add_parser("gate").set_defaults(func=cmd_gate)
    p_dash = sub.add_parser("dashboard")
    p_dash.add_argument("--allow-failed-gate", action="store_true")
    p_dash.set_defaults(func=cmd_dashboard)
    sub.add_parser("dst-demo").set_defaults(func=cmd_dst_demo)
    p_run = sub.add_parser("run")
    add_ingest_args(p_run)
    p_run.set_defaults(func=cmd_run, allow_failed_gate=False)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
