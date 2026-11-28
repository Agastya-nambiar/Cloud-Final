import csv
import json
import time
import subprocess
from pathlib import Path

from greenops_scheduler.engine import (
    Slot, Workload, schedule, summarize, reduction_percent
)

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "experiments" / "results"
RESULTS.mkdir(parents=True, exist_ok=True)

with open(ROOT / "scenarios/workloads.csv") as f:
    workloads = [
        Workload(
            r["workload_id"],
            int(r["release_slot"]),
            int(r["duration_slots"]),
            int(r["deadline_slot"]),
            float(r["average_power_w"]),
            r["flexible"].lower() == "true"
        )
        for r in csv.DictReader(f)
    ]

with open(ROOT / "scenarios/carbon_forecast.csv") as f:
    slots = [
        Slot(int(r["slot"]), float(r["carbon_intensity_g_kwh"]))
        for r in csv.DictReader(f)
    ]

slot_hours = 1.0
all_rows = []
summary = {
    "commit": subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True
    ).strip(),
    "workload_file": "phase2/scenarios/workloads.csv",
    "carbon_file": "phase2/scenarios/carbon_forecast.csv",
    "slot_hours": slot_hours,
    "input_type": "synthetic demonstration data",
    "strategies": {}
}

for strategy in ("baseline", "greenops"):
    start = time.perf_counter()
    rows = schedule(workloads, slots, slot_hours, strategy)
    runtime_ms = (time.perf_counter() - start) * 1000
    metrics = summarize(rows)

    waiting = [
        r["start_slot"] - w.release_slot
        for r in rows if r["status"] == "SCHEDULED"
        for w in workloads if w.workload_id == r["workload_id"]
    ]

    metrics["runtime_ms"] = round(runtime_ms, 4)
    metrics["average_wait_slots"] = (
        round(sum(waiting) / len(waiting), 3) if waiting else None
    )
    summary["strategies"][strategy] = metrics

    for row in rows:
        all_rows.append({"strategy": strategy, **row})

base = summary["strategies"]["baseline"]
green = summary["strategies"]["greenops"]

summary["emissions_reduction_percent"] = reduction_percent(
    base["carbon_g"], green["carbon_g"]
)

with open(RESULTS / "workload_results.csv", "w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=all_rows[0].keys())
    writer.writeheader()
    writer.writerows(all_rows)

with open(RESULTS / "summary.json", "w") as f:
    json.dump(summary, f, indent=2)

print(json.dumps(summary, indent=2))
print("\nSaved:")
print(RESULTS / "workload_results.csv")
print(RESULTS / "summary.json")
