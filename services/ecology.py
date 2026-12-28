"""Scientifically Documented Ecosystem, Carbon, CO2 & Oxygen Estimation Engine.

Distinguishes clearly between:
  1. Cumulative Carbon / CO2 Equivalent Stored (standing stock in current biomass)
  2. Modeled Annual CO2 Sequestration (yearly net increment estimate for living trees)
  3. Estimated Annual Oxygen Production (stoichiometric estimate from annual net C uptake)

Primary peer-reviewed & institutional references:
  - Chave, J. et al. (2014). Improved allometric models to estimate the aboveground
    biomass of tropical trees. Global Change Biology, 20(10), 3177–3190.
    https://doi.org/10.1111/gcb.12629
  - Mokany, K., Raison, R. J., & Prokushkin, A. S. (2006). Critical analysis of
    root:shoot ratios in terrestrial biomes. Global Change Biology, 12(1), 84–96.
    https://doi.org/10.1111/j.1365-2486.2005.001043.x
  - IPCC (2006). Guidelines for National Greenhouse Gas Inventories, Volume 4 (AFOLU),
    Chapter 4 (Forest Land): default carbon fraction CF = 0.47.
    https://www.ipcc-nggip.iges.or.jp/public/2006gl/vol4.html
  - Nowak, D. J., Hoehn, R., & Crane, D. E. (2007). Oxygen production by urban trees
    in the United States. Arboriculture & Urban Forestry, 33(3), 220–226.
    https://doi.org/10.48044/jauf.2007.026
"""

from __future__ import annotations

import math
from typing import Any

# Default tropical broadleaf parameters (documented in METHODOLOGY_DOCS).
DEFAULT_WOOD_DENSITY_G_CM3 = 0.60  # g/cm3 fallback when species value is unknown
ROOT_TO_SHOOT_RATIO = 0.24         # Mokany et al. (2006) / IPCC (2006) tropical moist default
CARBON_FRACTION = 0.47             # IPCC (2006) Vol. 4 Ch. 4 default dry-biomass carbon fraction
CO2_PER_C_RATIO = 44.0 / 12.0      # Molecular weight ratio CO2 / C = 3.6667
O2_PER_C_RATIO = 32.0 / 12.0       # Stoichiometric net O2 / C = 2.6667 (Nowak et al., 2007)
O2_PER_CO2_RATIO = 32.0 / 44.0     # Equivalent: 0.7273 kg O2 per kg CO2 net sequestered

# Modeled radial DBH increment (cm/year) by generalized growth-rate class.
# Note: Urban trees grow slower in compacted soils and older trees taper off.
GROWTH_RATE_DBH_CM_YR: dict[str, float] = {
    "fast": 1.15,
    "medium": 0.75,
    "slow": 0.45,
}
GROWTH_RATE_HEIGHT_M_YR: dict[str, float] = {
    "fast": 0.55,
    "medium": 0.35,
    "slow": 0.22,
}

# Statuses considered non-living for active annual uptake calculations.
NON_LIVING_KEYWORDS = ("dry / dead", "dead", "lost / removed", "no more", "removed", "fallen")

# Indicative health attenuation multiplier for modeled *annual* uptake only.
HEALTH_ANNUAL_UPTAKE_FACTOR: dict[str, float] = {
    "healthy": 1.0,
    "needs attention": 0.65,
    "critical": 0.25,
    "critical / dry": 0.25,
    "dry / dead": 0.0,
    "lost / removed": 0.0,
    "no more (removed/fallen)": 0.0,
}

METHODOLOGY_DOCS: dict[str, Any] = {
    "title": "Biomass, Carbon Stock, Annual CO2 Sequestration & Oxygen Estimation Methodology",
    "important_distinctions": [
        "Total CO2 Equivalent Stored (kg CO2e) represents cumulative carbon locked in a tree's standing biomass over its lifetime — it is NOT the amount absorbed per year.",
        "Estimated Annual CO2 Sequestration (kg CO2/yr) is a modeled yearly net biomass increment estimate based on DBH growth-rate class, current size, and health status.",
        "Estimated Annual Oxygen Production (kg O2/yr) is derived stoichiometrically from modeled annual net carbon uptake (Nowak et al., 2007) — it is NOT a direct gas-exchange sensor measurement, and Earth's atmosphere already contains a large oxygen reserve.",
        "A newly planted sapling does NOT immediately replace the stored carbon, canopy shade, or ecological habitat of a mature lost tree; recovery typically spans 10–25+ years.",
    ],
    "equations": [
        {
            "metric": "Diameter at Breast Height (DBH)",
            "formula": "DBH (cm) = Girth_at_1.3m (cm) / π ;   DBH (m) = DBH (cm) / 100",
            "notes": "Assumes an approximately circular stem cross-section at 1.3 m height.",
        },
        {
            "metric": "Above-Ground Biomass (AGB)",
            "formula": "AGB (kg) = 0.0673 × (ρ × DBH_cm² × H_m)^0.976",
            "notes": "Chave et al. (2014) Eq. 4 pantropical model; ρ = wood specific gravity (g/cm³), defaulting to 0.60 g/cm³ when a species-specific value is not curated.",
        },
        {
            "metric": "Below-Ground Biomass (BGB)",
            "formula": "BGB (kg) = 0.24 × AGB (kg)",
            "notes": "IPCC (2006) / Mokany et al. (2006) tropical broadleaf default root-to-shoot ratio R = 0.24 (published tropical values typically range 0.20–0.28).",
        },
        {
            "metric": "Total Dry Biomass",
            "formula": "Total Biomass (kg) = AGB + BGB",
            "notes": "Combined dry-weight estimate excluding leaf litter and soil organic carbon.",
        },
        {
            "metric": "Cumulative Carbon Stored",
            "formula": "Carbon Stored (kg C) = 0.47 × Total Biomass (kg)",
            "notes": "IPCC (2006) Vol. 4 default carbon fraction CF = 0.47 kg C per kg dry biomass.",
        },
        {
            "metric": "Cumulative CO2 Equivalent Stored",
            "formula": "CO2e Stored (kg CO2e) = Carbon Stored (kg C) × (44 / 12)",
            "notes": "Converts elemental carbon stock into equivalent CO2 mass (× 3.6667).",
        },
        {
            "metric": "Modeled Annual CO2 Sequestration",
            "formula": "Annual CO2 (kg/yr) = [CO2e(DBH+ΔD, H+ΔH) − CO2e(DBH, H)] × health_factor × senescence_taper",
            "notes": "Uses generalized growth-rate class increments (slow: 0.45, medium: 0.75, fast: 1.15 cm DBH/yr). Set to 0 kg/yr for Dry/Dead or Lost/Removed trees. Indicative estimate only.",
        },
        {
            "metric": "Estimated Annual O2 Production",
            "formula": "Annual O2 (kg/yr) = Annual C sequestered (kg/yr) × (32 / 12) = Annual CO2 × (32 / 44)",
            "notes": "Net photosynthetic stoichiometry per Nowak, Hoehn & Crane (2007). Indicative estimate only — not a direct instrument measurement.",
        },
    ],
    "references": [
        {
            "citation": "Chave, J. et al. (2014). Improved allometric models to estimate the aboveground biomass of tropical trees. Global Change Biology, 20(10), 3177–3190.",
            "url": "https://doi.org/10.1111/gcb.12629",
        },
        {
            "citation": "Mokany, K., Raison, R. J., & Prokushkin, A. S. (2006). Critical analysis of root:shoot ratios in terrestrial biomes. Global Change Biology, 12(1), 84–96.",
            "url": "https://doi.org/10.1111/j.1365-2486.2005.001043.x",
        },
        {
            "citation": "IPCC (2006). Guidelines for National Greenhouse Gas Inventories, Vol. 4 (AFOLU), Chapter 4: Forest Land.",
            "url": "https://www.ipcc-nggip.iges.or.jp/public/2006gl/vol4.html",
        },
        {
            "citation": "Nowak, D. J., Hoehn, R., & Crane, D. E. (2007). Oxygen production by urban trees in the United States. Arboriculture & Urban Forestry, 33(3), 220–226.",
            "url": "https://doi.org/10.48044/jauf.2007.026",
        },
    ],
}


def _safe_pos_float(value: Any) -> float:
    try:
        parsed = float(value)
        if not math.isfinite(parsed) or parsed < 0:
            return 0.0
        return parsed
    except (ValueError, TypeError):
        return 0.0


def _health_uptake_factor(health_status: str | None) -> float:
    s = (health_status or "Healthy").strip().lower()
    if s in HEALTH_ANNUAL_UPTAKE_FACTOR:
        return HEALTH_ANNUAL_UPTAKE_FACTOR[s]
    if any(k in s for k in NON_LIVING_KEYWORDS):
        return 0.0
    if "critical" in s:
        return 0.25
    if "attention" in s:
        return 0.65
    return 1.0


def _raw_biomass_from_dbh_cm(dbh_cm: float, height_m: float, wood_density: float) -> tuple[float, float, float, float, float]:
    if dbh_cm <= 0 or height_m <= 0:
        return 0.0, 0.0, 0.0, 0.0, 0.0
    rho = wood_density if (0.15 <= wood_density <= 1.35) else DEFAULT_WOOD_DENSITY_G_CM3
    agb_kg = 0.0673 * ((rho * (dbh_cm ** 2) * height_m) ** 0.976)
    bgb_kg = ROOT_TO_SHOOT_RATIO * agb_kg
    total_biomass_kg = agb_kg + bgb_kg
    carbon_stored_kg = CARBON_FRACTION * total_biomass_kg
    co2_stored_kg = carbon_stored_kg * CO2_PER_C_RATIO
    return agb_kg, bgb_kg, total_biomass_kg, carbon_stored_kg, co2_stored_kg


def calculate_ecosystem_metrics(
    girth_cm: Any,
    height_m: Any,
    wood_density: float | None = None,
    growth_rate: str = "medium",
    health_status: str = "Healthy",
) -> dict[str, Any]:
    """Compute documented standing biomass/carbon stock plus modeled annual CO2 & O2."""
    girth = _safe_pos_float(girth_cm)
    height = _safe_pos_float(height_m)
    rho = (
        float(wood_density)
        if wood_density is not None and 0.15 <= float(wood_density) <= 1.35
        else DEFAULT_WOOD_DENSITY_G_CM3
    )
    rho_is_default = wood_density is None or not (0.15 <= float(wood_density) <= 1.35)

    dbh_cm = girth / math.pi
    dbh_m = dbh_cm / 100.0

    agb_kg, bgb_kg, total_biomass_kg, carbon_stored_kg, co2_stored_kg = _raw_biomass_from_dbh_cm(
        dbh_cm, height, rho
    )

    # Modeled annual increment (only for living trees).
    rate_key = (growth_rate or "medium").strip().lower()
    if rate_key not in GROWTH_RATE_DBH_CM_YR:
        rate_key = "medium"

    health_factor = _health_uptake_factor(health_status)
    # Mature/very large stems gradually taper radial growth rate.
    senescence_taper = 1.0 if dbh_cm <= 45 else (0.72 if dbh_cm <= 80 else 0.48)
    # Young saplings grow slower in height-volume terms early on.
    sapling_factor = 0.7 if dbh_cm < 8 else 1.0

    annual_co2_kg = 0.0
    annual_carbon_kg = 0.0
    annual_o2_kg = 0.0
    if dbh_cm > 0 and height > 0 and health_factor > 0:
        d_dbh = GROWTH_RATE_DBH_CM_YR[rate_key] * senescence_taper * sapling_factor
        d_h = GROWTH_RATE_HEIGHT_M_YR[rate_key] * senescence_taper * (0.35 if height >= 18 else 0.75)
        _, _, _, next_c, next_co2 = _raw_biomass_from_dbh_cm(dbh_cm + d_dbh, height + d_h, rho)
        # Keep annual uptake within realistic urban bounds (sanity cap).
        annual_carbon_kg = max(0.0, min(140.0, (next_c - carbon_stored_kg) * health_factor))
        annual_co2_kg = annual_carbon_kg * CO2_PER_C_RATIO
        annual_o2_kg = annual_carbon_kg * O2_PER_C_RATIO

    return {
        "dbh_cm": round(dbh_cm, 2),
        "dbh_m": round(dbh_m, 4),
        "wood_density": round(rho, 2),
        "wood_density_is_default": rho_is_default,
        "growth_rate": rate_key,
        "agb_kg": round(agb_kg, 2),
        "bgb_kg": round(bgb_kg, 2),
        "total_biomass_kg": round(total_biomass_kg, 2),
        "carbon_stored_kg": round(carbon_stored_kg, 2),
        # Total cumulative CO2 equivalent stored in standing biomass.
        "co2_stored_kg": round(co2_stored_kg, 2),
        # Backward-compatible alias used by older templates/API callers.
        "co2_sequestered_kg": round(co2_stored_kg, 2),
        "co2_sequestered_tons": round(co2_stored_kg / 1000.0, 4),
        "co2_stored_tons": round(co2_stored_kg / 1000.0, 4),
        # Modeled yearly fluxes (NOT cumulative stored stock).
        "annual_carbon_kg": round(annual_carbon_kg, 2),
        "annual_co2_kg": round(annual_co2_kg, 2),
        "annual_o2_kg": round(annual_o2_kg, 2),
    }


def project_replacement_recovery(
    lost_co2_stored_kg: float,
    growth_rate: str = "medium",
    wood_density: float | None = None,
    years: int = 25,
) -> dict[str, Any]:
    """Project cumulative CO2e recovery curve for a newly planted sapling vs a lost mature tree.

    Demonstrates honestly that a sapling (starting ~2.5 cm DBH, ~2.0 m height) does NOT
    immediately offset a mature tree's lost biomass/carbon stock.
    """
    target = max(0.0, _safe_pos_float(lost_co2_stored_kg))
    rate_key = (growth_rate or "medium").strip().lower()
    if rate_key not in GROWTH_RATE_DBH_CM_YR:
        rate_key = "medium"
    rho = (
        float(wood_density)
        if wood_density is not None and 0.15 <= float(wood_density) <= 1.35
        else DEFAULT_WOOD_DENSITY_G_CM3
    )

    dbh = 2.5   # typical nursery sapling DBH (cm)
    h = 2.0     # typical nursery sapling height (m)
    points = []
    breakeven_year = None
    for yr in range(0, years + 1):
        _, _, _, c_kg, co2_kg = _raw_biomass_from_dbh_cm(dbh, h, rho)
        pct = round((co2_kg / target) * 100.0, 1) if target > 0 else 100.0
        if breakeven_year is None and target > 0 and co2_kg >= target:
            breakeven_year = yr
        points.append({
            "year": yr,
            "sapling_co2_kg": round(co2_kg, 1),
            "sapling_carbon_kg": round(c_kg, 1),
            "recovery_pct": min(250.0, pct),
        })
        taper = 1.0 if dbh <= 45 else 0.72
        dbh += GROWTH_RATE_DBH_CM_YR[rate_key] * taper
        h += GROWTH_RATE_HEIGHT_M_YR[rate_key] * (0.85 if h < 14 else 0.35)

    return {
        "lost_co2_stored_kg": round(target, 1),
        "growth_rate": rate_key,
        "years": years,
        "breakeven_year": breakeven_year,
        "points": points,
        "note": (
            f"A single newly planted {rate_key}-growth sapling takes approximately "
            f"{breakeven_year} years to match this lost tree's stored CO2e."
            if breakeven_year is not None
            else f"Over {years} years, a single {rate_key}-growth sapling recovers about "
            f"{points[-1]['recovery_pct']}% of this mature tree's stored CO2e — planting multiple "
            "native trees or protecting mature trees is far more effective."
        ),
    }
