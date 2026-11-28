"""Deterministic carbon-aware workload scheduling simulator.

Energy is an estimate from configured average power, not a hardware measurement.
Carbon intensity is supplied by the scenario input (gCO2e/kWh).
"""
import time
from dataclasses import dataclass, asdict
from typing import Iterable

from carbon_model.sci_calculator import (
    SCICalculator, WorkloadExecution, FunctionalUnit,
    DEFAULT_T3_MICRO_HARDWARE, create_sci_calculator
)

_sci_calc = create_sci_calculator()


@dataclass(frozen=True)
class Workload:
    workload_id: str
    release_slot: int
    duration_slots: int
    deadline_slot: int
    average_power_w: float
    flexible: bool = True

    def __post_init__(self):
        if not self.workload_id:
            raise ValueError("workload_id is required")
        if self.release_slot < 0 or self.duration_slots < 1:
            raise ValueError("release_slot must be >= 0 and duration_slots >= 1")
        if self.deadline_slot < self.release_slot + self.duration_slots:
            raise ValueError("deadline must allow at least one complete execution")
        if self.average_power_w <= 0:
            raise ValueError("average_power_w must be positive")


@dataclass(frozen=True)
class Slot:
    index: int
    carbon_intensity: float  # gCO2e/kWh

    def __post_init__(self):
        if self.index < 0 or self.carbon_intensity < 0:
            raise ValueError("slot index and carbon intensity must be non-negative")


def _energy_kwh(workload: Workload, slot_hours: float) -> float:
    return workload.average_power_w * workload.duration_slots * slot_hours / 1000.0


def schedule(workloads: Iterable[Workload], slots: Iterable[Slot], slot_hours: float = 1.0,
             strategy: str = "greenops") -> list[dict]:
    """Schedule workloads using earliest-feasible (baseline) or lowest-carbon slot.

    Workloads are considered by deadline then release time. A workload occupies
    consecutive slots. This first prototype assumes one abstract execution lane.
    """
    workloads, slots = list(workloads), sorted(slots, key=lambda x: x.index)
    if slot_hours <= 0:
        raise ValueError("slot_hours must be positive")
    if strategy not in {"baseline", "greenops"}:
        raise ValueError("strategy must be baseline or greenops")
    by_index = {s.index: s for s in slots}
    occupied: set[int] = set()
    results = []
    for w in sorted(workloads, key=lambda x: (x.deadline_slot, x.release_slot, x.workload_id)):
        candidates = []
        latest_start = w.deadline_slot - w.duration_slots
        for start in range(w.release_slot, latest_start + 1):
            span = range(start, start + w.duration_slots)
            if all(i in by_index and i not in occupied for i in span):
                intensity = sum(by_index[i].carbon_intensity for i in span) / w.duration_slots
                candidates.append((start, intensity))
        if not candidates:
            results.append({"workload_id": w.workload_id, "status": "SLA_MISS",
                            "start_slot": None, "finish_slot": None, "energy_kwh": 0.0,
                            "carbon_g": 0.0, "avg_intensity_g_kwh": None,
                            "sci_g_per_job": None, "operational_gco2": None,
                            "embodied_gco2": None})
            continue
        chosen = min(candidates, key=(lambda x: (x[0], x[1])) if strategy == "baseline"
                     else (lambda x: (x[1], x[0]))) if w.flexible or strategy == "baseline" else candidates[0]
        start, intensity = chosen
        for i in range(start, start + w.duration_slots):
            occupied.add(i)
        energy = _energy_kwh(w, slot_hours)

        _execution = WorkloadExecution(
            job_id=w.workload_id,
            functional_unit=FunctionalUnit.PER_JOB,
            functional_units_completed=1.0,
            energy_kwh=energy,
            carbon_intensity_g_per_kwh=intensity,
            duration_seconds=w.duration_slots * slot_hours * 3600,
            cpu_cores_reserved=0.5,
            memory_gb_reserved=0.5,
            node_name="k3s-node-1",
            timestamp=time.time()
        )
        _sci_result = _sci_calc.calculate_sci(_execution)

        results.append({"workload_id": w.workload_id, "status": "SCHEDULED",
                        "start_slot": start, "finish_slot": start + w.duration_slots,
                        "energy_kwh": round(energy, 6),
                        "carbon_g": round(energy * intensity, 6),
                        "avg_intensity_g_kwh": round(intensity, 3),
                        "sci_g_per_job": round(_sci_result.sci_per_unit, 4),
                        "operational_gco2": round(_sci_result.operational_gco2, 4),
                        "embodied_gco2": round(_sci_result.embodied_gco2, 4)})
    return results


def summarize(rows: list[dict]) -> dict:
    scheduled = [r for r in rows if r["status"] == "SCHEDULED"]
    return {"workloads": len(rows), "scheduled": len(scheduled),
            "sla_misses": len(rows) - len(scheduled),
            "energy_kwh": round(sum(r["energy_kwh"] for r in scheduled), 6),
            "carbon_g": round(sum(r["carbon_g"] for r in scheduled), 6)}


def reduction_percent(baseline: float, optimized: float) -> float | None:
    if baseline <= 0:
        return None
    return round((baseline - optimized) / baseline * 100.0, 2)
