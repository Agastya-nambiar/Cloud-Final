"""Carbon intensity map using Plotly (no extra packages needed)."""
from dataclasses import dataclass
from typing import List

import plotly.graph_objects as go


@dataclass
class RegionCarbon:
    name: str
    zone: str
    lat: float
    lon: float
    carbon_intensity: float
    renewable_percent: float = 0.0


def create_carbon_map(regions: List[RegionCarbon]):
    """Create a Plotly scatter map with carbon intensity markers."""
    intensities = [r.carbon_intensity for r in regions]

    # Color scale: green = low carbon, red = high carbon
    color_scale = [
        [0, "#2ecc71"],   # green for low
        [0.5, "#f39c12"], # orange for medium
        [1, "#e74c3c"],   # red for high
    ]

    fig = go.Figure(data=go.Scattergeo(
        lon=[r.lon for r in regions],
        lat=[r.lat for r in regions],
        text=[
            f"<b>{r.name}</b><br>"
            f"Carbon: {r.carbon_intensity:.0f} gCO₂eq/kWh<br>"
            f"Renewable: {r.renewable_percent:.0f}%<br>"
            f"{'Good time to run' if r.carbon_intensity < 300 else 'High carbon'}"
            for r in regions
        ],
        mode="markers",
        marker=dict(
            size=12,
            color=intensities,
            colorscale=color_scale,
            cmin=min(intensities),
            cmax=max(intensities),
            colorbar=dict(title="gCO₂eq/kWh"),
            symbol="circle",
            line=dict(width=2, color="white"),
        ),
        hoverinfo="text",
    ))

    fig.update_layout(
        title=dict(
            text="Carbon Intensity by Australian Region",
            font=dict(size=16),
            x=0.5,
        ),
        geo=dict(
            scope="oceania",
            projection_type="natural earth",
            showland=True,
            landcolor="rgb(243, 243, 243)",
            countrycolor="rgb(204, 204, 204)",
            lataxis=dict(range=[-45, -10]),
            lonaxis=dict(range=[110, 155]),
        ),
        height=400,
        margin=dict(l=0, r=0, t=40, b=0),
    )

    return fig


def get_australian_regions(em_client) -> List[RegionCarbon]:
    """Fetch carbon intensity for major Australian regions."""
    regions_data = [
        ("New South Wales", "AU-NSW", -33.8688, 151.2093),
        ("Victoria", "AU-VIC", -37.8136, 144.9631),
        ("Queensland", "AU-QLD", -27.4698, 153.0251),
        ("South Australia", "AU-SA", -34.9285, 138.6007),
        ("Western Australia", "AU-WA", -31.9505, 115.8604),
        ("Tasmania", "AU-TAS", -42.8821, 147.3272),
    ]

    regions = []
    for name, zone, lat, lon in regions_data:
        try:
            forecast = em_client.get_forecast(zone)
            if forecast:
                intensity = forecast[0].moer
                renewable = forecast[0].percent_renewable
            else:
                intensity = 400.0
                renewable = 0.0
        except Exception:
            intensity = 400.0
            renewable = 0.0

        regions.append(RegionCarbon(
            name=name,
            zone=zone,
            lat=lat,
            lon=lon,
            carbon_intensity=intensity,
            renewable_percent=renewable,
        ))

    return regions