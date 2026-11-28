#!/usr/bin/env python3
"""
SCI-Compliant Experiment Runner
Compares Baseline vs GreenOps using ISO 21031 SCI with real marginal carbon forecast.
"""
import sys
import random
import numpy as np
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenops_scheduler.engine import Slot, Workload, schedule, summarize
from carbon_model.sci_calculator import (
    SCICalculator, WorkloadExecution, FunctionalUnit, 
    DEFAULT_T3_MICRO_HARDWARE, create_sci_calculator
)
from data_sources.watttime_forecast import CarbonForecastProvider, demo_forecast_slots


def create_realistic_scenario(use_demo=True):
    """Create a realistic workload scenario based on typical batch jobs."""
    if use_demo:
        # Use demo forecast (replace with real WattTime when credentials available)
        forecast_slots = demo_forecast_slots(hours=24)
        provider = None
    else:
        # Use real API (requires WATTTIME_USERNAME/PASSWORD)
        provider = CarbonForecastProvider()
        forecast_slots = provider.get_forecast_slots(hours=24)
    
    # Convert to engine Slots
    slots = [Slot(s["slot"], s["carbon_intensity_g_kwh"]) for s in forecast_slots]
    
    # Realistic workloads (based on Alibaba trace patterns)
    workloads = [
        Workload("etl-daily", 0, 4, 24, 120, True),      # 4 slots, flexible, 120W
        Workload("ml-training", 2, 6, 36, 200, True),    # 6 slots, flexible, 200W
        Workload("report-gen", 0, 2, 12, 80, False),     # 2 slots, INFLEXIBLE, 80W
        Workload("backup", 20, 3, 48, 60, True),         # 3 slots, flexible, 60W
        Workload("data-sync", 6, 2, 18, 90, True),       # 2 slots, flexible, 90W
        Workload("cleanup", 1, 1, 10, 50, False),        # 1 slot, INFLEXIBLE, 50W
    ]
    
    return workloads, slots, forecast_slots, provider


def run_sci_comparison(workloads, slots, forecast_slots, slot_hours=5/60):
    """Run both strategies and calculate SCI for each scheduled job."""
    
    # Run baseline and greenops scheduling
    baseline_results = schedule(workloads, slots, slot_hours, "baseline")
    greenops_results = schedule(workloads, slots, slot_hours, "greenops")
    
    # Create SCI calculator
    calc = create_sci_calculator()
    
    # Map forecast slots for intensity lookup
    intensity_by_slot = {s["slot"]: s["carbon_intensity_g_kwh"] for s in forecast_slots}
    
    def results_to_executions(results, strategy_name):
        """Convert scheduler results to WorkloadExecution for SCI calculation."""
        executions = []
        for r in results:
            if r["status"] != "SCHEDULED":
                continue
            
            # Find the workload spec
            wl = next(w for w in workloads if w.workload_id == r["workload_id"])
            
            # Get actual intensity for the scheduled slots
            start = r["start_slot"]
            finish = r["finish_slot"]
            scheduled_intensities = [intensity_by_slot.get(s, 0) for s in range(start, finish)]
            avg_intensity = sum(scheduled_intensities) / len(scheduled_intensities) if scheduled_intensities else 0
            
            # Energy from scheduler (already calculated)
            energy_kwh = r["energy_kwh"]
            
            # Duration in seconds
            duration_seconds = wl.duration_slots * slot_hours * 3600
            
            executions.append(WorkloadExecution(
                job_id=f"{strategy_name}-{wl.workload_id}",
                functional_unit=FunctionalUnit.PER_JOB,
                functional_units_completed=1.0,
                energy_kwh=energy_kwh,
                carbon_intensity_g_per_kwh=avg_intensity,
                duration_seconds=duration_seconds,
                cpu_cores_reserved=0.5,  # Assume 0.5 vCPU reserved
                memory_gb_reserved=0.5,  # Assume 0.5 GB reserved
                node_name="ip-172-31-32-41",
                timestamp=datetime.now(timezone.utc).timestamp()
            ))
        return executions
    
    baseline_executions = results_to_executions(baseline_results, "baseline")
    greenops_executions = results_to_executions(greenops_results, "greenops")
    
    # Calculate SCI for each
    baseline_sci = [calc.calculate_sci(e) for e in baseline_executions]
    greenops_sci = [calc.calculate_sci(e) for e in greenops_executions]
    
    return {
        "baseline_results": baseline_results,
        "greenops_results": greenops_results,
        "baseline_sci": baseline_sci,
        "greenops_sci": greenops_sci,
        "baseline_executions": baseline_executions,
        "greenops_executions": greenops_executions,
    }


def print_sci_results(results):
    """Print formatted SCI comparison."""
    base_sci = results["baseline_sci"]
    green_sci = results["greenops_sci"]
    base_exec = results["baseline_executions"]
    green_exec = results["greenops_executions"]
    
    print("\n" + "=" * 80)
    print("ISO 21031 SCI COMPARISON: BASELINE vs GREENOPS")
    print("=" * 80)
    
    print(f"\n{'Job ID':<25} {'Strategy':<10} {'Energy(kWh)':>12} {'Intensity':>10} {'Oper(g)':>10} {'Embod(g)':>10} {'SCI(g/job)':>12}")
    print("-" * 90)
    
    # Print baseline jobs
    for sci, exec_data in zip(base_sci, base_exec):
        print(f"{exec_data.job_id:<25} {'baseline':<10} {sci.breakdown['energy_kwh']:>12.6f} "
              f"{sci.breakdown['carbon_intensity_g_per_kwh']:>10.1f} "
              f"{sci.operational_gco2:>10.2f} {sci.embodied_gco2:>10.2f} {sci.sci_per_unit:>12.2f}")
    
    # Print greenops jobs
    for sci, exec_data in zip(green_sci, green_exec):
        print(f"{exec_data.job_id:<25} {'greenops':<10} {sci.breakdown['energy_kwh']:>12.6f} "
              f"{sci.breakdown['carbon_intensity_g_per_kwh']:>10.1f} "
              f"{sci.operational_gco2:>10.2f} {sci.embodied_gco2:>10.2f} {sci.sci_per_unit:>12.2f}")
    
    # Aggregate comparison
    if base_sci and green_sci:
        base_avg = np.mean([s.sci_per_unit for s in base_sci])
        green_avg = np.mean([s.sci_per_unit for s in green_sci])
        reduction = (base_avg - green_avg) / base_avg * 100 if base_avg > 0 else 0
        
        base_op = np.mean([s.operational_gco2 for s in base_sci])
        green_op = np.mean([s.operational_gco2 for s in green_sci])
        op_reduction = (base_op - green_op) / base_op * 100 if base_op > 0 else 0
        
        print(f"\n{'=' * 80}")
        print(f"AGGREGATE SCI METRICS")
        print(f"{'=' * 80}")
        print(f"Baseline SCI (avg):     {base_avg:>10.2f} gCO2eq/job")
        print(f"GreenOps SCI (avg):     {green_avg:>10.2f} gCO2eq/job")
        print(f"SCI Reduction:          {reduction:>10.1f}%")
        print(f"")
        print(f"Baseline Operational:   {base_op:>10.2f} gCO2eq/job")
        print(f"GreenOps Operational:   {green_op:>10.2f} gCO2eq/job")
        print(f"Operational Reduction:  {op_reduction:>10.1f}%")
        
        # Scheduler summary
        base_sum = summarize(results["baseline_results"])
        green_sum = summarize(results["greenops_results"])
        print(f"\nSCHEDULER SUMMARY")
        print(f"{'=' * 80}")
        print(f"Baseline:  {base_sum['scheduled']}/{base_sum['workloads']} scheduled, "
              f"{base_sum['sla_misses']} SLA misses, {base_sum['carbon_g']:.2f} gCO2")
        print(f"GreenOps:  {green_sum['scheduled']}/{green_sum['workloads']} scheduled, "
              f"{green_sum['sla_misses']} SLA misses, {green_sum['carbon_g']:.2f} gCO2")


def run_statistical_experiment(n_runs=30):
    """Run experiment with multiple random seeds for statistical rigor."""
    print(f"\nRunning {n_runs} statistical trials...")
    
    base_sci_values = []
    green_sci_values = []
    base_op_values = []
    green_op_values = []
    base_sla = []
    green_sla = []
    
    for seed in range(n_runs):
        random.seed(seed)
        np.random.seed(seed)
        
        workloads, slots, forecast_slots, _ = create_realistic_scenario(use_demo=True)
        results = run_sci_comparison(workloads, slots, forecast_slots)
        
        base_sci = results["baseline_sci"]
        green_sci = results["greenops_sci"]
        
        if base_sci:
            base_sci_values.append(np.mean([s.sci_per_unit for s in base_sci]))
            base_op_values.append(np.mean([s.operational_gco2 for s in base_sci]))
        if green_sci:
            green_sci_values.append(np.mean([s.sci_per_unit for s in green_sci]))
            green_op_values.append(np.mean([s.operational_gco2 for s in green_sci]))
        
        base_sum = summarize(results["baseline_results"])
        green_sum = summarize(results["greenops_results"])
        base_sla.append(base_sum['sla_misses'])
        green_sla.append(green_sum['sla_misses'])
    
    # Statistics
    from scipy import stats
    
    print(f"\n{'=' * 80}")
    print(f"STATISTICAL RESULTS (n={n_runs})")
    print(f"{'=' * 80}")
    
    for name, base_vals, green_vals in [
        ("SCI (gCO2eq/job)", base_sci_values, green_sci_values),
        ("Operational (gCO2eq/job)", base_op_values, green_op_values),
    ]:
        if base_vals and green_vals:
            base_mean = np.mean(base_vals)
            green_mean = np.mean(green_vals)
            base_std = np.std(base_vals, ddof=1)
            green_std = np.std(green_vals, ddof=1)
            
            # Paired t-test (same workloads, different scheduling)
            t_stat, p_val = stats.ttest_rel(base_vals, green_vals)
            reduction = (base_mean - green_mean) / base_mean * 100
            
            print(f"\n{name}:")
            print(f"  Baseline:  {base_mean:.2f} ± {base_std:.2f}")
            print(f"  GreenOps:  {green_mean:.2f} ± {green_std:.2f}")
            print(f"  Reduction: {reduction:.1f}%")
            print(f"  p-value:   {p_val:.6f} {'***' if p_val < 0.001 else '**' if p_val < 0.01 else '*' if p_val < 0.05 else 'ns'}")
            print(f"  95% CI:    [{reduction - 1.96*base_std/np.sqrt(n_runs):.1f}%, {reduction + 1.96*base_std/np.sqrt(n_runs):.1f}%]")
    
    # SLA misses
    print(f"\nSLA Misses:")
    print(f"  Baseline:  {np.mean(base_sla):.2f} ± {np.std(base_sla, ddof=1):.2f} (total: {sum(base_sla)})")
    print(f"  GreenOps:  {np.mean(green_sla):.2f} ± {np.std(green_sla, ddof=1):.2f} (total: {sum(green_sla)})")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run SCI-compliant GreenOps experiment")
    parser.add_argument("--statistical", action="store_true", help="Run 30-seed statistical experiment")
    parser.add_argument("--seeds", type=int, default=30, help="Number of seeds for statistical run")
    parser.add_argument("--single", action="store_true", help="Run single detailed experiment")
    args = parser.parse_args()
    
    if args.statistical:
        run_statistical_experiment(args.seeds)
    else:
        # Single run with detailed output
        workloads, slots, forecast_slots, provider = create_realistic_scenario(use_demo=True)
        
        source = provider._last_source if provider else "DEMO (synthetic realistic pattern)"
        print("Forecast source:", source)
        print(f"Slots: {len(slots)} (5-min resolution, 24 hours)")
        print(f"Workloads: {len(workloads)}")
        
        results = run_sci_comparison(workloads, slots, forecast_slots)
        print_sci_results(results)