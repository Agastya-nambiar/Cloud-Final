"""Real marginal carbon forecast from WattTime (what UBS/GSF uses)."""
import os
import requests
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
from typing import List, Optional
import json
import logging

logger = logging.getLogger(__name__)


@dataclass
class MarginalForecastPoint:
    timestamp: datetime          # UTC
    moer: float                  # Marginal Operating Emissions Rate (gCO2eq/kWh)
    percent_renewable: float     # % renewable in marginal mix
    region: str                  # e.g., "AU-NSW1" or "CAISO_NORTH"


class WattTimeClient:
    """
    WattTime provides MARGINAL intensity (what your ADDITIONAL load causes).
    This is what SCI and GSF Carbon Aware SDK recommend.
    
    Free tier: 1000 requests/day, 5-min resolution, 24-hr forecast
    Sign up at: https://www.watttime.org/api-documentation/
    """
    
    BASE_URL = "https://api.watttime.org/v3"
    
    def __init__(self, username: str = None, password: str = None):
        self.username = username or os.getenv("WATTTIME_USERNAME")
        self.password = password or os.getenv("WATTTIME_PASSWORD")
        self.token = None
        self.token_expiry = None
        self._session = requests.Session()
        self._session.timeout = 15
    
    def _authenticate(self):
        if self.token and self.token_expiry and datetime.now() < self.token_expiry:
            return
        if not self.username or not self.password:
            raise ValueError("WattTime credentials not configured. Set WATTTIME_USERNAME and WATTTIME_PASSWORD")
        
        resp = self._session.post(
            f"{self.BASE_URL}/login",
            json={"username": self.username, "password": self.password}
        )
        resp.raise_for_status()
        data = resp.json()
        self.token = data["token"]
        # Token lasts ~1 hour
        self.token_expiry = datetime.now() + timedelta(minutes=50)
        logger.info("WattTime authentication successful")
    
    def _headers(self):
        self._authenticate()
        return {"Authorization": f"Bearer {self.token}"}
    
    def get_balancing_authority(self, region: str = "AU-NSW1") -> str:
        """Map region to WattTime balancing authority."""
        mapping = {
            "AU-NSW1": "NEM_NSW1",
            "AU-QLD1": "NEM_QLD1",
            "AU-SA1": "NEM_SA1",
            "AU-TAS1": "NEM_TAS1",
            "AU-VIC1": "NEM_VIC1",
            "US-CA": "CAISO_NORTH",
            "US-WA": "BPAT",
            "US-TX": "ERCOT_NORTH",
            "EU-DE": "DE",
            "EU-FR": "FR",
            "EU-GB": "GB",
        }
        return mapping.get(region, region)
    
    def get_marginal_forecast(self, region: str = "AU-NSW1", 
                              hours: int = 24) -> List[MarginalForecastPoint]:
        """Get 24-hour marginal forecast at 5-min resolution."""
        ba = self.get_balancing_authority(region)
        end = datetime.now(timezone.utc) + timedelta(hours=hours)
        
        resp = self._session.get(
            f"{self.BASE_URL}/forecasts",
            headers=self._headers(),
            params={
                "ba": ba,
                "starttime": datetime.now(timezone.utc).isoformat(),
                "endtime": end.isoformat(),
                "signal_type": "co2_moer",  # Marginal Operating Emissions Rate
            }
        )
        resp.raise_for_status()
        data = resp.json()
        
        forecasts = []
        for item in data.get("data", []):
            forecasts.append(MarginalForecastPoint(
                timestamp=datetime.fromisoformat(item["point_time"].replace('Z', '+00:00')),
                moer=item["value"],
                percent_renewable=item.get("percent_renewable", 0),
                region=region
            ))
        return forecasts
    
    def get_historical_marginal(self, region: str, 
                                 start: datetime, end: datetime) -> List[MarginalForecastPoint]:
        """Get actual marginal intensity for a past window (for verification)."""
        ba = self.get_balancing_authority(region)
        resp = self._session.get(
            f"{self.BASE_URL}/datapoints",
            headers=self._headers(),
            params={
                "ba": ba,
                "starttime": start.isoformat(),
                "endtime": end.isoformat(),
                "signal_type": "co2_moer",
            }
        )
        resp.raise_for_status()
        data = resp.json()
        
        points = []
        for item in data.get("data", []):
            points.append(MarginalForecastPoint(
                timestamp=datetime.fromisoformat(item["point_time"].replace('Z', '+00:00')),
                moer=item["value"],
                percent_renewable=item.get("percent_renewable", 0),
                region=region
            ))
        return points


# Fallback: Electricity Maps (free tier, average intensity)
class ElectricityMapsClient:
    BASE_URL = "https://api.electricitymaps.com/v3"
    
    def __init__(self, auth_token: str = None):
        self.auth_token = auth_token or os.getenv("ELECTRICITY_MAPS_TOKEN")
        self._session = requests.Session()
        self._session.timeout = 15
    
    def _headers(self):
        return {"auth-token": self.auth_token} if self.auth_token else {}
    
    def get_forecast(self, zone: str = "AU-NSW", hours: int = 24) -> List[MarginalForecastPoint]:
        """Get average intensity forecast (not marginal)."""
        resp = self._session.get(
            f"{self.BASE_URL}/carbon-intensity/forecast",
            headers=self._headers(),
            params={"zone": zone}
        )
        resp.raise_for_status()
        data = resp.json()
        
        forecasts = []
        for item in data.get("forecast", [])[:hours * 12]:  # 5-min intervals
            forecasts.append(MarginalForecastPoint(
                timestamp=datetime.fromisoformat(item["datetime"].replace('Z', '+00:00')),
                moer=item["carbonIntensity"],
                percent_renewable=item.get("renewablePercentage", 0),
                region=zone
            ))
        return forecasts


# Unified interface for scheduler
class CarbonForecastProvider:
    """Tries WattTime (marginal) first, falls back to Electricity Maps (average)."""
    
    def __init__(self):
        self.watttime = WattTimeClient()
        self.electricity_maps = ElectricityMapsClient()
        self.use_marginal = True  # Prefer marginal for SCI compliance
        self._last_source = "unknown"
    
    def get_forecast_slots(self, region: str = "AU-NSW1", 
                           slot_minutes: int = 5, hours: int = 24) -> List[dict]:
        """Return list of {slot_index, timestamp, intensity_g_per_kwh, source}."""
        try:
            if self.use_marginal:
                points = self.watttime.get_marginal_forecast(region, hours)
                source = "WattTime (marginal)"
                self._last_source = source
            else:
                raise Exception("Marginal disabled")
        except Exception as e:
            logger.warning(f"WattTime failed, falling back to Electricity Maps: {e}")
            points = self.electricity_maps.get_forecast("AU-NSW", hours)
            source = "Electricity Maps (average)"
            self._last_source = source
            self.use_marginal = False
        
        # Convert to slots
        slots = []
        for i, p in enumerate(points):
            slots.append({
                "slot": i,
                "timestamp": p.timestamp.isoformat(),
                "carbon_intensity_g_kwh": p.moer,
                "percent_renewable": p.percent_renewable,
                "source": source
            })
        return slots
    
    def get_forecast_summary(self, region: str = "AU-NSW1", hours: int = 24) -> dict:
        """Get summary stats for dashboard."""
        slots = self.get_forecast_slots(region, 5, hours)
        if not slots:
            return {"error": "No forecast data available"}
        
        intensities = [s["carbon_intensity_g_kwh"] for s in slots]
        renewables = [s["percent_renewable"] for s in slots]
        
        # Find best 6-hour window
        window_slots = 6 * 60 // 5  # 6 hours in 5-min slots
        best_avg = float('inf')
        best_start_idx = 0
        for i in range(len(intensities) - window_slots + 1):
            window_avg = sum(intensities[i:i+window_slots]) / window_slots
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
def demo_forecast_slots(region: str = "AU-NSW1", hours: int = 24) -> List[dict]:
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
            "source": "DEMO (synthetic realistic pattern)"
        })
    
    return slots


if __name__ == "__main__":
    # Test with demo data
    print("Testing WattTime client (demo mode)...")
    slots = demo_forecast_slots(hours=6)
    for s in slots[:12]:
        print(f"  Slot {s['slot']:2d}: {s['carbon_intensity_g_kwh']:6.1f} gCO2eq/kWh  "
              f"({s['percent_renewable']:4.1f}% renewable)  {s['timestamp']}")
    
    # Summary
    provider = CarbonForecastProvider()
    provider.use_marginal = False  # Force demo
    summary = provider.get_forecast_summary(hours=6)
    print(f"\nSummary:")
    print(f"  Source: {summary['source']}")
    print(f"  Avg: {summary['avg_intensity']:.1f} gCO2eq/kWh")
    print(f"  Min: {summary['min_intensity']:.1f} gCO2eq/kWh")
    print(f"  Best 6h window: {summary['best_window_intensity']:.1f} gCO2eq/kWh at {summary['best_window_time']}")