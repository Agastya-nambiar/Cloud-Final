import os
import requests
from pathlib import Path

API_URL = "https://api.openelectricity.org.au/v4/data/network/NEM"

def fetch_nsw_intensity_series(limit=24):
    env_file = Path.home() / ".config/greenops/api.env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("OPEN_ELECTRICITY_API_KEY="):
                os.environ.setdefault("OPEN_ELECTRICITY_API_KEY", line.split("=", 1)[1])

    key = os.environ["OPEN_ELECTRICITY_API_KEY"]
    response = requests.get(
        API_URL,
        headers={"Authorization": f"Bearer {key}"},
        params=[
            ("metrics", "emissions"),
            ("metrics", "energy"),
            ("interval", "5m"),
            ("network_region", "NSW1"),
        ],
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()

    metrics = {item["metric"]: item for item in payload["data"]}
    emissions = metrics["emissions"]["results"][0]["data"]
    energy = metrics["energy"]["results"][0]["data"]

    energy_by_time = {ts: value for ts, value in energy}
    readings = [
        {
            "timestamp": ts,
            "region": "NSW1",
            "carbon_intensity_g_kwh": tonnes / energy_by_time[ts] * 1000,
            "source": "Open Electricity",
        }
        for ts, tonnes in emissions
        if ts in energy_by_time and energy_by_time[ts] > 0
    ]

    if not readings:
        raise ValueError("No matching emissions and energy readings")

    return readings[-limit:]

def fetch_nsw_intensity():
    return fetch_nsw_intensity_series(1)[-1]
