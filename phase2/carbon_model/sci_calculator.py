"""ISO 21031:2024 Software Carbon Intensity Calculator for GreenOps."""
from dataclasses import dataclass, field
from typing import Optional, Dict
from enum import Enum
import math


class FunctionalUnit(Enum):
    PER_JOB = "job"
    PER_API_REQUEST = "request"
    PER_GB_PROCESSED = "gb"
    PER_ML_TRAINING_RUN = "ml_run"
    PER_TRANSACTION = "transaction"
    PER_ACTIVE_USER = "active_user"


@dataclass
class HardwareSpec:
    """Hardware embodiment data (from LCA or estimates)."""
    cpu_model: str
    cpu_tdp_watts: float
    memory_gb: float
    storage_gb: float
    gpu_model: Optional[str] = None
    expected_lifespan_years: float = 4.0
    # Embodied carbon estimates (kgCO2eq) - from manufacturer LCA or Boavizta
    cpu_embodied_kgco2: float = 150.0
    memory_embodied_kgco2_per_gb: float = 8.0
    storage_embodied_kgco2_per_gb: float = 0.02
    gpu_embodied_kgco2: float = 0.0
    # PUE for datacenter overhead
    pue: float = 1.2


@dataclass
class WorkloadExecution:
    """Actual measured execution data."""
    job_id: str
    functional_unit: FunctionalUnit
    functional_units_completed: float  # e.g., 1 job, 1000 requests, 5 GB
    energy_kwh: float                  # MEASURED from Kepler (Joules / 3.6M)
    carbon_intensity_g_per_kwh: float  # Carbon intensity from Electricity Maps v5 or Open Electricity
    duration_seconds: float
    cpu_cores_reserved: float
    memory_gb_reserved: float
    node_name: str
    timestamp: float


@dataclass
class SCIResult:
    operational_gco2: float
    embodied_gco2: float
    total_gco2: float
    sci_per_unit: float              # gCO2eq per functional unit
    functional_unit: FunctionalUnit
    breakdown: Dict[str, float]


class SCICalculator:
    """
    SCI = ((E × I) + M) / R
    
    Where:
    - E = Energy consumed (kWh) - MEASURED via Kepler
    - I = Carbon intensity (gCO2eq/kWh) - from Electricity Maps v5 or Open Electricity
    - M = Embodied emissions allocated to this workload (gCO2eq)
    - R = Functional units completed
    """
    
    def __init__(self, hardware: HardwareSpec):
        self.hardware = hardware
        self.total_embodied_gco2 = self._calculate_total_embodied()
    
    def _calculate_total_embodied(self) -> float:
        """Total embodied carbon of the node (gCO2eq)."""
        total = (
            self.hardware.cpu_embodied_kgco2 * 1000 +  # kg to g
            self.hardware.memory_gb * self.hardware.memory_embodied_kgco2_per_gb * 1000 +
            self.hardware.storage_gb * self.hardware.storage_embodied_kgco2_per_gb * 1000 +
            self.hardware.gpu_embodied_kgco2 * 1000
        )
        return total
    
    def calculate_sci(self, execution: WorkloadExecution) -> SCIResult:
        """Calculate SCI for a single workload execution."""
        
        # Operational: E × I (with PUE)
        energy_with_pue = execution.energy_kwh * self.hardware.pue
        operational_gco2 = energy_with_pue * execution.carbon_intensity_g_per_kwh
        
        # Embodied: M = TE × TS × RS
        # Time-share: duration / lifespan
        lifespan_seconds = self.hardware.expected_lifespan_years * 365.25 * 24 * 3600
        time_share = execution.duration_seconds / lifespan_seconds
        
        # Resource-share: reserved / total (CPU-based for compute workloads)
        # Assume node has 2 vCPU (t3.small)
        total_vcpu = 2.0
        resource_share = execution.cpu_cores_reserved / total_vcpu
        
        embodied_gco2 = self.total_embodied_gco2 * time_share * resource_share
        
        # Total
        total_gco2 = operational_gco2 + embodied_gco2
        
        # SCI per functional unit
        if execution.functional_units_completed > 0:
            sci_per_unit = total_gco2 / execution.functional_units_completed
        else:
            sci_per_unit = float('inf')
        
        return SCIResult(
            operational_gco2=operational_gco2,
            embodied_gco2=embodied_gco2,
            total_gco2=total_gco2,
            sci_per_unit=sci_per_unit,
            functional_unit=execution.functional_unit,
            breakdown={
                "energy_kwh": execution.energy_kwh,
                "energy_with_pue_kwh": energy_with_pue,
                "carbon_intensity_g_per_kwh": execution.carbon_intensity_g_per_kwh,
                "operational_gco2": operational_gco2,
                "embodied_gco2": embodied_gco2,
                "time_share": time_share,
                "resource_share": resource_share,
                "functional_units": execution.functional_units_completed,
                "pue": self.hardware.pue,
            }
        )
    
    def compare_baseline_vs_greenops(self, 
                                      baseline: WorkloadExecution,
                                      greenops: WorkloadExecution) -> Dict:
        """Compare SCI between baseline and GreenOps scheduling."""
        base_sci = self.calculate_sci(baseline)
        green_sci = self.calculate_sci(greenops)
        
        reduction_pct = 0
        if base_sci.sci_per_unit > 0:
            reduction_pct = (base_sci.sci_per_unit - green_sci.sci_per_unit) / base_sci.sci_per_unit * 100
        
        return {
            "baseline_sci_g_per_unit": base_sci.sci_per_unit,
            "greenops_sci_g_per_unit": green_sci.sci_per_unit,
            "reduction_percent": reduction_pct,
            "baseline_breakdown": base_sci.breakdown,
            "greenops_breakdown": green_sci.breakdown,
            "operational_reduction_pct": (
                (base_sci.operational_gco2 - green_sci.operational_gco2) / base_sci.operational_gco2 * 100
                if base_sci.operational_gco2 > 0 else 0
            ),
            "embodied_change_pct": (
                (green_sci.embodied_gco2 - base_sci.embodied_gco2) / base_sci.embodied_gco2 * 100
                if base_sci.embodied_gco2 > 0 else 0
            ),
        }


# Default hardware spec for t3.small host
DEFAULT_T3_MICRO_HARDWARE = HardwareSpec(
    cpu_model="Intel Xeon (t3.small host)",
    cpu_tdp_watts=15.0,  # t3.small burst
    memory_gb=1.0,
    storage_gb=16.0,
    expected_lifespan_years=4.0,
    cpu_embodied_kgco2=150.0,  # Typical server CPU
    memory_embodied_kgco2_per_gb=8.0,
    storage_embodied_kgco2_per_gb=0.02,
    pue=1.15,  # AWS claimed average
)


def create_sci_calculator(hardware: HardwareSpec = None) -> SCICalculator:
    """Factory function for SCI calculator with optional hardware override."""
    return SCICalculator(hardware or DEFAULT_T3_MICRO_HARDWARE)


# Example usage and test
if __name__ == "__main__":
    calc = create_sci_calculator()
    
    # Simulated baseline execution (high carbon window)
    baseline = WorkloadExecution(
        job_id="job-baseline-001",
        functional_unit=FunctionalUnit.PER_JOB,
        functional_units_completed=1,
        energy_kwh=0.05,  # From Kepler measurement
        carbon_intensity_g_per_kwh=520.0,  # Carbon intensity at execution
        duration_seconds=300,
        cpu_cores_reserved=0.5,
        memory_gb_reserved=0.5,
        node_name="ip-172-31-32-41",
        timestamp=1700000000.0
    )
    
    # Simulated GreenOps execution (low carbon window)
    greenops = WorkloadExecution(
        job_id="job-greenops-001",
        functional_unit=FunctionalUnit.PER_JOB,
        functional_units_completed=1,
        energy_kwh=0.05,  # Same energy (same work)
        carbon_intensity_g_per_kwh=320.0,  # Lower marginal intensity
        duration_seconds=300,
        cpu_cores_reserved=0.5,
        memory_gb_reserved=0.5,
        node_name="ip-172-31-32-41",
        timestamp=1700000000.0
    )
    
    base_result = calc.calculate_sci(baseline)
    green_result = calc.calculate_sci(greenops)
    comparison = calc.compare_baseline_vs_greenops(baseline, greenops)
    
    print("=" * 60)
    print("ISO 21031 SCI CALCULATION RESULTS")
    print("=" * 60)
    print(f"\nBaseline:")
    print(f"  Operational: {base_result.operational_gco2:.2f} gCO2eq")
    print(f"  Embodied:    {base_result.embodied_gco2:.2f} gCO2eq")
    print(f"  Total:       {base_result.total_gco2:.2f} gCO2eq")
    print(f"  SCI:         {base_result.sci_per_unit:.2f} gCO2eq/job")
    
    print(f"\nGreenOps:")
    print(f"  Operational: {green_result.operational_gco2:.2f} gCO2eq")
    print(f"  Embodied:    {green_result.embodied_gco2:.2f} gCO2eq")
    print(f"  Total:       {green_result.total_gco2:.2f} gCO2eq")
    print(f"  SCI:         {green_result.sci_per_unit:.2f} gCO2eq/job")
    
    print(f"\nComparison:")
    print(f"  SCI Reduction: {comparison['reduction_percent']:.1f}%")
    print(f"  Operational Reduction: {comparison['operational_reduction_pct']:.1f}%")
    print(f"  Embodied Change: {comparison['embodied_change_pct']:.1f}%")