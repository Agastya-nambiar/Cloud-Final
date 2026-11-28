#!/usr/bin/env python3
"""Run SCI experiment on Alibaba trace data."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenops_scheduler.engine import Slot, Workload, schedule, summarize
from carbon_model.sci_calculator import (
    SCICalculator, WorkloadExecution, FunctionalUnit,
    DEFAULT_T3_MICRO_HARDWARE, create_sci_calculator
)
from data_sources.watttime_forecast import demo_forecast_slots
from experiments.alibaba_loader import load_alibaba_tasks, convert_to_engine_workloads


def main():
    alibaba_wls = load_alibaba_tasks("datasets/alibaba", sample_size=200, slot_minutes=5)
    workloads = convert_to_engine_workloads(alibaba_wls)

    forecast_slots = demo_forecast_slots(hours=48)
    slots = [Slot(s["slot"], s["carbon_intensity_g_kwh"]) for s in forecast_slots]

    slot_hours = 5 / 60
    baseline_results = schedule(workloads, slots, slot_hours, "baseline")
    greenops_results = schedule(workloads, slots, slot_hours, "greenops")

    calc = create_sci_calculator()
    intensity_by_slot = {s["slot"]: s["carbon_intensity_g_kwh"] for s in forecast_slots}

    def to_sci(results, strategy_name):
        out = []
        for r in results:
            if r["status"] != "SCHEDULED":
                continue
            wl = next(w for w in workloads if w.workload_id == r["workload_id"])
            start = r["start_slot"]
            finish = r["finish_slot"]
            intensities = [intensity_by_slot.get(s, 0) for s in range(start, finish)]
            avg_intensity = sum(intensities) / len(intensities) if intensities else 0
            duration_seconds = wl.duration_slots * slot_hours * 3600
            out.append(WorkloadExecution(
                job_id=f"{strategy_name}-{wl.workload_id}",
                functional_unit=FunctionalUnit.PER_JOB,
                functional_units_completed=1.0,
                energy_kwh=r["energy_kwh"],
                carbon_intensity_g_per_kwh=avg_intensity,
                duration_seconds=duration_seconds,
                cpu_cores_reserved=0.5,
                memory_gb_reserved=0.5,
                node_name="k3s-node-1",
                timestamp=0
            ))
        return [calc.calculate_sci(e) for e in out]

    base_sci = to_sci(baseline_results, "baseline")
    green_sci = to_sci(greenops_results, "greenops")

    base_sum = summarize(baseline_results)
    green_sum = summarize(greenops_results)

    base_avg = sum(s.sci_per_unit for s in base_sci) / max(1, len(base_sci))
    green_avg = sum(s.sci_per_unit for s in green_sci) / max(1, len(green_sci))

    print(f"\nWorkloads: {len(workloads)}")
    print(f"Baseline:  {base_sum['scheduled']}/{base_sum['workloads']} scheduled, {base_sum['sla_misses']} SLA misses")
    print(f"GreenOps:  {green_sum['scheduled']}/{green_sum['workloads']} scheduled, {green_sum['sla_misses']} SLA misses")
    print(f"Baseline Carbon:  {base_sum['carbon_g']:.2f} gCO2eq")
    print(f"GreenOps Carbon:  {green_sum['carbon_g']:.2f} gCO2eq")
    print(f"Carbon Reduction: {(base_sum['carbon_g'] - green_sum['carbon_g']) / base_sum['carbon_g'] * 100:.1f}%")
    print(f"Baseline SCI:     {base_avg:.2f} gCO2eq/job")
    print(f"GreenOps SCI:     {green_avg:.2f} gCO2eq/job")
    print(f"SCI Reduction:    {(base_avg - green_avg) / base_avg * 100:.1f}%")


if __name__ == "__main__":
    main()