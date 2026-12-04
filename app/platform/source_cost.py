"""Optional reference electricity-cost scenarios from imported China TOU data.

This is *not* verified utility procurement expenditure. Unlike customer tariffs,
these calculations have no service fee and do not modify recorded payments.
For session-level readings, energy is assumed uniform across connected time.
The source's 23:59 endpoint is normalized to 24:00 by the importer/tariff code.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from app.platform import tariffs as T


SOURCE = "Time-of-use_Price.csv"
METHOD = ("ESTIMATED — each session's energy is assumed uniform across its recorded connection duration; "
          "each portion is priced at the imported CNY/kWh time-of-use rate. The source does not provide "
          "within-session metered energy or a verified electricity procurement contract.")


def reference_tariff(workspace: str) -> Optional[dict]:
    """Build a *non-activated*, zero-service-fee reference from the imported schedule."""
    # Delayed import avoids a cycle with config_store and source providers.
    from app.platform import config_store as C
    rows = C.tou_reference(workspace)
    if not rows:
        return None
    return {"mode": "IMPORTED_TOU", "currency": "CNY",
            "definition": T.normalize("IMPORTED_TOU", {}, "CNY", rows)}


def session_estimate(tariff: dict, start: datetime, end: datetime, energy_kwh: float) -> float:
    """Rate time-overlap and energy, not session-start rate only; CNY."""
    charge, _exact = T.session_charge(tariff, start, end, float(energy_kwh or 0))
    return charge


def disclosure(tariff: dict) -> dict:
    periods = tariff["definition"]["periods"]
    return {"label": "SOURCE TARIFF ESTIMATE", "currency": "CNY", "source": SOURCE,
            "verified_procurement_cost": False, "method": METHOD,
            "min_rate_cny_per_kwh": min(p["price"] for p in periods),
            "max_rate_cny_per_kwh": max(p["price"] for p in periods),
            "periods": [{"start": p["start"], "end": p["end"], "price_cny_per_kwh": p["price"]} for p in periods],
            "note": "Reference electricity expense scenario, NOT actual utility expenditure. "
                    "Recorded source electricity-charge fields are customer billing items, not verified supplier invoices."}
