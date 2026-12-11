"""Write output/dashboard.html: one self-contained page, no server needed.

Refuses to run if the last quality gate did not pass (unless explicitly
overridden), so a bad run cannot publish. Plotly's JavaScript is inlined, so
the file works offline; that makes it a few megabytes.
"""

from __future__ import annotations

import html
import json
import logging

import pandas as pd
import plotly.graph_objects as go

from de_power import load
from de_power.config import OUTPUT_DIR, WAREHOUSE_PATH
from de_power.quality_gate import REPORT_PATH

log = logging.getLogger(__name__)

# Sources are folded into 8 groups so they fit an 8-colour categorical
# palette checked for colour-vision deficiency (fixed order, never cycled).
GROUPS = [
    ("Wind onshore", ["wind_onshore"], "#257de0"),
    ("Wind offshore", ["wind_offshore"], "#f47230"),
    ("Solar", ["solar"], "#00b894"),
    ("Biomass", ["biomass"], "#f2a600"),
    ("Hydro and other renewable", ["hydro", "other_renewable"], "#ee7fac"),
    ("Natural gas", ["natural_gas"], "#008a17"),
    ("Coal (lignite and hard coal)", ["lignite", "hard_coal"], "#6a4ce2"),
    (
        "Other (pumped storage, other conventional)",
        ["pumped_storage", "other_conventional"],
        "#ec4647",
    ),
]
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"

LAYOUT = dict(
    template="plotly_white",
    font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", size=13, color=TEXT),
    margin=dict(l=60, r=20, t=30, b=40),
    hovermode="x unified",
    legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
)


def _daily_mix(con) -> pd.DataFrame:
    df = con.execute("""
        select t.local_date, f.energy_source_key, sum(f.energy_mwh) / 1000 as gwh,
               count(*) filter (where f.energy_mwh is null) as missing_hours
        from marts.fct_electricity_hourly f join marts.dim_time t using (hour_utc)
        where f.flow_type = 'generation'
        group by all
    """).df()
    key_to_group = {k: name for name, keys, _ in GROUPS for k in keys}
    df["group"] = df["energy_source_key"].map(key_to_group)
    if df["group"].isna().any():
        raise ValueError(f"unmapped sources: {set(df.loc[df.group.isna(), 'energy_source_key'])}")
    return df.groupby(["local_date", "group"], as_index=False)[["gwh", "missing_hours"]].sum()


def mix_figure(daily: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    for name, _, color in GROUPS:
        part = daily[daily["group"] == name].sort_values("local_date")
        fig.add_trace(
            go.Scatter(
                x=part["local_date"],
                y=part["gwh"],
                name=name,
                stackgroup="mix",
                mode="lines",
                line=dict(width=0.5, color="#ffffff"),
                fillcolor=color,
                hovertemplate="%{y:,.1f} GWh",
            )
        )
    fig.update_layout(**LAYOUT, height=460, yaxis_title="GWh per day")
    fig.update_layout(legend_traceorder="normal")
    fig.update_yaxes(gridcolor=GRID)
    return fig


def _wind(con) -> pd.DataFrame:
    return con.execute("""
        select hour_utc, hour_label_local, local_date,
               wind_total_mwh / 1000 as wind_gwh, wind_speed_100m_ms_mean,
               wind_speed_100m_ms_husum, weather_endpoint
        from marts.mart_wind_weather_hourly
        where wind_total_mwh is not null
        order by hour_utc
    """).df()


def wind_scatter(wind: pd.DataFrame) -> go.Figure:
    fig = go.Figure(
        go.Scattergl(
            x=wind["wind_speed_100m_ms_mean"],
            y=wind["wind_gwh"],
            mode="markers",
            marker=dict(size=5, color="#257de0", opacity=0.35),
            text=wind["hour_label_local"],
            hovertemplate="%{text}<br>%{x:.1f} m/s, %{y:.1f} GWh<extra></extra>",
            showlegend=False,
        )
    )
    fig.update_layout(
        **{**LAYOUT, "hovermode": "closest"},
        height=420,
        xaxis_title="Mean wind speed at 100 m, 3 locations (m/s)",
        yaxis_title="Wind generation, on- + offshore (GWh in the hour)",
    )
    fig.update_xaxes(gridcolor=GRID)
    fig.update_yaxes(gridcolor=GRID)
    return fig


def wind_timeseries(wind: pd.DataFrame) -> go.Figure:
    """Two panels with a shared time axis instead of one chart with two y-axes."""
    from plotly.subplots import make_subplots

    daily = wind.groupby("local_date", as_index=False).agg(
        wind_gwh=("wind_gwh", "sum"), speed=("wind_speed_100m_ms_mean", "mean")
    )
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        subplot_titles=(
            "Wind generation (GWh per day)",
            "Mean wind speed at 100 m (m/s, daily mean)",
        ),
    )
    fig.add_trace(
        go.Scatter(
            x=daily["local_date"],
            y=daily["wind_gwh"],
            mode="lines",
            line=dict(width=2, color="#257de0"),
            name="Wind generation",
            hovertemplate="%{y:,.0f} GWh",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=daily["local_date"],
            y=daily["speed"],
            mode="lines",
            line=dict(width=2, color="#f47230"),
            name="Wind speed",
            hovertemplate="%{y:.1f} m/s",
        ),
        row=2,
        col=1,
    )
    fig.update_layout(**LAYOUT, height=480, showlegend=False)
    fig.update_yaxes(gridcolor=GRID)
    for ann in fig.layout.annotations:
        ann.update(x=0, xanchor="left", font=dict(size=13, color=TEXT_2))
    return fig


def _monthly_table(daily: pd.DataFrame) -> str:
    d = daily.copy()
    d["month"] = pd.to_datetime(d["local_date"]).dt.strftime("%Y-%m")
    pivot = d.pivot_table(index="month", columns="group", values="gwh", aggfunc="sum")
    pivot = pivot[[g[0] for g in GROUPS]]
    pivot["Total"] = pivot.sum(axis=1)
    return pivot.round(0).astype(int).to_html(classes="data", border=0)


def _status(ok: bool) -> str:
    return (
        '<span class="status ok">&#10003; Pass</span>'
        if ok
        else '<span class="status bad">&#10007; Fail</span>'
    )


def quality_panel(report: dict, con) -> str:
    esc = html.escape
    rows = []
    for name, f in report["feeds"].items():
        compl = min((s["completeness_pct"] for s in f["series"]), default=None)
        rate = "-" if f["test_pass_rate_pct"] is None else f"{f['test_pass_rate_pct']:.1f}%"
        breaches = "<br>".join(esc(b) for b in f["breaches"]) or "-"
        rows.append(
            f"<tr><td>{esc(name)}</td><td class=n>{f['tests_passed']} / {f['tests_total']}</td>"
            f"<td class=n>{rate}</td><td class=n>{len(f['series']) or '-'}</td>"
            f"<td class=n>{'-' if compl is None else f'{compl:.3f}%'}</td>"
            f"<td>{_status(f['passed'])}</td><td>{breaches}</td></tr>"
        )
    series_rows = []
    for name, f in report["feeds"].items():
        for s in f["series"]:
            series_rows.append(
                f"<tr><td>{esc(name)}</td><td>{esc(s['series_key'])}</td>"
                f"<td class=n>{s['expected_hours']:,}</td><td class=n>{s['hours_with_row']:,}</td>"
                f"<td class=n>{s['hours_with_value']:,}</td>"
                f"<td class=n>{s['completeness_pct']:.3f}%</td>"
                f"<td class=n>{s['longest_missing_run_hours']}</td>"
                f"<td class=n>{s['accepted_exception_hours']}</td></tr>"
            )
    exc = (
        "".join(
            f"<li><b>{esc(e['series_key'])}</b>, {esc(e['first_local_date'])} to "
            f"{esc(e['last_local_date'])}: {esc(e['reason'])} "
            f"(reviewed {esc(e['reviewed_on'])})</li>"
            for e in report.get("accepted_exceptions", [])
        )
        or "<li>None</li>"
    )
    counts = con.execute("""
        select 'fct_electricity_hourly' as model, count(*) as row_count
        from marts.fct_electricity_hourly
        union all
        select 'fct_day_ahead_price_hourly', count(*) from marts.fct_day_ahead_price_hourly
        union all
        select 'mart_wind_weather_hourly', count(*) from marts.mart_wind_weather_hourly
        union all select 'dim_time', count(*) from marts.dim_time
    """).fetchall()
    count_rows = "".join(f"<tr><td>{m}</td><td class=n>{n:,}</td></tr>" for m, n in counts)
    w = report["window"]
    gate = _status(report["passed"])
    return f"""
    <p>Gate result: {gate} &nbsp; Tests run at {esc(report["dbt_tests_generated_at_utc"])} UTC.
    Window: local days {esc(w["start_local_date"])} to {esc(w["end_local_date"])}.
    Weather: <b>{esc(str(w["weather_endpoint"]))}</b> endpoint, local days
    {esc(str(w["weather_start_local_date"]))} to {esc(str(w["weather_end_local_date"]))}
    ({esc(str(w["weather_note"]))}).</p>
    <h3>Per feed</h3>
    <table class="data"><thead><tr><th>Feed</th><th>Tests passed</th><th>Pass rate</th>
    <th>Series</th><th>Lowest series completeness</th><th>Status</th>
    <th>Failed gates</th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table>
    <h3>Per series</h3>
    <table class="data"><thead><tr><th>Feed</th><th>Series</th><th>Expected hours</th>
    <th>Hours with a row</th><th>Hours with a value</th><th>Completeness</th>
    <th>Longest missing run (h)</th><th>Accepted exception hours</th></tr></thead>
    <tbody>{"".join(series_rows)}</tbody></table>
    <h3>Accepted source gaps</h3><ul>{exc}</ul>
    <h3>Mart row counts</h3>
    <table class="data"><tbody>{count_rows}</tbody></table>
    """


CSS = """
body{margin:0;background:#fafafa;color:#191919;
font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px}
h1{font-size:24px;margin:0 0 4px} h2{font-size:19px;margin:32px 0 4px}
h3{font-size:15px;margin:20px 0 6px}
.sub,.note{color:#666} .card{background:#fff;border:1px solid #e6e6e6;border-radius:8px;
padding:16px;margin-top:12px}
table.data{border-collapse:collapse;width:100%;font-size:13px}
table.data th,table.data td{padding:4px 8px;border-bottom:1px solid #eee;text-align:left;
vertical-align:top}
table.data td.n,table.data td:not(:first-child){font-variant-numeric:tabular-nums}
.status{font-weight:600;white-space:nowrap} .status.ok{color:#006c10} .status.bad{color:#dc3c3d}
details{margin-top:8px} footer{margin-top:32px;color:#666;font-size:13px}
"""


def build(allow_failed_gate: bool = False) -> str:
    if not REPORT_PATH.exists():
        raise RuntimeError("no quality report; run `de-power gate` first")
    report = json.loads(REPORT_PATH.read_text())
    if not report["passed"] and not allow_failed_gate:
        raise RuntimeError("the last quality gate failed; refusing to publish the dashboard")

    con = load.connect(WAREHOUSE_PATH, read_only=True)
    try:
        daily = _daily_mix(con)
        wind = _wind(con)
        panel = quality_panel(report, con)
    finally:
        con.close()

    mix_html = mix_figure(daily).to_html(full_html=False, include_plotlyjs=True)
    scatter_html = wind_scatter(wind).to_html(full_html=False, include_plotlyjs=False)
    ts_html = wind_timeseries(wind).to_html(full_html=False, include_plotlyjs=False)
    corr = wind["wind_speed_100m_ms_mean"].corr(wind["wind_gwh"])
    banner = (
        ""
        if report["passed"]
        else (
            '<p class="card" style="border-color:#dc3c3d"><b>Quality gate FAILED.</b> '
            "This page was built with --allow-failed-gate and must not be published.</p>"
        )
    )
    start = pd.Timestamp(daily["local_date"].min()).date()
    end = pd.Timestamp(daily["local_date"].max()).date()
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>German electricity: generation, wind and data quality</title>
<style>{CSS}</style></head>
<body><main>
<h1>German electricity: generation, wind and data quality</h1>
<p class="sub">SMARD data for Germany, local days {start} to {end}. All times are stored
in UTC; days shown here are German local calendar days.</p>
{banner}
<h2>Generation mix</h2>
<p class="note">Daily net generation by source group, GWh. A day's value is the sum of
its hours; the two DST days have 23 and 25 hours. Days with a missing hour are summed
without it (see the quality panel).</p>
<div class="card">{mix_html}
<details><summary>Table view: monthly generation (GWh)</summary>{_monthly_table(daily)}</details>
</div>
<h2>Wind generation versus wind speed</h2>
<p class="note">Hourly on- and offshore wind generation against mean 100 m wind speed at
three points (Husum, Kassel, Munich), {len(wind):,} hours. Pearson correlation over these
hours: r = {corr:.2f}. Three points do not represent Germany's wind fleet; the relationship
is indicative only.</p>
<div class="card">{scatter_html}</div>
<div class="card">{ts_html}</div>
<h2>Data quality</h2>
<div class="card">{panel}</div>
<footer>Electricity data: Bundesnetzagentur | SMARD.de, licensed under CC BY 4.0.
Weather data: Open-Meteo.com, licensed under CC BY 4.0. Generated {report["generated_at_utc"]} UTC.
</footer>
</main></body></html>"""


def main(allow_failed_gate: bool = False) -> int:
    try:
        page = build(allow_failed_gate)
    except RuntimeError as exc:
        log.error("%s", exc)
        return 1
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / "dashboard.html"
    out.write_text(page, encoding="utf-8")
    log.info("wrote %s (%.1f MB)", out, out.stat().st_size / 1e6)
    return 0
