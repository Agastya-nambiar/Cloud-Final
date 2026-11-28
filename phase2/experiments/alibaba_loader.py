"""Alibaba Cluster Trace 2018 Loader for GreenOps."""
import pandas as pd
import numpy as np
from pathlib import Path
from dataclasses import dataclass
from typing import List


@dataclass
class AlibabaWorkload:
    workload_id: str
    release_slot: int
    duration_slots: int
    deadline_slot: int
    avg_power_w: float
    flexible: bool
    cpu_cores: float
    memory_gb: float


def load_alibaba_tasks(trace_dir: str, sample_size: int = 500,
                       slot_minutes: int = 5) -> List[AlibabaWorkload]:
    """Load Alibaba batch tasks and convert to GreenOps workloads."""
    trace_path = Path(trace_dir)
    df = pd.read_csv(trace_path / "batch_task.csv")
    df = df[df["status"] == "Terminated"].copy()

    if len(df) > sample_size:
        df = df.sample(n=sample_size, random_state=42)

    min_time = df["start_time"].min()
    workloads = []

    for _, row in df.iterrows():
        release_slot = int((row["start_time"] - min_time) / (slot_minutes * 60 * 1e6))
        duration_us = row["end_time"] - row["start_time"]
        duration_slots = max(1, int(duration_us / (slot_minutes * 60 * 1e6)))

        flexible = np.random.random() > 0.3
        slack_factor = 2.0 if flexible else 1.2
        deadline_slot = release_slot + int(duration_slots * slack_factor)

        cpu_cores = row["plan_cpu"] / 100.0
        memory_gb = row["plan_mem"] / 1024.0
        avg_power_w = 5.0 + 15.0 * cpu_cores

        workloads.append(AlibabaWorkload(
            workload_id=f"alibaba_{int(row['task_id'])}",
            release_slot=release_slot,
            duration_slots=duration_slots,
            deadline_slot=deadline_slot,
            avg_power_w=avg_power_w,
            flexible=flexible,
            cpu_cores=cpu_cores,
            memory_gb=memory_gb
        ))

    return workloads


def convert_to_engine_workloads(alibaba_workloads: List[AlibabaWorkload]):
    from greenops_scheduler.engine import Workload
    return [
        Workload(wl.workload_id, wl.release_slot, wl.duration_slots,
                 wl.deadline_slot, wl.avg_power_w, wl.flexible)
        for wl in alibaba_workloads
    ]


if __name__ == "__main__":
    workloads = load_alibaba_tasks("datasets/alibaba", sample_size=200)
    print(f"Loaded {len(workloads)} workloads from Alibaba trace")
    print(f"Flexible: {sum(1 for w in workloads if w.flexible)}")
    print(f"Inflexible: {sum(1 for w in workloads if not w.flexible)}")