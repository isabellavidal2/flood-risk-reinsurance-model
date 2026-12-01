"""Flood loss model shared by notebooks 06 and 07."""
import numpy as np
import pandas as pd
from scipy.stats import norm

# ---- zone-based hazard assumption (notebook 06, unchanged) ----
HAZARD = pd.DataFrame({
    "risk_class":   ["High (A / SFHA)", "Moderate (shaded X)", "Minimal (X)"],
    "start_rp":     [20, 100, 500],
    "ref_rp":       [100, 500, 1000],
    "ref_depth_ft": [3.0, 1.5, 1.0],
}).set_index("risk_class")
MAX_DEPTH_FT = 12.0

def flood_depth(return_period, risk_class):
    h = HAZARD.loc[risk_class]
    rp = np.asarray(return_period, dtype=float)
    depth = h["ref_depth_ft"] * np.log(rp / h["start_rp"]) / np.log(h["ref_rp"] / h["start_rp"])
    return np.clip(depth, 0, MAX_DEPTH_FT)

# ---- vulnerability (unchanged) ----
DEPTHS_FT = [0, 0.5, 1, 2, 3, 4, 6, 8, 10, 12]
DAMAGE_CURVES = {
    "Office":       [0, .05, .10, .17, .23, .28, .35, .40, .44, .47],
    "Multifamily":  [0, .08, .13, .20, .26, .31, .39, .45, .49, .52],
    "Industrial":   [0, .03, .07, .12, .17, .21, .28, .33, .37, .40],
    "Retail":       [0, .07, .14, .22, .29, .35, .43, .49, .53, .56],
    "Self Storage": [0, .04, .08, .14, .19, .23, .30, .35, .39, .42],
}
EXPOSED_FLOORS = 2

def damage_ratio(depth_ft, property_type):
    return np.interp(depth_ft, DEPTHS_FT, DAMAGE_CURVES[property_type])

def load_properties(exposure_path, portfolio_path):
    """Notebook 06 Part 1 + value at risk, as one function."""
    exposure = pd.read_csv(exposure_path)
    portfolio = pd.read_csv(portfolio_path)
    props = exposure.merge(portfolio[["asset_id", "floors"]], on="asset_id",
                           how="left", validate="one_to_one")
    props["exposed_share"] = np.minimum(1, EXPOSED_FLOORS / props["floors"])
    props["value_at_risk"] = props["property_value"] * props["exposed_share"]
    return props

def zone_based_loss(row, return_period):
    """Notebook 06's property_loss, renamed so it's clear which hazard model it uses."""
    ptype = row["property_type"]
    if row["in_sfha"]:
        share = row["pct_footprint_in_sfha"]
        dr = (share * damage_ratio(flood_depth(return_period, "High (A / SFHA)"), ptype)
              + (1 - share) * damage_ratio(flood_depth(return_period, "Moderate (shaded X)"), ptype))
    else:
        dr = damage_ratio(flood_depth(return_period, row["worst_risk_class"]), ptype)
    return row["value_at_risk"] * dr

# ---- EAL, simulation, pricing (same maths, loss function passed in) ----
AEP_GRID = np.logspace(-5, 0, 20_001)

def expected_annual_loss(row, loss_fn):
    return np.trapezoid(loss_fn(row, 1 / AEP_GRID), AEP_GRID)

def simulate_annual_losses(props, loss_fn, n_years, rho_within, rho_across, seed):
    rng = np.random.default_rng(seed)
    region_codes, region_names = pd.factorize(props["region"])
    northeast = rng.standard_normal((n_years, 1))
    regional = rng.standard_normal((n_years, len(region_names)))
    own = rng.standard_normal((n_years, len(props)))
    z = (np.sqrt(rho_across) * northeast
         + np.sqrt(rho_within - rho_across) * regional[:, region_codes]
         + np.sqrt(1 - rho_within) * own)
    return_period = 1 / norm.sf(z)
    losses = np.column_stack([loss_fn(row, return_period[:, i])
                              for i, (_, row) in enumerate(props.iterrows())])
    return pd.DataFrame(losses, columns=props["asset_id"])

def price_layer(losses, attachment, limit, risk_load_k=0.3, expense_ratio=0.15):
    layer_loss = np.clip(losses - attachment, 0, limit)
    el, sd = layer_loss.mean(), layer_loss.std()
    premium = (el + risk_load_k * sd) / (1 - expense_ratio)
    return {
        "layer": f"${limit/1e6:,.0f}M xs ${attachment/1e6:,.0f}M",
        "attachment": attachment, "limit": limit,
        "prob_attach": (losses > attachment).mean(),
        "prob_exhaust": (losses >= attachment + limit).mean(),
        "expected_loss": el, "std_dev": sd, "premium": premium,
        "loss_on_line": el / limit, "rate_on_line": premium / limit, "multiple": premium / el,
    }
