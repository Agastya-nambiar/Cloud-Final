"""Carbon intensity helpers. Values are supplied by the caller in gCO2e/kWh."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CarbonPoint:
    slot: int
    intensity_g_per_kwh: float


def validate_profile(points: list[CarbonPoint]) -> list[CarbonPoint]:
    if not points:
        raise ValueError("carbon profile is empty")
    if any(p.slot < 0 or p.intensity_g_per_kwh < 0 for p in points):
        raise ValueError("slot and carbon intensity must be non-negative")
    if len({p.slot for p in points}) != len(points):
        raise ValueError("carbon profile contains duplicate slots")
    return sorted(points, key=lambda p: p.slot)


def average_intensity(points: list[CarbonPoint]) -> float:
    valid = validate_profile(points)
    return sum(p.intensity_g_per_kwh for p in valid) / len(valid)
