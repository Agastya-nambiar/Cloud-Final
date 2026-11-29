"""
GreenOps Dashboard v2 — Production Live Website Dashboard
Features:
  - ISO 21031 SCI per job (operational + embodied)
  - Electricity Maps v5 carbon forecast (real-time)
  - Open Electricity historical grid data
  - Real-time scheduling decisions
  - Auto-refresh via manual button (no st_autorefresh component issues)
"""
from pathlib import Path
import sys
import time
from datetime import datetime, timezone

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from greenops_scheduler.engine import Slot, Workload, schedule, summarize
from carbon_model.sci_calculator import (
    SCICalculator, WorkloadExecution, FunctionalUnit,
    DEFAULT_T3_MICRO_HARDWARE, create_sci_calculator,
)
from data_sources.electricity_maps import (
    CarbonForecastProvider, demo_forecast_slots, ElectricityMapsClient,
)
from data_sources.open_electricity import fetch_nsw_intensity_series, fetch_nsw_intensity
from data_sources.carbon_map import (
    create_carbon_map,
    get_australian_regions,
    st_folium,
)

# ── Page config ─────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="GreenOps | SCI Carbon Dashboard",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Sidebar configuration ───────────────────────────────────────────────────
st.sidebar.title("🌱 GreenOps v2")
st.sidebar.caption("ISO 21031 SCI • Carbon-Aware Scheduling • K3s on t3.micro")

# Data source selection
data_source = st.sidebar.selectbox(
    "Carbon Data Source",
    ["Demo (realistic pattern)", "Open Electricity (NSW1)", "Electricity Maps v5"],
    help="Demo works without API keys. Open Electricity and Electricity Maps v5 use your API keys.",
)

use_demo = data_source == "Demo (realistic pattern)"
use_open_electricity = data_source == "Open Electricity (NSW1)"

# SCI weights
st.sidebar.divider()
st.sidebar.subheader("SCI Weights")
w_carbon = st.sidebar.slider("Carbon weight", 0.0, 5.0, 1.0, 0.1)
w_sla = st.sidebar.slider("SLA miss penalty", 1.0, 20.0, 10.0, 1.0)
w_util = st.sidebar.slider("Utilization weight", 0.0, 2.0, 0.5, 0.1)
w_wait = st.sidebar.slider("Queue wait weight", 0.0, 1.0, 0.1, 0.05)

# Hardware config
st.sidebar.divider()
st.sidebar.subheader("Hardware (t3.micro)")
pue = st.sidebar.number_input("PUE", 1.0, 2.0, 1.15, 0.01)
cpu_embodied = st.sidebar.number_input("CPU embodied (kgCO2eq)", 50.0, 500.0, 150.0, 10.0)

# Manual refresh
if st.sidebar.button("🔄 Refresh All Data"):
    st.rerun()

# ── Fetch carbon forecast ──────────────────────────────────────────────────
@st.cache_data(ttl=60)
def get_carbon_forecast(use_demo_flag: bool, use_oe: bool):
    if use_demo_flag:
        slots = demo_forecast_slots(hours=24)
        return slots, "DEMO (realistic NSW pattern)"

    if use_oe:
        try:
            readings = fetch_nsw_intensity_series(24)
            slots = [
                {
                    "slot": i,
                    "timestamp": r["timestamp"],
                    "carbon_intensity_g_kwh": r["carbon_intensity_g_kwh"],
                    "percent_renewable": 0.0,
                    "source": "Open Electricity (NSW1)",
                }
                for i, r in enumerate(readings)
            ]
            return slots, "Open Electricity (NSW1)"
        except Exception as exc:
            st.warning(f"Open Electricity unavailable: {exc}")
            # Fallback to demo
            slots = demo_forecast_slots(hours=24)
            return slots, "DEMO (fallback)"

    try:
        provider = CarbonForecastProvider()
        slots = provider.get_forecast_slots()
        return slots, provider._last_source
    except Exception as exc:
        st.warning(f"Carbon forecast unavailable: {exc}")
        # Fallback to demo
        slots = demo_forecast_slots(hours=24)
        return slots, "DEMO (fallback)"


forecast_slots, source = get_carbon_forecast(use_demo, use_open_electricity)

# ── Build slots and workloads ──────────────────────────────────────────────
slots = [Slot(s["slot"], s["carbon_intensity_g_kwh"]) for s in forecast_slots]

# Realistic workloads based on Alibaba/Google trace patterns
workloads = [
    Workload("etl-daily", 0, 4, 48, 120, True),      # flexible, low power
    Workload("ml-training", 2, 6, 72, 200, True),    # flexible, med power
    Workload("report-gen", 0, 2, 24, 80, False),     # INFLEXIBLE
    Workload("backup-night", 20, 3, 96, 60, True),   # flexible, low power
    Workload("data-sync", 6, 2, 36, 90, True),       # flexible
    Workload("cleanup-hourly", 1, 1, 20, 50, False), # INFLEXIBLE
    Workload("analytics-batch", 8, 4, 60, 110, True),
    Workload("log-processing", 12, 3, 48, 70, True),
]

slot_hours = 5 / 60  # 5-minute slots

# ── Run both strategies ───────────────────────────────────────────────────
baseline_results = schedule(workloads, slots, slot_hours, "baseline")
greenops_results = schedule(workloads, slots, slot_hours, "greenops")

# ── SCI Calculator ────────────────────────────────────────────────────────
hw = DEFAULT_T3_MICRO_HARDWARE
hw.pue = pue
hw.cpu_embodied_kgco2 = cpu_embodied
calc = create_sci_calculator(hw)

intensity_by_slot = {s["slot"]: s["carbon_intensity_g_kwh"] for s in forecast_slots}


def results_to_executions(results, strategy_name):
    """Convert scheduler results to SCI WorkloadExecution objects."""
    executions = []
    for r in results:
        if r["status"] != "SCHEDULED":
            continue
        wl = next(w for w in workloads if w.workload_id == r["workload_id"])
        start = r["start_slot"]
        finish = r["finish_slot"]
        scheduled_intensities = [intensity_by_slot.get(s, 0) for s in range(start, finish)]
        avg_intensity = sum(scheduled_intensities) / len(scheduled_intensities) if scheduled_intensities else 0
        energy_kwh = r["energy_kwh"]
        duration_seconds = wl.duration_slots * slot_hours * 3600
        executions.append(WorkloadExecution(
            job_id=f"{strategy_name}-{wl.workload_id}",
            functional_unit=FunctionalUnit.PER_JOB,
            functional_units_completed=1.0,
            energy_kwh=energy_kwh,
            carbon_intensity_g_per_kwh=avg_intensity,
            duration_seconds=duration_seconds,
            cpu_cores_reserved=0.5,
            memory_gb_reserved=0.5,
            node_name="ip-172-31-32-41",
            timestamp=datetime.now(timezone.utc).timestamp(),
        ))
    return executions


base_exec = results_to_executions(baseline_results, "baseline")
green_exec = results_to_executions(greenops_results, "greenops")

base_sci = [calc.calculate_sci(e) for e in base_exec]
green_sci = [calc.calculate_sci(e) for e in green_exec]

# ── Header metrics ────────────────────────────────────────────────────────
st.title("🌱 GreenOps — Live SCI Carbon Dashboard")
st.caption(f"ISO 21031 SCI | Carbon Forecast: {source} | Manual refresh")

col1, col2, col3, col4, col5 = st.columns(5)

if forecast_slots:
    latest = forecast_slots[0]
    col1.metric(
        "⚡ Marginal Intensity (now)",
        f'{latest["carbon_intensity_g_kwh"]:.0f} gCO₂eq/kWh',
        delta=f'{latest.get("percent_renewable", 0):.0f}% renewable',
        delta_color="inverse",
    )

    # Carbon-Free Share from Electricity Maps v5
    if source == "Electricity Maps v5":
        try:
            em = ElectricityMapsClient()
            cf = em.get_carbon_free_share(zone="AU-NSW")
            cf_percent = cf.get("carbon_free_percent", 0)
            col1.caption(f"🟢 Carbon-Free: {cf_percent:.0f}%")
        except Exception:
            pass

    # Best 6-hour window
    intensities = [s["carbon_intensity_g_kwh"] for s in forecast_slots]
    window_slots = 6 * 60 // 5  # 6 hours at 5-min resolution
    best_avg = float('inf')
    best_idx = 0
    for i in range(len(intensities) - window_slots + 1):
        wavg = sum(intensities[i:i + window_slots]) / window_slots
        if wavg < best_avg:
            best_avg = wavg
            best_idx = i
    col2.metric(
        "🔮 Best 6h Window",
        f'{best_avg:.0f} gCO₂eq/kWh',
        delta=f'at {forecast_slots[best_idx]["timestamp"][11:16]}',
        delta_color="normal",
    )
    col3.metric("📊 Data Source", source)
else:
    col1.error("No carbon data available")

base_sum = summarize(baseline_results)
green_sum = summarize(greenops_results)

col4.metric(
    "📋 Baseline SCI",
    f'{sum(s.sci_per_unit for s in base_sci) / max(1, len(base_sci)):.1f} g/job',
)
col5.metric(
    "📋 GreenOps SCI",
    f'{sum(s.sci_per_unit for s in green_sci) / max(1, len(green_sci)):.1f} g/job',
)

# ── SCI Comparison Charts ─────────────────────────────────────────────────
st.divider()
st.subheader("📐 Software Carbon Intensity (ISO 21031)")

if base_sci and green_sci:
    base_avg = sum(s.sci_per_unit for s in base_sci) / len(base_sci)
    green_avg = sum(s.sci_per_unit for s in green_sci) / len(green_sci)
    reduction = (base_avg - green_avg) / base_avg * 100 if base_avg > 0 else 0

    m1, m2, m3 = st.columns(3)
    m1.metric("Baseline SCI (avg)", f"{base_avg:.2f} gCO₂eq/job")
    m2.metric("GreenOps SCI (avg)", f"{green_avg:.2f} gCO₂eq/job")
    m3.metric("SCI Reduction", f"{reduction:.1f}%",
              delta_color="normal" if reduction > 0 else "inverse")

    # Per-job SCI chart
    sci_df = pd.DataFrame(
        [
            {
                "Job": e.job_id.replace("baseline-", "B-").replace("greenops-", "G-"),
                "Strategy": "Baseline" if "baseline" in e.job_id else "GreenOps",
                "SCI (gCO₂eq/job)": s.sci_per_unit,
                "Operational (g)": s.operational_gco2,
                "Embodied (g)": s.embodied_gco2,
                "Energy (kWh)": s.breakdown["energy_kwh"],
                "Intensity (g/kWh)": s.breakdown["carbon_intensity_g_per_kwh"],
            }
            for e, s in zip(base_exec, base_sci)
        ]
        + [
            {
                "Job": e.job_id.replace("baseline-", "B-").replace("greenops-", "G-"),
                "Strategy": "Baseline" if "baseline" in e.job_id else "GreenOps",
                "SCI (gCO₂eq/job)": s.sci_per_unit,
                "Operational (g)": s.operational_gco2,
                "Embodied (g)": s.embodied_gco2,
                "Energy (kWh)": s.breakdown["energy_kwh"],
                "Intensity (g/kWh)": s.breakdown["carbon_intensity_g_per_kwh"],
            }
            for e, s in zip(green_exec, green_sci)
        ]
    )

    fig_sci = px.bar(
        sci_df,
        x="Job",
        y="SCI (gCO₂eq/job)",
        color="Strategy",
        barmode="group",
        title="SCI per Job: Baseline vs GreenOps",
        color_discrete_map={"Baseline": "#ef4444", "GreenOps": "#10b981"},
    )
    fig_sci.update_layout(xaxis_tickangle=-45, height=400)
    st.plotly_chart(fig_sci, use_container_width=True)

    # SCI breakdown (operational vs embodied)
    fig_breakdown = go.Figure()
    for strategy, sci_list in [("Baseline", base_sci), ("GreenOps", green_sci)]:
        jobs = [
            e.job_id.replace(f"{strategy.lower()}-", "")
            for e in (base_exec if strategy == "Baseline" else green_exec)
        ]
        fig_breakdown.add_trace(
            go.Bar(
                name=f"{strategy} Operational",
                x=jobs,
                y=[s.operational_gco2 for s in sci_list],
                marker_color="#3b82f6",
            )
        )
        fig_breakdown.add_trace(
            go.Bar(
                name=f"{strategy} Embodied",
                x=jobs,
                y=[s.embodied_gco2 for s in sci_list],
                marker_color="#94a3b8",
            )
        )
    fig_breakdown.update_layout(
        barmode="stack",
        title="SCI Breakdown: Operational vs Embodied Carbon",
        height=400,
        xaxis_tickangle=-45,
    )
    st.plotly_chart(fig_breakdown, use_container_width=True)

# ── Carbon Forecast Chart ─────────────────────────────────────────────────
st.divider()
st.subheader("📈 24-Hour Marginal Carbon Forecast")

if forecast_slots:
    df_forecast = pd.DataFrame(forecast_slots)
    df_forecast["timestamp"] = pd.to_datetime(df_forecast["timestamp"])

    # Remove inf/NaN values
    df_forecast = df_forecast.replace([float("inf"), float("-inf")], float("nan")).dropna(
        subset=["carbon_intensity_g_kwh"]
    )

    if len(df_forecast) == 0:
        st.warning("No valid carbon data available")
    else:
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=df_forecast["timestamp"],
                y=df_forecast["carbon_intensity_g_kwh"],
                mode="lines+markers",
                name="Carbon Intensity (gCO₂eq/kWh)",
                line=dict(color="#ef4444", width=2),
                marker=dict(size=4),
            )
        )
        fig.add_trace(
            go.Scatter(
                x=df_forecast["timestamp"],
                y=df_forecast["percent_renewable"],
                mode="lines",
                name="% Renewable",
                yaxis="y2",
                line=dict(color="#10b981", width=1, dash="dot"),
            )
        )

        # Highlight best window (only if enough data points)
        intensities = df_forecast["carbon_intensity_g_kwh"].values
        window_slots = min(6 * 60 // 5, len(intensities))  # 6 hours or available data

        if len(intensities) >= window_slots and window_slots > 1:
            best_avg = float("inf")
            best_start = 0
            for i in range(len(intensities) - window_slots + 1):
                wavg = intensities[i : i + window_slots].mean()
                if wavg < best_avg:
                    best_avg = wavg
                    best_start = i

            end_idx = min(best_start + window_slots - 1, len(df_forecast) - 1)
            fig.add_vrect(
                x0=df_forecast["timestamp"].iloc[best_start],
                x1=df_forecast["timestamp"].iloc[end_idx],
                fillcolor="green",
                opacity=0.1,
                layer="below",
                line_width=0,
                annotation_text="Best window",
                annotation_position="top left",
            )

        fig.update_layout(
            yaxis=dict(title="gCO₂eq/kWh", side="left"),
            yaxis2=dict(title="% Renewable", side="right", overlaying="y", range=[0, 100]),
            xaxis=dict(title="Time (UTC)"),
            height=400,
            hovermode="x unified",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig, use_container_width=True)
else:
    st.info("No carbon data available. Select a data source and click Refresh.")

# ── Carbon Map ─────────────────────────────────────────────────────────────
st.divider()
st.subheader("🗺️ Carbon Intensity Map — Australia")

if source == "Electricity Maps v5":
    try:
        em = ElectricityMapsClient()
        regions = get_australian_regions(em)
        m = create_carbon_map(regions)
        if m is not None and st_folium is not None:
            st_folium(m, width=700, height=400, key="carbon_map")
        elif st_folium is None:
            st.warning("Map library not installed. Install: pip install folium streamlit-folium")
    except Exception as exc:
        st.warning(f"Map data unavailable: {exc}")
else:
    st.info("🗺️ Map requires Electricity Maps v5 data source. Select it in the sidebar.")

# ── Scheduling Results Table ──────────────────────────────────────────────
st.divider()
st.subheader("📋 Scheduling Results")

summary_df = pd.DataFrame(
    [
        {
            "Strategy": "Baseline",
            "Scheduled": base_sum["scheduled"],
            "SLA Misses": base_sum["sla_misses"],
            "Energy (kWh)": base_sum["energy_kwh"],
            "Carbon (g)": base_sum["carbon_g"],
            "Avg SCI (g/job)": base_avg if base_sci else 0,
        },
        {
            "Strategy": "GreenOps",
            "Scheduled": green_sum["scheduled"],
            "SLA Misses": green_sum["sla_misses"],
            "Energy (kWh)": green_sum["energy_kwh"],
            "Carbon (g)": green_sum["carbon_g"],
            "Avg SCI (g/job)": green_avg if green_sci else 0,
        },
    ]
)
st.dataframe(summary_df, use_container_width=True, hide_index=True)

# Per-job details
details = []
for r in baseline_results:
    if r["status"] == "SCHEDULED":
        details.append({"Strategy": "Baseline", **r})
for r in greenops_results:
    if r["status"] == "SCHEDULED":
        details.append({"Strategy": "GreenOps", **r})

if details:
    details_df = pd.DataFrame(details)
    st.dataframe(details_df, use_container_width=True, hide_index=True)

# ── Footer ────────────────────────────────────────────────────────────────
st.divider()
st.caption(
    f"Last updated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} | "
    f"GreenOps v2 | ISO 21031 SCI | {source} | "
    f"t3.micro K3s | Click Refresh to update data"
)