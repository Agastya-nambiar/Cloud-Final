"""Carbon forecast from Electricity Maps v5 (average intensity)."""
import os
import requests
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
from typing import List, Optional
import logging

logger = logging.getLogger(__name__)


@dataclass
class MarginalForecastPoint:
    timestamp: datetime          # UTC
    moer: float                  # Carbon intensity (gCO2eq/kWh)
    percent_renewable: float     # % renewable in mix
    region: str                  # e.g., "AU-NSW"


class ElectricityMapsClient:
    """
    Electricity Maps v5 provides average carbon intensity.
    Free tier available at https://app.electricitymaps.com
    """

    BASE_URL = "https://api.electricitymaps.com/v5"

    def __init__(self, auth_token: str = None):
        self.auth_token = auth_token or os.getenv("ELECTRICITY_MAPS_TOKEN")
        self._session = requests.Session()
        self._session.timeout = 15

    def _headers(self):
        return {"auth-token": self.auth_token} if self.auth_token else {}

    def get_forecast(self, zone: str = "AU-NSW") -> List[MarginalForecastPoint]:
        """Get carbon intensity forecast using v5 API."""
        resp = self._session.get(
            f"{self.BASE_URL}/carbon-intensity/forecasts/latest",
            headers=self._headers(),
            params={"zone": zone},
        )
        if resp.status_code == 401:
            raise Exception("Electricity Maps v5: Invalid auth-token")
        resp.raise_for_status()
        data = resp.json()

        forecasts = []
        for item in data.get("data", []):
            forecasts.append(MarginalForecastPoint(
                timestamp=datetime.fromisoformat(item["datetime"].replace('Z', '+00:00')),
                moer=item["value"],
                percent_renewable=0.0,
                region=zone,
            ))
        return forecasts

    def get_carbon_free_share(self, zone: str = "AU-NSW") -> dict:
        """Get carbon-free energy percentage (renewables + nuclear)."""
        resp = self._session.get(
            f"{self.BASE_URL}/carbon-free-energy/actuals/latest",
            headers=self._headers(),
            params={"zone": zone},
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "carbon_free_percent": data["data"]["value"],
            "timestamp": data["data"]["datetime"],
        }


# Unified interface for scheduler
class CarbonForecastProvider:
    """Provides carbon intensity forecast from Electricity Maps v5."""

    def __init__(self):
        self.electricity_maps = ElectricityMapsClient()
        self._last_source = "unknown"

    def get_forecast_slots(self, zone: str = "AU-NSW",
                           slot_minutes: int = 5, hours: int = 24) -> List[dict]:
        """Return list of {slot_index, timestamp, intensity_g_per_kwh, source}."""
        try:
            points = self.electricity_maps.get_forecast(zone)
            source = "Electricity Maps v5"
            self._last_source = source
        except Exception as e:
            logger.warning(f"Electricity Maps failed: {e}")
            # Fallback to demo data
            points = demo_forecast_slots(hours=hours)
            source = "DEMO (fallback)"
            self._last_source = source

        # Convert to slots
        slots = []
        for i, p in enumerate(points):
            slots.append({
                "slot": i,
                "timestamp": p.timestamp.isoformat(),
                "carbon_intensity_g_kwh": p.moer,
                "percent_renewable": p.percent_renewable,
                "source": source,
            })
        return slots

    def get_forecast_summary(self, zone: str = "AU-NSW",
                             hours: int = 24) -> dict:
        """Get summary stats for dashboard."""
        slots = self.get_forecast_slots(zone, 5, hours)
        if not slots:
            return {"error": "No forecast data available"}

        intensities = [s["carbon_intensity_g_kwh"] for s in slots]
        renewables = [s["percent_renewable"] for s in slots]

        # Find best 6-hour window
        window_slots = 6 * 60 // 5  # 6 hours in 5-min slots
        best_avg = float('inf')
        best_start_idx = 0
        for i in range(len(intensities) - window_slots + 1):
            window_avg = sum(intensities[i:i + window_slots]) / window_slots
            if window_avg < best_avg:
                best_avg = window_avg
                best_start_idx = i

        return {
            "slots": slots,
            "avg_intensity": sum(intensities) / len(intensities),
            "min_intensity": min(intensities),
            "max_intensity": max(intensities),
            "avg_renewable": sum(renewables) / len(renewables),
            "best_window_intensity": best_avg,
            "best_window_time": slots[best_start_idx]["timestamp"],
            "source": self._last_source,
            "slot_minutes": 5,
            "hours": hours,
        }


# Demo function (works without credentials - returns synthetic but realistic data)
def demo_forecast_slots(region: str = "AU-NSW", hours: int = 24) -> List[dict]:
    """Generate realistic synthetic forecast for demo/testing without API keys."""
    import random
    from datetime import datetime, timedelta, timezone

    # NSW typical pattern: low at night (wind), mid-day (solar), peaks morning/evening
    base_intensity = 450  # gCO2eq/kWh average
    slots = []
    now = datetime.now(timezone.utc)

    for i in range(hours * 12):  # 5-min slots
        slot_time = now + timedelta(minutes=i * 5)
        hour = slot_time.hour

        # Diurnal pattern
        if 2 <= hour <= 5:  # Night - wind
            intensity = base_intensity * 0.6 + random.uniform(-30, 30)
            renewable = 65 + random.uniform(-10, 10)
        elif 10 <= hour <= 15:  # Mid-day - solar
            intensity = base_intensity * 0.7 + random.uniform(-40, 40)
            renewable = 55 + random.uniform(-10, 10)
        elif 7 <= hour <= 9 or 18 <= hour <= 21:  # Peak
            intensity = base_intensity * 1.3 + random.uniform(-20, 20)
            renewable = 25 + random.uniform(-5, 5)
        else:
            intensity = base_intensity + random.uniform(-50, 50)
            renewable = 40 + random.uniform(-10, 10)

        intensity = max(50, min(800, intensity))
        renewable = max(0, min(100, renewable))

        slots.append({
            "slot": i,
            "timestamp": slot_time.isoformat(),
            "carbon_intensity_g_kwh": round(intensity, 1),
            "percent_renewable": round(renewable, 1),
            "source": "DEMO (synthetic realistic pattern)",
        })

    return slots


if __name__ == "__main__":
    # Test with demo data
    print("Testing Electricity Maps client (demo mode)...")
    slots = demo_forecast_slots(hours=6)
    for s in slots[:12]:
        print(f"  Slot {s['slot']:2d}: {s['carbon_intensity_g_kwh']:6.1f} gCO2eq/kWh  "
              f"({s['percent_renewable']:4.1f}% renewable)  {s['timestamp']}")