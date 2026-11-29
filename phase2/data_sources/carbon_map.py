"""Carbon intensity map using Folium + Streamlit."""
from dataclasses import dataclass
from typing import List

try:
    import folium
    from streamlit_folium import st_folium
except ImportError:
    folium = None
    st_folium = None


@dataclass
class RegionCarbon:
    name: str
    zone: str
    lat: float
    lon: float
    carbon_intensity: float
    renewable_percent: float = 0.0


def create_carbon_map(regions: List[RegionCarbon], center_lat: float = -32.0,
                      center_lon: float = 133.0):
    """Create a folium map with carbon intensity markers."""
    if folium is None:
        return None

    m = folium.Map(
        location=[center_lat, center_lon],
        zoom_start=5,
        tiles="CartoDB positron",
    )

    def get_color(intensity: float) -> str:
        if intensity < 200:
            return "green"
        elif intensity < 400:
            return "orange"
        else:
            return "red"

    for region in regions:
        color = get_color(region.carbon_intensity)
        popup_html = f"""
        <div style="font-family: Arial; width: 200px;">
            <h4 style="margin: 0;">{region.name}</h4>
            <p style="margin: 5px 0;"><b>Carbon:</b> {region.carbon_intensity:.0f} gCO₂eq/kWh</p>
            <p style="margin: 5px 0;"><b>Renewable:</b> {region.renewable_percent:.0f}%</p>
            <p style="margin: 5px 0; color: {'green' if region.carbon_intensity < 300 else 'red'};">
                <b>{'Good time to run' if region.carbon_intensity < 300 else 'High carbon'}</b>
            </p>
        </div>
        """
        folium.Marker(
            location=[region.lat, region.lon],
            popup=folium.Popup(popup_html, max_width=250),
            icon=folium.Icon(color=color, icon="flash", prefix="fa"),
        ).add_to(m)

    return m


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