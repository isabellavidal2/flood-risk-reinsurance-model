"""Create a simulated commercial real-estate portfolio with building footprints.

Fictional simulated company: a mid-size Northeast US real-estate owner with a
mix of office, multifamily, industrial, retail and self-storage assets.
Locations are approximate and the footprints are drawn by this script, not
traced from real buildings. Sizes, floor counts and values are chosen to be
realistic for each property type so the data behaves like a real portfolio.

A company would normally hand over two things, and this script writes both:
- data/raw/portfolio.csv: the asset register (one row of attributes per asset)
- data/raw/portfolio_footprints.geojson: one footprint polygon per asset,
  linked to the register by asset_id
"""

from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely import affinity
from shapely.geometry import MultiPolygon, Point, box
from shapely.ops import unary_union

SQFT_PER_SQM = 10.7639

# Each footprint is drawn in meters around the asset's center point.
# shape:
#   "rect"  -> one rectangle, size = (width, depth)
#   "L"     -> an L-shaped building, size = (width, depth, wing_thickness)
#   "rows"  -> several parallel buildings, size = (length, width, count, gap)
# rotation: degrees counter-clockwise, roughly matching the local street grid
ASSETS = [
    {
        "asset_id": "P001", "property_name": "Water Street Tower",
        "property_type": "Office", "city": "New York", "state": "NY",
        "latitude": 40.7052, "longitude": -74.0083,
        "shape": "rect", "size": (64, 48), "rotation": 29,
        "floors": 30, "year_built": 1972, "value_per_sqft": 550,
    },
    {
        "asset_id": "P002", "property_name": "Seaport Life Science Center",
        "property_type": "Office", "city": "Boston", "state": "MA",
        "latitude": 42.3486, "longitude": -71.0420,
        "shape": "rect", "size": (75, 50), "rotation": 45,
        "floors": 10, "year_built": 2019, "value_per_sqft": 850,
    },
    {
        "asset_id": "P003", "property_name": "Schuylkill Yards Apartments",
        "property_type": "Multifamily", "city": "Philadelphia", "state": "PA",
        "latitude": 39.9525, "longitude": -75.1790,
        "shape": "L", "size": (70, 50, 20), "rotation": 0,
        "floors": 24, "year_built": 2016, "value_per_sqft": 400,
    },
    {
        "asset_id": "P004", "property_name": "Port Newark Logistics Center",
        "property_type": "Industrial", "city": "Newark", "state": "NJ",
        "latitude": 40.7010, "longitude": -74.1560,   # moved onto land: the old point overlapped the channel
        "shape": "rect", "size": (300, 150), "rotation": 15,
        "floors": 1, "year_built": 2004, "value_per_sqft": 250,
    },
    {
        "asset_id": "P005", "property_name": "State Street Office Building",
        "property_type": "Office", "city": "Albany", "state": "NY",
        "latitude": 42.6505, "longitude": -73.7545,
        "shape": "rect", "size": (50, 38), "rotation": 20,
        "floors": 9, "year_built": 1968, "value_per_sqft": 180,
    },
    {
        "asset_id": "P006", "property_name": "Observer Highway Residences",
        "property_type": "Multifamily", "city": "Hoboken", "state": "NJ",
        "latitude": 40.7395, "longitude": -74.0275,
        "shape": "rect", "size": (60, 40), "rotation": 10,
        "floors": 6, "year_built": 2012, "value_per_sqft": 550,
    },
    {
        "asset_id": "P007", "property_name": "Edison Distribution Center",
        "property_type": "Industrial", "city": "Edison", "state": "NJ",
        "latitude": 40.5175, "longitude": -74.3540,
        "shape": "rect", "size": (240, 120), "rotation": 30,
        "floors": 1, "year_built": 1998, "value_per_sqft": 230,
    },
    {
        "asset_id": "P008", "property_name": "Harbor Point Office",
        "property_type": "Office", "city": "Stamford", "state": "CT",
        "latitude": 41.0420, "longitude": -73.5400,
        "shape": "rect", "size": (65, 45), "rotation": 35,
        "floors": 14, "year_built": 2008, "value_per_sqft": 350,
    },
    {
        "asset_id": "P009", "property_name": "Freeport Shopping Plaza",
        "property_type": "Retail", "city": "Freeport", "state": "NY",
        "latitude": 40.6480, "longitude": -73.5840,
        "shape": "L", "size": (180, 70, 35), "rotation": 5,
        "floors": 1, "year_built": 1985, "value_per_sqft": 300,
    },
    # The last three sit inside the practice elevation raster
    # (lon -75 to -74, lat 42 to 43) used in notebooks 03 and 04.
    {
        "asset_id": "P010", "property_name": "I-88 Regional Distribution Center",
        "property_type": "Industrial", "city": "Cobleskill", "state": "NY",
        "latitude": 42.6795, "longitude": -74.4720,
        "shape": "rect", "size": (320, 160), "rotation": -10,
        "floors": 1, "year_built": 2010, "value_per_sqft": 120,
    },
    {
        "asset_id": "P011", "property_name": "Schoharie Creek Self Storage",
        "property_type": "Self Storage", "city": "Schoharie", "state": "NY",
        "latitude": 42.6660, "longitude": -74.3120,
        "shape": "rows", "size": (85, 12, 4, 10), "rotation": 25,
        "floors": 1, "year_built": 1995, "value_per_sqft": 90,
    },
    {
        "asset_id": "P012", "property_name": "Main Street Market",
        "property_type": "Retail", "city": "Margaretville", "state": "NY",
        "latitude": 42.1475, "longitude": -74.6495,
        "shape": "rect", "size": (60, 40), "rotation": 0,
        "floors": 1, "year_built": 1979, "value_per_sqft": 160,
    },
]


def make_shape(shape, size):
    """Return a footprint in local meters, centered on (0, 0)."""
    if shape == "rect":
        width, depth = size
        return box(-width / 2, -depth / 2, width / 2, depth / 2)

    if shape == "L":
        # A long wing along the bottom plus a wing going up the left side.
        width, depth, thickness = size
        bottom_wing = box(0, 0, width, thickness)
        side_wing = box(0, 0, thickness, depth)
        footprint = unary_union([bottom_wing, side_wing])
        return affinity.translate(footprint, -width / 2, -depth / 2)

    if shape == "rows":
        # Several identical buildings side by side (one asset, many buildings).
        length, width, count, gap = size
        total_depth = count * width + (count - 1) * gap
        buildings = []
        for i in range(count):
            y0 = -total_depth / 2 + i * (width + gap)
            buildings.append(box(-length / 2, y0, length / 2, y0 + width))
        return MultiPolygon(buildings)

    raise ValueError(f"Unknown shape: {shape}")


def build_footprint(asset):
    """Draw the footprint in a local UTM zone (meters), return it in EPSG:4326."""
    center = gpd.GeoSeries(
        [Point(asset["longitude"], asset["latitude"])], crs="EPSG:4326"
    )
    # Boston is in UTM zone 19N while the rest are in 18N, so pick per asset.
    utm_crs = center.estimate_utm_crs()
    center_m = center.to_crs(utm_crs).iloc[0]

    footprint = make_shape(asset["shape"], asset["size"])
    footprint = affinity.rotate(footprint, asset["rotation"], origin=(0, 0))
    footprint = affinity.translate(footprint, center_m.x, center_m.y)

    area_sqm = footprint.area  # measured in meters, before converting
    footprint_4326 = gpd.GeoSeries([footprint], crs=utm_crs).to_crs("EPSG:4326")
    return footprint_4326.iloc[0], area_sqm


register_rows = []
footprint_rows = []

for asset in ASSETS:
    geometry, area_sqm = build_footprint(asset)

    footprint_sqft = round(area_sqm * SQFT_PER_SQM)
    gross_floor_area_sqft = footprint_sqft * asset["floors"]
    # Round values to the nearest $100k like an appraisal summary would.
    property_value = round(gross_floor_area_sqft * asset["value_per_sqft"], -5)

    register_rows.append({
        "asset_id": asset["asset_id"],
        "property_name": asset["property_name"],
        "property_type": asset["property_type"],
        "city": asset["city"],
        "state": asset["state"],
        "latitude": asset["latitude"],
        "longitude": asset["longitude"],
        "year_built": asset["year_built"],
        "floors": asset["floors"],
        "footprint_sqft": footprint_sqft,
        "gross_floor_area_sqft": gross_floor_area_sqft,
        "property_value": int(property_value),
    })
    footprint_rows.append({"asset_id": asset["asset_id"], "geometry": geometry})

register = pd.DataFrame(register_rows)
footprints = gpd.GeoDataFrame(footprint_rows, crs="EPSG:4326")

output_dir = Path("data/raw")
output_dir.mkdir(parents=True, exist_ok=True)

register_path = output_dir / "portfolio.csv"
footprints_path = output_dir / "portfolio_footprints.geojson"

register.to_csv(register_path, index=False)
footprints.to_file(footprints_path, driver="GeoJSON")

print(register.to_string(index=False))
print(f"\nTotal portfolio value: ${register['property_value'].sum():,.0f}")
print(f"\nSaved asset register to: {register_path}")
print(f"Saved footprints to: {footprints_path}")
