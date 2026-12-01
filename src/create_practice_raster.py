import numpy as np
import rasterio
from rasterio.transform import from_origin
from pathlib import Path

# Create a 100 x 100 grid of elevation values.
# Each cell represents 0.01 degrees of longitude/latitude.
rows = 100
cols = 100

elevation = np.zeros((rows, cols), dtype="float32")

# Create a simple artificial elevation surface.
# Elevation increases from west to east and south to north.
for row in range(rows):
    for col in range(cols):
        elevation[row, col] = 50 + (99 - row) * 0.5 + col * 0.3

# Geographic bounds:
# left longitude = -75
# top latitude = 43
# cell size = 0.01 degrees
transform = from_origin(
    west=-75.0,
    north=43.0,
    xsize=0.01,
    ysize=0.01
)
# This tells rasterio: 
# the top-left corner of the raster is at longitude -75, latitude 43, and each cell is 0.01 degrees wide and 0.01 degrees tall.
# The raster covers:
# longitude: -75.00 → -74.00
# latitude: 42.00 → 43.00
# because 100 cells × 0.01 degrees = 1 degree
output_path = "data/raw/practice_elevation.tif"

with rasterio.open(
    output_path,
    "w",
    driver="GTiff",
    height=rows,
    width=cols,
    count=1, # means the raster has one band, which means one layer of values
    # ex: if the raster is just for elevation, band 1 = elevation
    dtype=elevation.dtype,
    crs="EPSG:4326",
    transform=transform,
) as dst:
    dst.write(elevation, 1)

print(f"Created {output_path}")