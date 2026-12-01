# Flood Risk & Reinsurance Pricing for a Real Estate Portfolio

An end-to-end Python pipeline that estimates flood losses for a 12-property, ~$1.66B commercial real estate portfolio in the Northeast US, prices a reinsurance layer on those losses, and tests how both change under 2050 sea-level rise.

It uses public FEMA flood maps and USGS elevation data. The portfolio itself is simulated (see [Data](#data)).

## Key results

| Scenario | Expected annual loss | 1-in-100 year loss | $25M xs $3M layer premium | Rate on line |
|---|---|---|---|---|
| Today | $1.22M | $15.8M | $1.74M | 7.0% |
| 2050, +1 ft sea-level rise | $1.38M (+12%) | $17.3M | $1.95M | 7.8% |
| 2050, +2 ft sea-level rise | $1.67M (+37%) | $20.2M | $2.33M | 9.3% |

- **7 of 12 properties** touch FEMA's high-risk flood zone (the Special Flood Hazard Area), holding **31% of portfolio value**.
- Switching from generic flood depths to real elevation data significantly changed individual property losses: one inland distribution center's expected loss nearly tripled ($270K → $788K), while a coastal logistics center's dropped by about 75%, due to properties sitting above or below local flood heights.
- Modeling losses as correlated across nearby properties, as happens when one storm hits several properties at once, pushes the 1-in-100 year portfolio loss from $13.6M to $19.0M (zone-based model, notebook 06).

**Terms used above:**
- **Expected annual loss (EAL):** average flood loss per year over the long run.
- **1-in-100 year loss:** a large loss that is only estimated a 1% chance of happening in a given year.
- **"$25M xs $3M" layer:** reinsurance that pays portfolio losses above $3M, up to $25M more.
- **Rate on line:** percentage ratio of an insurance premium to its limit, giving how much an insurer pays per dollar of protection

![EP curve by sea-level scenario](outputs/slr_ep_curve.png)
![Port Newark footprint over FEMA flood zones](outputs/p004_flood_zones.png)
![Expected annual loss: zone assumption vs measured depth](outputs/eal_zone_vs_dem.png)

## How it works

1. **Portfolio:** 12 properties with building footprints, values, and floor counts ([`create_portfolio.py`](src/create_portfolio.py))
2. **Flood zones:** footprints intersected with FEMA's National Flood Hazard Layer to find each property's flood risk class ([notebook 05](notebooks/05_fema_flood_exposure.ipynb))
3. **Losses from zone assumptions:** flood depths assumed from each FEMA zone, turned into damage with depth-damage curves by property type, then into EAL, a loss curve, and a layer price ([notebook 06](notebooks/06_flood_depth.ipynb))
4. **Losses from real depths:** flood depth = FEMA's 1-in-100 flood height minus USGS ground elevation, measured on every ~1 m cell under each building, then losses rerun ([notebook 07](notebooks/07_real_flood_depths.ipynb))
5. **Sea-level rise:** coastal flood levels raised by 1 and 2 ft, then losses and pricing rerun ([notebook 08](notebooks/08_sea_rise_scenarios.ipynb))

The loss and pricing code shared by notebooks 06–08 is in [`src/flood_model.py`](src/flood_model.py). It includes a 200,000-year simulation in which properties in the same region tend to flood in the same years.

Notebooks 01–04 cover the geospatial groundwork: point and polygon geometry, raster data, and zonal statistics (summarizing a raster's values over each footprint).

More detail is in [docs/methodology.md](docs/methodology.md).

## Data

| Data | Source |
|---|---|
| Portfolio register and footprints | Simulated: fictional owner, approximate real locations, footprints drawn by script |
| Flood zones and Base Flood Elevations | [FEMA National Flood Hazard Layer](https://www.fema.gov/flood-maps/national-flood-hazard-layer) |
| Ground elevation | [USGS 3DEP](https://www.usgs.gov/3d-elevation-program), 1 m bare-earth |

## Setup

```bash
conda create -n geospatial python=3.12
conda activate geospatial
pip install -r requirements.txt
```

The FEMA and elevation files are too large for the repo, so download them before running notebooks 05–08 (you can run from the project root):

```bash
python src/create_portfolio.py       # portfolio register + footprints (already included)
python src/get_fema_flood_data.py    # FEMA flood zones  -> data/raw/fema/
python src/get_elevation_data.py     # USGS elevation + FEMA BFE lines -> data/raw/elevation/, data/raw/fema/
```

Then run the notebooks in order. Results are saved to `data/processed/`.

## Limitations

- The portfolio is simulated, and the damage curves are illustrative, not calibrated to claims data.
- FEMA publishes flood heights only for the 1-in-100 year flood, so heights for other return periods use an assumed slope.
- One high-risk property (P003) has no published FEMA flood height nearby, so it keeps the zone-based assumption.
- Sea-level rise amounts are round illustrative numbers. Storm frequency and rainfall are unchanged.
- Only building damage is modeled. Contents, business interruption, and policy deductibles are not.
- When pricing the layer, the model uses each year's total losses (annual aggregate) instead of per occurrence.

## Next steps

- Use local NOAA sea-level rise projections instead of round numbers
- Add pluvial (heavy-rain) flooding for inland properties
- Price several layer structures side by side
- Simulate individual storms so the layer can be priced per occurrence (the market standard) instead of on annual aggregate losses

## Project structure

```
├── data/
│   ├── raw/           # portfolio inputs; FEMA + elevation downloads (gitignored)
│   └── processed/     # model outputs (EAL, loss curves, layer pricing)
├── docs/              # methodology
├── notebooks/         # 01–08, run in order
├── outputs/           # exported charts
└── src/               # data download scripts + shared flood model
```
