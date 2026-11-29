"""Carbon intensity map using Plotly scatter geo."""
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
    if not regions:
        return _empty_map()

    intensities = [r.carbon_intensity for r in regions]

    # Color scale: green = low carbon, yellow = medium, red = high
    color_scale = [
        [0, "#2ecc71"],    # green - low carbon
        [0.33, "#f1c40f"], # yellow - medium
        [0.66, "#e67e22"], # orange - high
        [1, "#e74c3c"],    # red - very high
    ]

    fig = go.Figure(data=go.Scattergeo(
        lon=[r.lon for r in regions],
        lat=[r.lat for r in regions],
        text=[
            f"<b>{r.name}</b><br>"
            f"Carbon: {r.carbon_intensity:.0f} gCO₂eq/kWh<br>"
            f"Renewable: {r.renewable_percent:.0f}%<br>"
            f"{'🟢 Good time to run' if r.carbon_intensity < 200 else '🟡 Moderate' if r.carbon_intensity < 400 else '🔴 High carbon'}"
            for r in regions
        ],
        mode="markers+text",
        textposition="top center",
        textfont=dict(size=10, color="#333"),
        marker=dict(
            size=14,
            color=intensities,
            colorscale=color_scale,
            cmin=min(intensities),
            cmax=max(intensities),
            colorbar=dict(
                title="gCO₂eq/kWh",
                titleside="right",
                tickmode="array",
                tickvals=[min(intensities), (min(intensities)+max(intensities))/2, max(intensities)],
                ticktext=[f"{min(intensities):.0f}", "Mid", f"{max(intensities):.0f}"],
            ),
            symbol="circle",
            line=dict(width=2, color="white"),
            opacity=0.85,
        ),
        hoverinfo="text",
    ))

    fig.update_layout(
        title=dict(
            text="Carbon Intensity by Australian Region<br><sub>Click any marker for details</sub>",
            font=dict(size=16, color="#333"),
            x=0.5,
            xanchor="center",
        ),
        geo=dict(
            scope="oceania",
            projection_type="natural earth",
            showland=True,
            landcolor="rgb(240, 240, 240)",
            countrycolor="rgb(200, 200, 200)",
            lakecolor="rgb(220, 220, 250)",
            oceancolor="rgb(230, 240, 255)",
            showocean=True,
            lataxis=dict(range=[-45, -10]),
            lonaxis=dict(range=[110, 155]),
            showframe=False,
        ),
        height=500,
        margin=dict(l=10, r=10, t=60, b=10),
        showlegend=False,
    )

    return fig


def _empty_map():
    """Return an empty map when no data is available."""
    fig = go.Figure()
    fig.update_layout(
        title="Carbon Intensity Map — No Data",
        geo=dict(
            scope="oceania",
            lataxis=dict(range=[-45, -10]),
            lonaxis=dict(range=[110, 155]),
            showland=True,
            landcolor="rgb(240, 240, 240)",
        ),
        height=400,
        margin=dict(l=10, r=10, t=40, b=10),
    )
    return fig


def get_australian_regions(em_client) -> List[RegionCarbon]:
    """Fetch carbon intensity for major Australian cities across all states."""
    # Major cities with their state zone codes
    cities = [
        # New South Wales
        ("Sydney", "AU-NSW", -33.8688, 151.2093),
        ("Newcastle", "AU-NSW", -32.9283, 151.7817),
        ("Wollongong", "AU-NSW", -34.4246, 150.8934),
        # Victoria
        ("Melbourne", "AU-VIC", -37.8136, 144.9631),
        ("Geelong", "AU-VIC", -38.1499, 144.3617),
        ("Ballarat", "AU-VIC", -37.5622, 143.8501),
        # Queensland
        ("Brisbane", "AU-QLD", -27.4698, 153.0251),
        ("Gold Coast", "AU-QLD", -28.0167, 153.4167),
        ("Cairns", "AU-QLD", -16.9186, 145.7779),
        # South Australia
        ("Adelaide", "AU-SA", -34.9285, 138.6007),
        # Western Australia
        ("Perth", "AU-WA", -31.9505, 115.8604),
        # Tasmania
        ("Hobart", "AU-TAS", -42.8821, 147.3272),
        ("Launceston", "AU-TAS", -41.4372, 147.1372),
    ]

    regions = []
    for name, zone, lat, lon in cities:
        try:
            forecast = em_client.get_forecast(zone)
            if forecast and len(forecast) > 0:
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