"""Small, deterministic sustainability calculations used by EVision."""

from __future__ import annotations

import math
from typing import Iterable, Mapping


# Illustrative values only. They are intentionally identified as demo data and
# must be replaced with measured or authoritative site-specific factors.
DEFAULT_DEMO_GRID_SOURCES = (
    {"source_name": "Solar (demo)", "share_percent": 20.0, "emission_factor_kgco2e_per_kwh": 0.05},
    {"source_name": "Natural gas (demo)", "share_percent": 55.0, "emission_factor_kgco2e_per_kwh": 0.42},
    {"source_name": "Coal (demo)", "share_percent": 5.0, "emission_factor_kgco2e_per_kwh": 0.82},
    {"source_name": "Other / imported (demo)", "share_percent": 20.0, "emission_factor_kgco2e_per_kwh": 0.40},
)


def validate_grid_mix(
    sources: Iterable[Mapping], tolerance_percent: float = 1.0
) -> list[dict]:
    """Normalize source entries and require shares to total approximately 100%."""
    if not math.isfinite(float(tolerance_percent)) or tolerance_percent < 0:
        raise ValueError("Grid-mix tolerance must be a finite non-negative number")
    normalized = []
    names = set()
    for source in sources:
        name = str(source.get("source_name", "")).strip()
        share = float(source.get("share_percent", -1))
        factor = float(source.get("emission_factor_kgco2e_per_kwh", -1))
        if not name:
            raise ValueError("Every energy source needs a name")
        if name.casefold() in names:
            raise ValueError(f"Energy source names must be unique: {name}")
        names.add(name.casefold())
        if not math.isfinite(share) or not math.isfinite(factor):
            raise ValueError("Shares and emission factors must be finite numbers")
        if share < 0 or factor < 0:
            raise ValueError("Shares and emission factors must be non-negative")
        normalized.append({
            "source_name": name,
            "share_percent": share,
            "emission_factor_kgco2e_per_kwh": factor,
        })
    if not normalized:
        raise ValueError("At least one energy source is required")
    total = sum(row["share_percent"] for row in normalized)
    if abs(total - 100.0) > tolerance_percent:
        raise ValueError(
            f"Energy source shares total {total:.3f}%; they must total "
            f"100% ± {tolerance_percent:.3f}%"
        )
    # Remove small rounding drift while preserving the ratios entered.
    if total and total != 100.0:
        scale = 100.0 / total
        for row in normalized:
            row["share_percent"] = round(row["share_percent"] * scale, 6)
    return normalized


def weighted_emission_factor(sources: Iterable[Mapping]) -> float:
    """Return Σ(share × factor), with share expressed as a percentage."""
    rows = list(sources)
    shares = [float(row["share_percent"]) for row in rows]
    factors = [float(row["emission_factor_kgco2e_per_kwh"]) for row in rows]
    if any(not math.isfinite(value) or value < 0 for value in shares + factors):
        raise ValueError("Grid shares and emission factors must be finite and non-negative")
    total = sum(shares)
    if not rows or abs(total - 100.0) > 1.000001:
        raise ValueError("Grid mix must contain shares totaling approximately 100%")
    return sum(
        (share / 100.0) * factor
        for share, factor in zip(shares, factors)
    )


def calculate_emissions(energy_kwh: float, emission_factor: float) -> float:
    """Calculate kg CO2e; inputs must be finite and non-negative."""
    energy = float(energy_kwh)
    factor = float(emission_factor)
    if not math.isfinite(energy) or not math.isfinite(factor):
        raise ValueError("Energy and emission factor must be finite numbers")
    if energy < 0 or factor < 0:
        raise ValueError("Energy and emission factor must be non-negative")
    return energy * factor


def energy_increment(
    current_energy_kwh: float,
    previous_energy_kwh: float | None,
    energy_kind: str,
) -> tuple[float, str | None]:
    """Convert incremental or cumulative meter readings to a non-duplicating increment."""
    current = float(current_energy_kwh)
    if not math.isfinite(current) or current < 0:
        raise ValueError("Energy must be non-negative")
    if energy_kind == "incremental":
        return current, None
    if energy_kind != "cumulative":
        raise ValueError("energy_kind must be 'incremental' or 'cumulative'")
    if previous_energy_kwh is None:
        return current, "First cumulative reading for this session; counted from zero."
    previous = float(previous_energy_kwh)
    if not math.isfinite(previous):
        raise ValueError("Previous energy must be finite")
    if current < previous:
        return 0.0, "Cumulative meter decreased; increment set to zero pending reset review."
    return current - previous, None
