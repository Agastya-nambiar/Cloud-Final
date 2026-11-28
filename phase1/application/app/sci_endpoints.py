"""
FastAPI SCI endpoints — ISO 21031 Software Carbon Intensity
Add these to phase1/application/app/main.py
"""
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel, Field
from typing import List, Optional, Dict
from datetime import datetime, timezone
import time

from carbon_model.sci_calculator import (
    SCICalculator, WorkloadExecution, FunctionalUnit,
    DEFAULT_T3_MICRO_HARDWARE, create_sci_calculator
)
from greenops_scheduler.engine import Slot, Workload, schedule, summarize
from data_sources.watttime_forecast import CarbonForecastProvider, demo_forecast_slots

router = APIRouter(prefix="/api/v1/sci", tags=["SCI"])

# Hardware spec (configure for your t3.micro)
_hardware = DEFAULT_T3_MICRO_HARDWARE
_calc = create_sci_calculator(_hardware)


# ── Request/Response models ─────────────────────────────────────────────

class WorkloadInput(BaseModel):
    workload_id: str = Field(min_length=1)
    release_slot: int = Field(ge=0)
    duration_slots: int = Field(ge=1)
    deadline_slot: int = Field(ge=1)
    avg_power_w: float = Field(gt=0)
    flexible: bool = True
    cpu_cores_reserved: float = Field(default=0.5, gt=0)
    memory_gb_reserved: float = Field(default=0.5, gt=0)


class SlotInput(BaseModel):
    slot: int = Field(ge=0)
    carbon_intensity_g_kwh: float = Field(ge=0)


class SCIRequest(BaseModel):
    workloads: List[WorkloadInput] = Field(min_length=1)
    slots: List[SlotInput] = Field(min_length=1)
    slot_hours: float = Field(default=5/60, gt=0, le=24)
    strategy: str = Field(default="greenops", pattern="^(baseline|greenops)$")


class SCIResult(BaseModel):
    job_id: str
    strategy: str
    sci_per_unit: float
    operational_gco2: float
    embodied_gco2: float
    total_gco2: float
    energy_kwh: float
    carbon_intensity_g_per_kwh: float
    duration_seconds: float
    functional_units: float
    breakdown: Dict


class SCIComparison(BaseModel):
    baseline_avg_sci: float
    greenops_avg_sci: float
    sci_reduction_percent: float
    baseline_carbon_g: float
    greenops_carbon_g: float
    carbon_reduction_percent: float
    baseline_sla_misses: int
    greenops_sla_misses: int
    per_job_results: List[SCIResult]


# ── API key verification ────────────────────────────────────────────────

API_KEYS = {
    "teacher-demo-key-2024": "teacher",
    "student-demo-key-2024": "student",
}


async def verify_api_key(x_api_key: Optional[str] = Header(None)):
    if x_api_key not in API_KEYS:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    return API_KEYS[x_api_key]


# ── Endpoints ───────────────────────────────────────────────────────────

@router.post("/calculate", response_model=SCIComparison)
async def calculate_sci(
    request: SCIRequest,
    user: str = Depends(verify_api_key),
):
    """
    Calculate ISO 21031 SCI for baseline vs GreenOps scheduling.
    Returns per-job SCI breakdown and aggregate comparison.
    """
    # Convert inputs
    slots = [Slot(s.slot, s.carbon_intensity_g_kwh) for s in request.slots]
    workloads = [
        Workload(
            w.workload_id, w.release_slot, w.duration_slots,
            w.deadline_slot, w.avg_power_w, w.flexible
        )
        for w in request.workloads
    ]

    slot_hours = request.slot_hours

    # Run both strategies
    baseline_results = schedule(workloads, slots, slot_hours, "baseline")
    greenops_results = schedule(workloads, slots, slot_hours, request.strategy)

    intensity_by_slot = {s.slot: s.carbon_intensity_g_kwh for s in slots}

    def results_to_executions(results, strategy_name):
        executions = []
        for r in results:
            if r["status"] != "SCHEDULED":
                continue
            wl = next(w for w in workloads if w.workload_id == r["workload_id"])
            start = r["start_slot"]
            finish = r["finish_slot"]
            scheduled_intensities = [intensity_by_slot.get(slot, 0)
                                     for slot in range(start, finish)]
            avg_intensity = (sum(scheduled_intensities) / len(scheduled_intensities)
                             if scheduled_intensities else 0)
            duration_seconds = wl.duration_slots * slot_hours * 3600
            executions.append(WorkloadExecution(
                job_id=f"{strategy_name}-{wl.workload_id}",
                functional_unit=FunctionalUnit.PER_JOB,
                functional_units_completed=1.0,
                energy_kwh=r["energy_kwh"],
                carbon_intensity_g_per_kwh=avg_intensity,
                duration_seconds=duration_seconds,
                cpu_cores_reserved=0.5,
                memory_gb_reserved=0.5,
                node_name="k3s-node-1",
                timestamp=time.time()
            ))
        return executions

    base_exec = results_to_executions(baseline_results, "baseline")
    green_exec = results_to_executions(greenops_results, request.strategy)

    base_sci = [_calc.calculate_sci(e) for e in base_exec]
    green_sci = [_calc.calculate_sci(e) for e in green_exec]

    # Aggregate
    base_avg = sum(s.sci_per_unit for s in base_sci) / max(1, len(base_sci))
    green_avg = sum(s.sci_per_unit for s in green_sci) / max(1, len(green_sci))
    sci_reduction = (base_avg - green_avg) / base_avg * 100 if base_avg > 0 else 0

    base_sum = summarize(baseline_results)
    green_sum = summarize(greenops_results)
    carbon_reduction = (
        (base_sum["carbon_g"] - green_sum["carbon_g"]) / base_sum["carbon_g"] * 100
        if base_sum["carbon_g"] > 0 else 0
    )

    # Per-job results
    per_job = []
    for sci, exec_data in zip(base_sci, base_exec):
        per_job.append(SCIResult(
            job_id=exec_data.job_id,
            strategy="baseline",
            sci_per_unit=sci.sci_per_unit,
            operational_gco2=sci.operational_gco2,
            embodied_gco2=sci.embodied_gco2,
            total_gco2=sci.total_gco2,
            energy_kwh=sci.breakdown["energy_kwh"],
            carbon_intensity_g_per_kwh=sci.breakdown["carbon_intensity_g_per_kwh"],
            duration_seconds=exec_data.duration_seconds,
            functional_units=exec_data.functional_units_completed,
            breakdown=sci.breakdown
        ))
    for sci, exec_data in zip(green_sci, green_exec):
        per_job.append(SCIResult(
            job_id=exec_data.job_id,
            strategy=request.strategy,
            sci_per_unit=sci.sci_per_unit,
            operational_gco2=sci.operational_gco2,
            embodied_gco2=sci.embodied_gco2,
            total_gco2=sci.total_gco2,
            energy_kwh=sci.breakdown["energy_kwh"],
            carbon_intensity_g_per_kwh=sci.breakdown["carbon_intensity_g_per_kwh"],
            duration_seconds=exec_data.duration_seconds,
            functional_units=exec_data.functional_units_completed,
            breakdown=sci.breakdown
        ))

    return SCIComparison(
        baseline_avg_sci=base_avg,
        greenops_avg_sci=green_avg,
        sci_reduction_percent=sci_reduction,
        baseline_carbon_g=base_sum["carbon_g"],
        greenops_carbon_g=green_sum["carbon_g"],
        carbon_reduction_percent=carbon_reduction,
        baseline_sla_misses=base_sum["sla_misses"],
        greenops_sla_misses=green_sum["sla_misses"],
        per_job_results=per_job
    )


@router.get("/forecast")
async def get_carbon_forecast(
    hours: int = 24,
    user: str = Depends(verify_api_key),
):
    """Get marginal carbon intensity forecast."""
    try:
        provider = CarbonForecastProvider()
        provider.use_marginal = True
        slots = provider.get_forecast_slots(hours=hours)
        return {
            "source": provider._last_source,
            "slots": slots,
            "hours": hours,
            "generated_at": datetime.now(timezone.utc).isoformat()
        }
    except Exception as exc:
        # Fallback to demo
        slots = demo_forecast_slots(hours=hours)
        return {
            "source": "DEMO (fallback - API unavailable)",
            "slots": slots,
            "hours": hours,
            "generated_at": datetime.now(timezone.utc).isoformat()
        }


@router.get("/forecast/summary")
async def get_forecast_summary(
    hours: int = 24,
    user: str = Depends(verify_api_key),
):
    """Get forecast summary for dashboard."""
    try:
        provider = CarbonForecastProvider()
        provider.use_marginal = True
        summary = provider.get_forecast_summary(hours=hours)
        return summary
    except Exception as exc:
        slots = demo_forecast_slots(hours=hours)
        intensities = [s["carbon_intensity_g_kwh"] for s in slots]
        renewables = [s["percent_renewable"] for s in slots]
        window = 6 * 60 // 5
        best_avg = min(
            sum(intensities[i:i+window]) / window
            for i in range(len(intensities) - window + 1)
        )
        return {
            "source": "DEMO (fallback)",
            "slots": slots,
            "avg_intensity": sum(intensities) / len(intensities),
            "min_intensity": min(intensities),
            "max_intensity": max(intensities),
            "avg_renewable": sum(renewables) / len(renewables),
            "best_window_intensity": best_avg,
            "best_window_time": slots[0]["timestamp"],
            "hours": hours,
        }


@router.get("/hardware")
async def get_hardware_spec(user: str = Depends(verify_api_key)):
    """Return the hardware spec used for SCI calculations."""
    return {
        "cpu_model": _hardware.cpu_model,
        "cpu_tdp_watts": _hardware.cpu_tdp_watts,
        "memory_gb": _hardware.memory_gb,
        "storage_gb": _hardware.storage_gb,
        "expected_lifespan_years": _hardware.expected_lifespan_years,
        "cpu_embodied_kgco2": _hardware.cpu_embodied_kgco2,
        "memory_embodied_kgco2_per_gb": _hardware.memory_embodied_kgco2_per_gb,
        "storage_embodied_kgco2_per_gb": _hardware.storage_embodied_kgco2_per_gb,
        "pue": _hardware.pue,
        "total_embodied_gco2": _calc.total_embodied_gco2,
    }


@router.get("/health")
async def sci_health():
    return {"status": "healthy", "service": "sci-calculator", "version": "2.0.0"}