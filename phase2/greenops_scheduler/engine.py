"""Deterministic carbon-aware workload scheduling simulator.

Energy is an estimate from configured average power, not a hardware measurement.
Carbon intensity is supplied by the scenario input (gCO2e/kWh).
"""
import time
from dataclasses import dataclass, asdict
from typing import Iterable

from carbon_model.sci_calculator import (
    SCICalculator, WorkloadExecution, FunctionalUnit,
    DEFAULT_T3_SMALL_HARDWARE, create_sci_calculator
)

_sci_calc = create_sci_calculator()


# Regional carbon intensity map (gCO2e/kWh) - Australia
REGION_CARBON_MAP = {
    "AU-NSW": 200,   # New South Wales
    "AU-VIC": 350,   # Victoria
    "AU-QLD": 450,   # Queensland
    "AU-SA": 150,    # South Australia (wind/solar rich)
    "AU-TAS": 100,   # Tasmania (hydro - cleanest)
    "AU-WA": 400,    # Western Australia
    "AU-NT": 450,    # Northern Territory
}


def get_region_multiplier(region: str) -> float:
    """Return carbon multiplier for a region relative to NSW baseline."""
    base = REGION_CARBON_MAP.get("AU-NSW", 200)
    return REGION_CARBON_MAP.get(region, base) / base


@dataclass(frozen=True)
class Workload:
    workload_id: str
    release_slot: int
    duration_slots: int
    deadline_slot: int
    average_power_w: float
    flexible: bool = True
    region: str = "AU-NSW"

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


def _carbon_with_region(intensity: float, region: str) -> float:
    """Apply regional carbon intensity multiplier."""
    return intensity * get_region_multiplier(region)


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
                # Apply region carbon multiplier for flexible workloads
                if w.flexible:
                    intensity = _carbon_with_region(intensity, w.region)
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


def schedule_multi_region(workloads: Iterable[Workload],
                          region_slots: dict[str, list[Slot]],
                          slot_hours: float = 1.0,
                          strategy: str = "greenops") -> list[dict]:
    """Multi-region scheduling.

    Flexible workloads can be placed in ANY region - the scheduler picks the
    region+slot combination with the lowest carbon intensity. Inflexible workloads
    stay in their home region.

    Args:
        workloads: List of Workload objects (with region field set)
        region_slots: Dict mapping region name to list of Slot objects
        slot_hours: Duration of each slot in hours
        strategy: "baseline" or "greenops"

    Returns:
        List of schedule result dicts with region info included.
    """
    workloads = list(workloads)

    # Separate flexible and inflexible workloads
    flexible = [w for w in workloads if w.flexible]
    inflexible = [w for w in workloads if not w.flexible]

    all_results = []

    # Track occupied slots per region
    occupied_by_region: dict[str, set[int]] = {
        region: set() for region in region_slots
    }

    # Step 1: Schedule inflexible workloads in their home regions first
    for region_name, region_slots_list in region_slots.items():
        region_workloads = [
            w for w in inflexible if w.region == region_name
        ]
        if not region_workloads:
            continue

        # Sort by deadline then release
        region_workloads_sorted = sorted(
            region_workloads,
            key=lambda x: (x.deadline_slot, x.release_slot, x.workload_id)
        )

        by_index = {s.index: s for s in region_slots_list}

        for w in region_workloads_sorted:
            candidates = []
            latest_start = w.deadline_slot - w.duration_slots
            for start in range(w.release_slot, latest_start + 1):
                span = range(start, start + w.duration_slots)
                if all(i in by_index and i not in occupied_by_region[region_name]
                       for i in span):
                    intensity = sum(by_index[i].carbon_intensity for i in span) / w.duration_slots
                    candidates.append((start, intensity))

            if not candidates:
                all_results.append({
                    "workload_id": w.workload_id,
                    "status": "SLA_MISS",
                    "start_slot": None,
                    "finish_slot": None,
                    "energy_kwh": 0.0,
                    "carbon_g": 0.0,
                    "avg_intensity_g_kwh": None,
                    "region": region_name,
                })
                continue

            chosen = min(candidates,
                         key=(lambda x: (x[0], x[1])) if strategy == "baseline"
                         else (lambda x: (x[1], x[0])))
            start, intensity = chosen
            for i in range(start, start + w.duration_slots):
                occupied_by_region[region_name].add(i)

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
                node_name=f"k3s-node-{region_name}",
                timestamp=time.time()
            )
            _sci_result = _sci_calc.calculate_sci(_execution)

            all_results.append({
                "workload_id": w.workload_id,
                "status": "SCHEDULED",
                "start_slot": start,
                "finish_slot": start + w.duration_slots,
                "energy_kwh": round(energy, 6),
                "carbon_g": round(energy * intensity, 6),
                "avg_intensity_g_kwh": round(intensity, 3),
                "sci_g_per_job": round(_sci_result.sci_per_unit, 4),
                "operational_gco2": round(_sci_result.operational_gco2, 4),
                "embodied_gco2": round(_sci_result.embodied_gco2, 4),
                "region": region_name,
            })

    # Step 2: Schedule flexible workloads - they can go to ANY region
    # Sort flexible workloads by deadline then release
    flexible_sorted = sorted(
        flexible,
        key=lambda x: (x.deadline_slot, x.release_slot, x.workload_id)
    )

    for w in flexible_sorted:
        best_candidate = None  # (start, intensity, region)

        for region_name, region_slots_list in region_slots.items():
            by_index = {s.index: s for s in region_slots_list}
            latest_start = w.deadline_slot - w.duration_slots
            for start in range(w.release_slot, latest_start + 1):
                span = range(start, start + w.duration_slots)
                if all(i in by_index and i not in occupied_by_region[region_name]
                       for i in span):
                    intensity = sum(by_index[i].carbon_intensity for i in span) / w.duration_slots
                    intensity = _carbon_with_region(intensity, w.region)
                    candidates_local = (start, intensity, region_name)
                    if best_candidate is None or intensity < best_candidate[1]:
                        best_candidate = candidates_local

        if best_candidate is None:
            all_results.append({
                "workload_id": w.workload_id,
                "status": "SLA_MISS",
                "start_slot": None,
                "finish_slot": None,
                "energy_kwh": 0.0,
                "carbon_g": 0.0,
                "avg_intensity_g_kwh": None,
                "region": w.region,
            })
            continue

        start, intensity, chosen_region = best_candidate
        region_slots_list = region_slots[chosen_region]
        by_index = {s.index: s for s in region_slots_list}
        for i in range(start, start + w.duration_slots):
            occupied_by_region[chosen_region].add(i)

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
            node_name=f"k3s-node-{chosen_region}",
            timestamp=time.time()
        )
        _sci_result = _sci_calc.calculate_sci(_execution)

        all_results.append({
            "workload_id": w.workload_id,
            "status": "SCHEDULED",
            "start_slot": start,
            "finish_slot": start + w.duration_slots,
            "energy_kwh": round(energy, 6),
            "carbon_g": round(energy * intensity, 6),
            "avg_intensity_g_kwh": round(intensity, 3),
            "sci_g_per_job": round(_sci_result.sci_per_unit, 4),
            "operational_gco2": round(_sci_result.operational_gco2, 4),
            "embodied_gco2": round(_sci_result.embodied_gco2, 4),
            "region": chosen_region,
        })

    return all_results
