"""Mall Use Case (Simulated): fixed identifiers, illustrative defaults and settings validation."""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

ORG = "MALL"
SITE_ID = "MALL_SIM_SITE"
SOURCE_ID = "MALL_SESSION_SIMULATOR"
WORKSPACE_NAME = "Mall Use Case (Simulated)"
DATA_LABEL = "SIMULATED — fictional commercial charging facility (not a real mall, not real hardware)"
ZONE = ZoneInfo("Asia/Dubai")
HISTORY_START = datetime(2026, 6, 15, 0, 0, tzinfo=ZONE)       # first simulated interval starts here (local midnight)
HISTORY_DAYS = 105                                             # 90–120 days of reproducible history
DEFAULT_SEED = 20261026


@dataclass(frozen=True)
class ChargerSpec:
    charger_id: str
    kind: str            # "AC" | "DC"
    rated_kw: float
    connectors: int = 1

    @property
    def connector_ids(self) -> list[str]:
        return [f"{self.charger_id}-C{i + 1}" for i in range(self.connectors)]

    def as_dict(self) -> dict[str, Any]:
        return {"charger_id": self.charger_id, "kind": self.kind, "type_label": "AC" if self.kind == "AC" else "DC Fast",
                "rated_kw": self.rated_kw, "connectors": self.connectors, "connector_ids": self.connector_ids,
                "evidence": "SIMULATION ASSUMPTION", "note": "Fictional charger used to demonstrate EVision; not verified equipment."}


CHARGERS: tuple[ChargerSpec, ...] = (
    ChargerSpec("MALL-01", "AC", 22.0),
    ChargerSpec("MALL-02", "AC", 22.0),
    ChargerSpec("MALL-03", "AC", 22.0),
    ChargerSpec("MALL-04", "AC", 22.0),
    ChargerSpec("MALL-05", "DC", 60.0),
    ChargerSpec("MALL-06", "DC", 60.0),
)
CHARGER_IDS = tuple(c.charger_id for c in CHARGERS)
BY_ID = {c.charger_id: c for c in CHARGERS}
SITE_LIMIT_KW = 150.0
NAMEPLATE_KW = sum(c.rated_kw for c in CHARGERS)        # 208 kW

EXAMPLE_LABEL = "EXAMPLE — fictional value for the simulated mall; not a verified UAE tariff, quote or cost"

DEFAULT_SETTINGS: dict[str, Any] = {
    # money (AED)
    "customer_price_aed_per_kwh": 1.25,
    "purchase_tariff_aed_per_kwh": 0.40,
    "session_fee_aed": 0.0,
    "demand_charge_aed_per_kw_month": None,          # applied only when explicitly configured
    "om_cost_aed_per_charger_month": None,           # optional operating & maintenance (scenario analysis)
    "other_fixed_cost_aed_per_month": None,
    # infrastructure (illustrative)
    "site_limit_kw": SITE_LIMIT_KW,
    # emissions (hypothetical)
    "emission_factor_kg_per_kwh": 0.243,
    "emission_factor_year": 2024,
    "emission_factor_source": ("HYPOTHETICAL ASSUMPTION — the fictional mall is assumed to draw UAE-grid electricity; "
                               "EWEC 2024 reference value used as an assumption, not a measured or site-specific factor"),
    # expansion appraisal (illustrative, editable)
    "capex_ac_charger_aed": 25000.0,
    "capex_dc_charger_aed": 180000.0,
    "grid_upgrade_aed_per_kw": 1200.0,
    "om_pct_of_capex_per_year": 0.05,
    "asset_life_years": 8,
    "discount_rate": 0.06,
    "lost_demand_threshold": 0.05,                   # share of arrivals turned away that triggers expansion review
}

LABELS = {
    "customer_price_aed_per_kwh": "Customer charging price (AED/kWh)",
    "purchase_tariff_aed_per_kwh": "Electricity purchase tariff (AED/kWh)",
    "session_fee_aed": "Session fee (AED per session)",
    "demand_charge_aed_per_kw_month": "Demand charge (AED per kW of monthly peak) — only if configured",
    "om_cost_aed_per_charger_month": "Operating & maintenance (AED per charger per month) — optional",
    "other_fixed_cost_aed_per_month": "Other fixed costs (AED per month) — optional",
    "site_limit_kw": "Shared site power limit (kW)",
    "emission_factor_kg_per_kwh": "Emissions factor (kg CO₂e/kWh) — hypothetical",
}


class SettingsError(ValueError):
    pass


def validate_settings(values: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(DEFAULT_SETTINGS)
    for k, v in (values or {}).items():
        if k not in DEFAULT_SETTINGS:
            raise SettingsError(f"Unknown setting: {k}")
        out[k] = v

    def num(key, lo, hi, allow_none=False, integer=False):
        v = out[key]
        if v is None:
            if allow_none:
                return
            raise SettingsError(f"{key} is required")
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise SettingsError(f"{key} must be a number") from None
        if not math.isfinite(f) or not (lo <= f <= hi):
            raise SettingsError(f"{key} must be between {lo} and {hi}")
        out[key] = int(f) if integer else f

    num("customer_price_aed_per_kwh", 0.0, 20.0)
    num("purchase_tariff_aed_per_kwh", 0.0, 20.0)
    num("session_fee_aed", 0.0, 500.0)
    num("demand_charge_aed_per_kw_month", 0.0, 1000.0, allow_none=True)
    num("om_cost_aed_per_charger_month", 0.0, 100000.0, allow_none=True)
    num("other_fixed_cost_aed_per_month", 0.0, 10_000_000.0, allow_none=True)
    num("site_limit_kw", 10.0, 2000.0)
    num("emission_factor_kg_per_kwh", 0.0, 2.0)
    num("emission_factor_year", 1990, 2100, integer=True)
    num("capex_ac_charger_aed", 0.0, 10_000_000.0, allow_none=True)
    num("capex_dc_charger_aed", 0.0, 10_000_000.0, allow_none=True)
    num("grid_upgrade_aed_per_kw", 0.0, 1_000_000.0, allow_none=True)
    num("om_pct_of_capex_per_year", 0.0, 1.0)
    num("asset_life_years", 1, 40, integer=True)
    num("discount_rate", 0.0, 0.5)
    num("lost_demand_threshold", 0.0, 1.0)
    if not isinstance(out["emission_factor_source"], str) or not out["emission_factor_source"].strip():
        raise SettingsError("emission_factor_source is required")
    out["emission_factor_source"] = out["emission_factor_source"].strip()[:400]
    return out


def utc(v) -> datetime:
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc)
