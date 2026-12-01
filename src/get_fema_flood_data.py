import json
import time
from pathlib import Path

import geopandas as gpd
import requests
from requests.exceptions import RequestException

# FEMA NFHL flood-hazard-area layer
FEMA_URL = (
    "https://hazards.fema.gov/arcgis/rest/services/"
    "public/NFHL/MapServer/28/query"
)

# Only request the fields notebook 05 uses, plus IDs for debugging.
# outFields="*" made responses much larger and more likely to fail.
FEMA_FIELDS = (
    "OBJECTID,DFIRM_ID,FLD_AR_ID,FLD_ZONE,ZONE_SUBTY,"
    "SFHA_TF,STATIC_BFE,DEPTH"
)

# Load the property footprints (created by src/create_portfolio.py)
footprints_path = Path("data/raw/portfolio_footprints.geojson")
footprints = gpd.read_file(footprints_path).to_crs("EPSG:4326")

if "asset_id" not in footprints.columns:
    raise ValueError("Footprints file is missing the asset_id column.")

if footprints["asset_id"].isna().any() or footprints.geometry.isna().any():
    raise ValueError("Footprints file has missing asset IDs or geometries.")

# Extra area to request around each footprint so the flood zones next to
# the building are included too. This is in degrees (~0.005 deg = ~500 m).
search_margin = 0.005

# Retry temporary errors before subdividing a failed query area.
max_attempts = 3
max_subdivision_depth = 3

# Store all returned FEMA features.
all_features = []


def query_envelope(session, xmin, ymin, xmax, ymax, asset_id, depth=0):
    """Return all features for an envelope, subdividing if FEMA fails."""
    params = {
        "geometry": f"{xmin},{ymin},{xmax},{ymax}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "where": "1=1",
        "outFields": FEMA_FIELDS,
        "returnGeometry": "true",
        "outSR": 4326,
        # 6 decimal places (~0.1 m) keeps the payload small
        "geometryPrecision": 6,
        "f": "geojson",
    }

    data = None
    last_error = None

    for attempt in range(1, max_attempts + 1):
        try:
            response = session.get(
                FEMA_URL,
                params=params,
                timeout=(20, 90),
            )
            print(
                f"{asset_id}: status {response.status_code}; "
                f"attempt {attempt}/{max_attempts}; "
                f"subdivision depth {depth}"
            )

            if response.status_code in {429, 500, 502, 503, 504}:
                last_error = RuntimeError(
                    f"HTTP {response.status_code}: {response.text[:500]}"
                )
                if attempt < max_attempts:
                    time.sleep(2 * attempt)
                    continue
                break

            response.raise_for_status()
            data = response.json()
            break

        except (RequestException, ValueError) as error:
            last_error = error
            print(f"  Request error: {error}")
            if attempt < max_attempts:
                time.sleep(2 * attempt)

    # A failed large envelope may work when split into smaller envelopes.
    needs_split = data is None
    if data is not None and "error" in data:
        last_error = RuntimeError(f"FEMA API error: {data['error']}")
        needs_split = True
    # GeoJSON output can put the truncation flag under "properties".
    if data is not None and (
        data.get("exceededTransferLimit", False)
        or data.get("properties", {}).get("exceededTransferLimit", False)
    ):
        last_error = RuntimeError("FEMA reported exceededTransferLimit")
        needs_split = True

    if needs_split:
        if depth >= max_subdivision_depth:
            raise RuntimeError(
                f"FEMA query failed for {asset_id} after retries and "
                f"{depth} subdivision levels. Last error: {last_error}. "
                "No new GeoJSON file was saved."
            )

        midx = (xmin + xmax) / 2
        midy = (ymin + ymax) / 2
        boxes = [
            (xmin, ymin, midx, midy),
            (midx, ymin, xmax, midy),
            (xmin, midy, midx, ymax),
            (midx, midy, xmax, ymax),
        ]
        features = []
        for child_box in boxes:
            features.extend(
                query_envelope(
                    session, *child_box, asset_id, depth=depth + 1
                )
            )
        return features

    return data.get("features", [])


# Track assets whose query failed so one failure doesn't stop the run.
failed_assets = []

# Query the area around each property footprint.
with requests.Session() as session:
    session.headers.update({
        "User-Agent": "climate-risk-project/0.1 (portfolio practice project)"
    })

    for _, property_row in footprints.iterrows():
        asset_id = str(property_row["asset_id"])
        # bounds = (xmin, ymin, xmax, ymax) of the footprint itself
        fp_xmin, fp_ymin, fp_xmax, fp_ymax = property_row.geometry.bounds

        xmin = fp_xmin - search_margin
        ymin = fp_ymin - search_margin
        xmax = fp_xmax + search_margin
        ymax = fp_ymax + search_margin

        print(f"\nRequesting FEMA polygons for {asset_id}...")
        try:
            features = query_envelope(
                session, xmin, ymin, xmax, ymax, asset_id
            )
        except RuntimeError as error:
            print(f"{asset_id}: FAILED - {error}")
            failed_assets.append(asset_id)
            continue

        print(f"{asset_id}: {len(features)} features returned")
        all_features.extend(features)

        # Pause briefly between assets to be polite to FEMA's server.
        time.sleep(0.5)

# Remove duplicate features returned by overlapping requests.
unique_features = {}
for feature in all_features:
    if feature.get("id") is not None:
        feature_key = ("id", str(feature["id"]))
    else:
        feature_key = ("content", json.dumps(feature, sort_keys=True))
    unique_features[feature_key] = feature

all_features = list(unique_features.values())
if not all_features:
    raise RuntimeError(
        "FEMA returned no polygons for any property. "
        "No new GeoJSON file was saved."
    )

# Convert the returned GeoJSON into a GeoDataFrame.
flood_zones = gpd.GeoDataFrame.from_features(
    all_features,
    crs="EPSG:4326",
)

# Keep polygon features with usable geometries.
flood_zones = flood_zones[
    flood_zones.geometry.notna() & ~flood_zones.geometry.is_empty
].copy()
if flood_zones.empty:
    raise RuntimeError("FEMA returned no usable polygon geometries.")

# Check that each property footprint touches at least one saved polygon,
# so coverage gaps show up here instead of as NaN in notebook 05.
print("\nCoverage check (polygons intersecting each footprint):")
for _, property_row in footprints.iterrows():
    match_count = int(flood_zones.intersects(property_row.geometry).sum())
    flag = "" if match_count else "  <-- NO POLYGONS"
    print(f"  {property_row['asset_id']}: {match_count}{flag}")

# Create the output folder if it does not exist.
output_dir = Path("data/raw/fema")
output_dir.mkdir(parents=True, exist_ok=True)

# Save a local copy of the retrieved data.
output_path = output_dir / "flood_zones.geojson"
flood_zones.to_file(output_path, driver="GeoJSON")

# Inspect the result.
print("\nNumber of unique FEMA polygons:", len(flood_zones))
print("CRS:", flood_zones.crs)
print("FEMA bounds:", flood_zones.total_bounds)
print("Columns:", flood_zones.columns.tolist())
print(flood_zones.head())
print(f"\nSaved to: {output_path}")

if failed_assets:
    print(
        "\nWARNING: FEMA queries failed for "
        f"{', '.join(failed_assets)}. These properties will show NaN in "
        "notebook 05. Re-run this script to fill them in."
    )
