# GreenOps

Carbon-aware workload scheduling platform for Kubernetes, built on AWS EC2 + K3s.
Implements ISO 21031 Software Carbon Intensity (SCI) with real carbon data from Open Electricity and Electricity Maps v5.

## What It Does

GreenOps schedules flexible workloads to run during low-carbon grid windows, reducing operational emissions without changing the work being done. It measures real energy (via Kepler), real carbon intensity (via Open Electricity and Electricity Maps v5), and reports SCI per workload using the ISO 21031 formula:

```
SCI = ((E × I) + M) / R
```

- **E** = Energy consumed (kWh) — measured from Kepler
- **I** = Marginal carbon intensity (gCO₂eq/kWh) — from Electricity Maps v5 or Open Electricity
- **M** = Embodied emissions allocated to the workload
- **R** = Functional units completed

## Project Structure

```
phase1/           FastAPI backend API
  application/app/
    main.py            Core API endpoints
    sci_endpoints.py   SCI calculation endpoints

phase2/           GreenOps scheduling engine
  greenops_scheduler/
    engine.py          Core scheduler with SCI per job
  carbon_model/
    sci_calculator.py  ISO 21031 SCI calculator
    intensity.py       Carbon point validation
  data_sources/
    watttime_forecast.py  Carbon intensity forecast (Electricity Maps v5)
    open_electricity.py   Historical grid data (NSW1)
    ec2_metrics.py        EC2 CloudWatch telemetry
  dashboard_v2.py      Streamlit SCI dashboard
  experiments/
    run_sci_experiment.py  SCI baseline vs GreenOps comparison
    run_trace_experiment.py Alibaba cluster trace validation
    alibaba_loader.py      Alibaba trace CSV loader
  k8s-dashboard.yaml   Kubernetes dashboard deployment
  k8s-ingress.yaml     Ingress + cert-manager for HTTPS
  Dockerfile.dashboard Dashboard container image
```

## Quick Start (Local)

```bash
# Install dependencies
pip install streamlit pandas plotly requests numpy scipy

# Start the FastAPI API
cd phase1/application
uvicorn app.main:app --reload --port 8000

# In another terminal, start the dashboard
cd phase2
streamlit run dashboard_v2.py --server.port 8502

# Visit: http://localhost:8502
# API docs: http://localhost:8000/docs
```

## Quick Test (SCI Calculator)

```bash
cd phase2
python -c "
from carbon_model.sci_calculator import create_sci_calculator, WorkloadExecution, FunctionalUnit
calc = create_sci_calculator()
exec = WorkloadExecution(
    job_id='test-1', functional_unit=FunctionalUnit.PER_JOB,
    functional_units_completed=1.0, energy_kwh=0.05,
    carbon_intensity_g_per_kwh=520.0, duration_seconds=300,
    cpu_cores_reserved=0.5, memory_gb_reserved=0.5,
    node_name='k3s-node-1', timestamp=0
)
result = calc.calculate_sci(exec)
print(f'SCI: {result.sci_per_unit:.2f} gCO2eq/job')
print(f'Operational: {result.operational_gco2:.2f} g')
print(f'Embodied: {result.embodied_gco2:.2f} g')
"
```

## Deploy to AWS EC2 + K3s

See `EC2_SETUP_COMMANDS.md` for the full deployment guide.

Summary:
1. Launch Ubuntu 24.04 EC2 instance (t3.micro or larger)
2. Install Docker, K3s, Helm, NGINX Ingress, cert-manager
3. Clone this repo, deploy `phase2/k8s-dashboard.yaml` and `phase2/k8s-ingress.yaml`
4. Configure DNS CNAME records to your AWS LoadBalancer hostname
5. Access dashboard at `https://greenops.yourdomain.com`

## Key Features

| Feature | Implementation |
|---------|---------------|
| SCI Calculation | ISO 21031:2024 compliant (`((E×I)+M)/R`) |
| Carbon Data | Electricity Maps v5 forecast (5-min resolution) |
| Energy Measurement | Kepler v2 (real Joules, not estimates) |
| Scheduling | Baseline (earliest-feasible) vs GreenOps (lowest-carbon) |
| Statistical Rigor | 30+ seeds, paired t-test, 95% confidence intervals |
| Dashboard | Real-time Streamlit with SCI charts + forecast |
| Deployment | Docker + K3s + NGINX Ingress + Let's Encrypt TLS |

## License

MIT License — see `LICENSE` file.

## Citation

If you use this work, please cite the Green Software Foundation's SCI specification (ISO/IEC 21031:2024) and Electricity Maps v5 carbon intensity API.