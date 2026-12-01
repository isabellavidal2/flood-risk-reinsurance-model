"""Download USGS 3DEP bare-earth elevation (meters, NAVD88) around each footprint,
and FEMA BFE lines near each property. Run from the project root."""
import sys
import time
from pathlib import Path

import pandas as pd
import geopandas as gpd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# public USGS/FEMA servers often return 502/503/504 when busy.
# this session retries those automatically, waiting 2, 4, 8, 16, 32 s between tries
session = requests.Session()
retry = Retry(
    total=6,
    backoff_factor=2,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"],
    respect_retry_after_header=True,
)
session.mount("https://", HTTPAdapter(max_retries=retry))
PAUSE_S = 1   # be polite between properties


DEM_URL = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
NFHL_URL = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer"
BFE_LAYER = 16        # "Base Flood Elevations" -- check the layer list at NFHL_URL before running
BUFFER_M = 100        # DEM margin around each footprint
BFE_SEARCH_M = 500    # how far to look for BFE lines
RES_M = 1             # 1 m cells (3DEP serves 1 m lidar where available, resampled otherwise)

dem_dir = Path("data/raw/elevation")
dem_dir.mkdir(parents=True, exist_ok=True)
fema_dir = Path("data/raw/fema")

footprints = gpd.read_file("data/raw/portfolio_footprints.geojson")
bfe_pieces = []
dem_failed, bfe_failed = [], []

for _, fp in footprints.iterrows():
    one = gpd.GeoSeries([fp.geometry], crs=footprints.crs)
    utm = one.estimate_utm_crs()          # Boston is 19N, the rest 18N
    one_m = one.to_crs(utm)

    # --- DEM ---
    dem_path = dem_dir / f"{fp.asset_id}.tif"
    if dem_path.exists() and dem_path.stat().st_size > 0:
        print(f"{fp.asset_id}: DEM already downloaded, skipping")
    else:
        minx, miny, maxx, maxy = one_m.buffer(BUFFER_M).total_bounds
        params = {
            "bbox": f"{minx},{miny},{maxx},{maxy}",
            "bboxSR": utm.to_epsg(), "imageSR": utm.to_epsg(),
            "size": f"{int((maxx - minx) / RES_M)},{int((maxy - miny) / RES_M)}",
            "format": "tiff", "pixelType": "F32", "noData": -9999,
            "interpolation": "RSP_BilinearInterpolation", "f": "image",
        }
        try:
            r = session.get(DEM_URL, params=params, timeout=180)
            r.raise_for_status()
            # a GeoTIFF starts with "II*" or "MM*". anything else is an error page
            if r.content[:3] not in (b"II*", b"MM\x00"):
                raise RuntimeError(f"not a GeoTIFF: {r.text[:200]}")
        except (requests.RequestException, RuntimeError) as e:
            print(f"{fp.asset_id}: DEM FAILED after retries ({e})")
            dem_failed.append(fp.asset_id)
        else:
            dem_path.write_bytes(r.content)
            print(f"{fp.asset_id}: DEM saved")

    # --- BFE lines ---
    bx = one_m.buffer(BFE_SEARCH_M).to_crs("EPSG:4326").total_bounds
    q = {
        "geometry": ",".join(map(str, bx)), "geometryType": "esriGeometryEnvelope",
        "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
        "outFields": "ELEV,LEN_UNIT,V_DATUM", "outSR": 4326, "f": "geojson",
    }
    try:
        r = session.get(f"{NFHL_URL}/{BFE_LAYER}/query", params=q, timeout=180)
        r.raise_for_status()
        payload = r.json()
        # ArcGIS sometimes returns HTTP 200 with an error inside the JSON
        if "error" in payload:
            raise RuntimeError(payload["error"])
    except (requests.RequestException, ValueError, RuntimeError) as e:
        print(f"{fp.asset_id}: BFE query FAILED after retries ({e})")
        bfe_failed.append(fp.asset_id)
    else:
        features = payload.get("features", [])
        if features:
            piece = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
            piece["asset_id"] = fp.asset_id
            bfe_pieces.append(piece)
        print(f"{fp.asset_id}: {len(features)} BFE lines")

    time.sleep(PAUSE_S)

# only write the BFE file when every query worked. a partial file would quietly
# send some properties back to the zone assumption in notebook 07
if not bfe_failed:
    if bfe_pieces:
        bfe_lines = gpd.GeoDataFrame(pd.concat(bfe_pieces, ignore_index=True), crs="EPSG:4326")
    else:
        bfe_lines = gpd.GeoDataFrame(
            columns=["ELEV", "LEN_UNIT", "V_DATUM", "asset_id", "geometry"],
            geometry="geometry", crs="EPSG:4326",
        )
    bfe_lines.to_file(fema_dir / "bfe_lines.geojson", driver="GeoJSON")
    print(f"Saved {len(bfe_lines)} BFE lines")

if dem_failed or bfe_failed:
    print(f"\nDEM failures: {dem_failed}\nBFE failures: {bfe_failed}")
    print("The servers are busy. Rerun the script later; finished DEMs are skipped.")
    sys.exit(1)
print("All downloads complete")
