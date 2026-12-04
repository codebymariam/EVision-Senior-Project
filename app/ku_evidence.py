"""KU best-available-evidence layer (v18.3).

Evidence ladder used everywhere (most to least direct):

    VERIFIED     measured or source-confirmed (facilities meters / asset sheets)
    ESTIMATED    statistical inference from available evidence
                 (model forecasts, inferred unmetered energy, allocations)
    SCENARIO     result of declared user/model assumptions
    UNKNOWN      a required fact is genuinely unknown
    UNAVAILABLE  no defensible calculation or scenario exists

This module provides:
* forecast scopes (campus / meter / charger) and how each charger's energy is evidenced;
* INFERRED monthly energy for unmetered chargers from comparable metered KU assets
  (utilisation-factor distribution, never rated kW running continuously);
* ALLOCATED estimates for chargers that share a feeder meter (SAN);
* measured vs estimated full-campus totals and data coverage;
* categorical evidence quality (HIGH / MEDIUM / LOW) with the rules that produced it;
* short-history forecasting (LOCAL vs TRANSFER-from-Main vs ABSTAIN) for short series;
* WLS hierarchical reconciliation (MinT with a diagonal validation-MSE matrix).
Nothing here writes measured data or changes the verified inventory.
"""
from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any

import numpy as np

from app.ku_monthly import add_months, hours_in_month, month_index, month_label
from app.wording import by_n, n_of

EVIDENCE_LADDER = [
    {"level": "VERIFIED", "meaning": "Measured or source-confirmed evidence (facilities meter readings, asset spreadsheets).", "tone": "healthy"},
    {"level": "ESTIMATED", "meaning": "Statistical inference from available evidence: model forecasts, inferred energy for unmetered chargers, allocations of shared meters.", "tone": "info"},
    {"level": "SCENARIO", "meaning": "Result of declared user or model assumptions (What-If, concurrency, occupancy, electrical and cost sensitivity).", "tone": "warning"},
    {"level": "UNKNOWN", "meaning": "A required fact is genuinely unknown (e.g. feeder rating, port count).", "tone": "neutral"},
    {"level": "UNAVAILABLE", "meaning": "No defensible calculation or scenario exists for this item.", "tone": "neutral"},
]

REFERENCE_MONTHS = 12          # utilisation reference window for inference
SHORT_MIN = 9                  # minimum months for a short-history estimate
SHORT_MIN_TRAIN = 6
SHORT_MAX_H = 6
SHORT_ABSTAIN_SMAPE = 60.0     # declared threshold (%): above it the short-history source ABSTAINS
SHORT_MIN_PAIRS = 6
NAMESPACE = uuid.UUID("0b8e4c7a-7d0e-4f62-9d1c-5a3f2b1e9c77")


# ============================================================================ scopes
def asset_energy_basis(campus_inv: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """How each listed asset's energy is evidenced.

    METERED_1TO1  – a meter is linked to exactly this asset BY METER NUMBER (Main): meter energy = this charger's energy.
    SHARED_METER  – the asset is mapped (by building name only) to a feeder meter, possibly shared with other assets
                    or other loads (SAN): meter-level energy only, never attributed to one charger as measured.
    UNMETERED     – no meter in any supplied source.
    """
    links: dict[str, set[str]] = {}
    evid: dict[str, str] = {}
    for r in rows:
        if r["campus"] != campus_inv["campus"] or r["scope_type"] != "METER" or not r.get("asset_id"):
            continue
        for aid in str(r["asset_id"]).split("|"):
            links.setdefault(aid, set()).add(r["scope_id"])
            evid[aid] = r.get("asset_link_evidence") or "NONE"
    meter_assets: dict[str, set[str]] = {}
    for aid, ms in links.items():
        for m in ms:
            meter_assets.setdefault(m, set()).add(aid)
    out = {}
    for a in campus_inv["assets"]:
        aid = a["asset_id"]
        ms = sorted(links.get(aid, set()))
        if not ms:
            out[aid] = {"basis": "UNMETERED", "meters": [], "link_evidence": "NONE", "group_assets": [aid]}
            continue
        group = sorted(set().union(*[meter_assets[m] for m in ms]))
        if len(ms) == 1 and group == [aid] and evid.get(aid) == "METER_NO_MATCH":
            out[aid] = {"basis": "METERED_1TO1", "meters": ms, "link_evidence": evid.get(aid, "NONE"), "group_assets": group}
        else:
            out[aid] = {"basis": "SHARED_METER", "meters": ms, "link_evidence": evid.get(aid, "NONE"), "group_assets": group}
    return out


def scope_catalog(campus_inv: dict[str, Any], rows: list[dict[str, Any]], series_len: dict[str, int]) -> list[dict[str, Any]]:
    basis = asset_energy_basis(campus_inv, rows)
    cat = [{"scope": "CAMPUS", "level": "CAMPUS", "label": f"{campus_inv['campus_name']} (all meters)", "energy_evidence": "VERIFIED",
            "note": "Sum of the supplied meters (metered subset of campus EV demand)."}]
    meters = sorted({r["scope_id"] for r in rows if r["campus"] == campus_inv["campus"] and r["scope_type"] == "METER"})
    for m in meters:
        assets = sorted({aid for aid, b in basis.items() if m in b["meters"]})
        cat.append({"scope": f"METER:{m}", "level": "METER", "meter_id": m, "asset_ids": assets,
                    "label": f"Meter {m}" + (f" → {', '.join(a.split('-')[-1] for a in assets)}" if assets else ""),
                    "energy_evidence": "VERIFIED", "months": series_len.get(f"METER:{m}"),
                    "note": "Meter-level energy" + (f" shared by {len(assets)} listed assets (mapping by building name)" if len(assets) > 1 else "")})
    for a in campus_inv["assets"]:
        b = basis[a["asset_id"]]
        ev = {"METERED_1TO1": "VERIFIED", "SHARED_METER": "ESTIMATED", "UNMETERED": "ESTIMATED"}[b["basis"]]
        if b["basis"] == "METERED_1TO1":
            note = f"1 meter ↔ 1 listed asset (meter {b['meters'][0]}, linked by meter number): meter energy is this charger's energy."
        elif b["basis"] == "SHARED_METER":
            note = (f"Shares {by_n(len(b['meters']), 'meter', 'meters')} {', '.join(b['meters'])} with {n_of(len(b['group_assets']) - 1, 'other listed asset')}: charger energy is an ALLOCATED ESTIMATE."
                    if len(b["group_assets"]) > 1 else
                    f"Feeder meter {b['meters'][0]} is mapped to this asset by building name only (not verified as this charger alone): meter-level energy, ALLOCATED ESTIMATE.")
        else:
            note = "No meter in the facilities sources: monthly energy is INFERRED from comparable metered KU assets."
        cat.append({"scope": f"ASSET:{a['asset_id']}", "level": "CHARGER", "asset_id": a["asset_id"], "basis": b["basis"],
                    "meter_ids": b["meters"], "label": f"{a['asset_id'].split('-')[-1]} · {a['make']} · {a['location'] or a['building']}",
                    "energy_evidence": ev, "note": note})
    return cat


# ============================================================================ utilisation / inference
def _meter_values(rows: list[dict[str, Any]], campus: str) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        if r["campus"] == campus and r["scope_type"] == "METER" and r["energy_kwh"] is not None and r["quality_flag"] in ("MEASURED", "METER_CORRECTION"):
            out.setdefault(r["scope_id"], {})[r["month"]] = float(r["energy_kwh"])
    return out


def reference_window(through: str, n: int = REFERENCE_MONTHS) -> list[str]:
    return [add_months(through, -k) for k in range(n - 1, -1, -1)]


def utilisation_samples(campus_inv: dict[str, Any], rows: list[dict[str, Any]], through: str) -> list[dict[str, Any]]:
    """Utilisation factor UF = monthly kWh / (listed kW × hours in month) for metered groups, last 12 visible months.

    Main: one sample per metered asset-month (1 meter ↔ 1 asset).
    SAN: one sample per building group-month (feeders mapped to the group's assets by building name), using listed kW.
    Samples whose energy exceeds what the mapped assets could deliver at listed kW are flagged and excluded.
    """
    basis = asset_energy_basis(campus_inv, rows)
    assets = {a["asset_id"]: a for a in campus_inv["assets"]}
    mv = _meter_values(rows, campus_inv["campus"])
    groups: dict[tuple, dict[str, Any]] = {}
    for aid, b in basis.items():
        if b["basis"] == "UNMETERED":
            continue
        key = tuple(b["meters"]) if b["basis"] == "METERED_1TO1" else tuple(sorted(set(sum((basis[x]["meters"] for x in b["group_assets"]), []))))
        g = groups.setdefault(key, {"meters": list(key), "assets": set()})
        g["assets"].update(b["group_assets"])
    window = reference_window(through)
    samples = []
    for key, g in groups.items():
        kw = sum(float(assets[a]["listed_kw"] or 0) for a in g["assets"])
        if kw <= 0:
            continue
        for m in window:
            vals = [mv.get(meter, {}).get(m) for meter in g["meters"]]
            if any(v is None for v in vals):
                continue
            e = sum(vals)
            cap = kw * hours_in_month(m)
            uf = e / cap
            samples.append({"group": "+".join(sorted(g["assets"])), "meters": g["meters"], "assets": sorted(g["assets"]), "month": m,
                            "energy_kwh": e, "listed_kw": kw, "uf": uf, "kw_class": kw / len(g["assets"]),
                            "excluded": uf > 1.0 or e < 0,
                            "exclusion_reason": ("energy exceeds what the mapped assets could deliver at listed kW all month (mapping or metering inconsistent)" if uf > 1.0 else
                                                 ("negative value" if e < 0 else None))})
    return samples


def _q(vals: list[float], qs=(0.1, 0.5, 0.9)) -> list[float]:
    return [float(np.quantile(np.array(vals), q)) for q in qs]


def infer_unmetered(asset: dict[str, Any], campus_inv: dict[str, Any], rows: list[dict[str, Any]], through: str) -> dict[str, Any]:
    """INFERRED monthly energy for an unmetered asset from comparable metered KU assets (P10/P50/P90 of UF × kW × hours)."""
    samples = [s for s in utilisation_samples(campus_inv, rows, through) if not s["excluded"]]
    kw = float(asset["listed_kw"] or 0)
    same = [s for s in samples if abs(s["kw_class"] - kw) < 1e-6]
    if len({s["group"] for s in same}) >= 3 and len(same) >= 24:
        comp, method = same, "SAME_LISTED_KW"
    else:
        comp, method = samples, "POOLED_METERED"
    reasons, caveats = [], []
    if not comp or kw <= 0:
        return {"evidence": "UNAVAILABLE", "available": False,
                "reason": "No comparable metered KU asset-months in the reference window, or no listed kW for this asset."}
    groups = sorted({s["group"] for s in comp})
    uf = _q([s["uf"] for s in comp])
    if method == "SAME_LISTED_KW":
        reasons.append(f"{len(groups)} metered KU assets with the same listed rating ({kw:g} kW), {len(comp)} asset-months.")
    else:
        reasons.append(f"No ≥3 metered assets share this rating ({kw:g} kW); pooled {n_of(len(groups), 'metered group')}, {len(comp)} months.")
    same_make = any(any(asset["make"] == a["make"] for a in campus_inv["assets"] if a["asset_id"] in s["assets"]) for s in comp)
    if not same_make:
        caveats.append(f"No metered asset of the same make ({asset['make']}); behaviour may differ.")
    if "DC" in (asset.get("make") or "").upper() or asset.get("label_mentions_dc"):
        caveats.append("No DC charger is metered; DC usage patterns can differ strongly from AC chargers.")
    if campus_inv["campus"] == "SAN":
        caveats.append("SAN comparables are feeder meters mapped to buildings by name; per-asset energy inside a building is not measured.")
    if campus_inv["campus"] == "MAIN" and asset.get("make", "").upper().startswith("ABB"):
        caveats.append("Changes in unmetered infrastructure can affect the representativeness of metered comparables. Campus-specific notes are omitted from this public distribution.")
    excluded = [s for s in utilisation_samples(campus_inv, rows, through) if s["excluded"]]
    if excluded:
        names = sorted({str(x["group"]) + " (" + str(x["exclusion_reason"]) + ")" for x in excluded})
        caveats.append(f"{n_of(len(excluded), 'group-month')} excluded as physically inconsistent: " + "; ".join(names)[:300])
    direct = all(len(s["assets"]) == 1 and asset_energy_basis(campus_inv, rows)[s["assets"][0]]["basis"] == "METERED_1TO1" for s in comp)
    confidence = "MEDIUM" if (method == "SAME_LISTED_KW" and len(caveats) <= 1 and direct) else "LOW"
    conf_rules = [
        {"rule": "≥3 metered assets with the same listed kW and ≥24 asset-months", "met": method == "SAME_LISTED_KW"},
        {"rule": "Comparables are charger-level meters (not feeder meters mapped by building name)", "met": direct},
        {"rule": "At most one material caveat (make, DC/AC, shared meters, regime change)", "met": len(caveats) <= 1},
        {"rule": "Inferred energy is never HIGH confidence (not measured)", "met": True},
    ]
    return {
        "evidence": "ESTIMATED", "label": "INFERRED / ESTIMATED", "available": True,
        "evidence_source": "INFERRED FROM COMPARABLE KU ASSETS",
        "method": "Utilisation factor (monthly kWh ÷ (listed kW × hours in month)) of comparable metered KU assets over the last 12 visible months; "
                  "P10/P50/P90 of that distribution × this asset's listed kW × hours in the target month. Rated kW is NOT assumed to run continuously.",
        "comparable_method": method, "comparable_groups": groups, "n_samples": len(comp),
        "reference_window": [reference_window(through)[0], through],
        "uf_p10": round(uf[0], 5), "uf_p50": round(uf[1], 5), "uf_p90": round(uf[2], 5),
        "listed_kw": kw, "confidence": confidence, "confidence_rules": conf_rules,
        "reasons": reasons, "caveats": caveats,
        "improve": ["Install an energy meter on this charger", "Collect session-level logs (arrival, duration, kWh)"],
    }


def inferred_month(inf: dict[str, Any], month: str) -> dict[str, Any] | None:
    if not inf.get("available"):
        return None
    h = hours_in_month(month)
    kw = inf["listed_kw"]
    return {"month": month, "low_kwh": round(inf["uf_p10"] * kw * h, 1), "expected_kwh": round(inf["uf_p50"] * kw * h, 1),
            "high_kwh": round(inf["uf_p90"] * kw * h, 1), "evidence": "ESTIMATED", "label": "INFERRED"}


def allocate_shared(asset: dict[str, Any], campus_inv: dict[str, Any], basis: dict[str, Any]) -> dict[str, Any]:
    """Share of a shared meter's energy attributed to one asset (by listed kW within the mapped group)."""
    assets = {a["asset_id"]: a for a in campus_inv["assets"]}
    group = basis["group_assets"]
    tot = sum(float(assets[a]["listed_kw"] or 0) for a in group)
    share = (float(asset["listed_kw"] or 0) / tot) if tot else 1.0 / max(1, len(group))
    return {"evidence": "ESTIMATED", "label": "ALLOCATED ESTIMATE", "share": round(share, 4), "group_assets": group,
            "meters": basis["meters"],
            "method": f"Meter-level energy of {', '.join(basis['meters'])} split by listed kW across the {len(group)} assets mapped to it by building name. "
                      "Per-asset energy inside the group is not measured."}


# ============================================================================ evidence quality
def quality_forecast(run: dict[str, Any] | None, n_months: int, gaps: int, fully_metered: bool, short_history: bool = False) -> dict[str, Any]:
    """Categorical evidence quality for a forecast (no probability of correctness)."""
    if not run or run.get("status") not in ("OK",):
        return {"level": "UNAVAILABLE", "points": 0, "max_points": 6, "factors": [], "summary": "No forecast run."}
    v = (run.get("selected") or {}).get("validation") or {}
    cov = v.get("interval_coverage")
    cv = v.get("fold_mae_cv")
    factors = [
        {"factor": "Metered history length", "detail": f"{n_months} months", "points": 2 if n_months >= 36 else (1 if n_months >= 30 else 0), "max": 2,
         "rule": "≥36 months = 2, 30–35 = 1, <30 = 0"},
        {"factor": "Missing / excluded months inside the history", "detail": "none" if gaps == 0 else f"{gaps}", "points": 1 if gaps == 0 else 0, "max": 1,
         "rule": "no interior gaps = 1"},
        {"factor": "Validation stability", "detail": "n/a" if cv is None else f"fold MAE variation {cv:.2f}", "points": 1 if (cv is not None and cv <= 0.35) else 0, "max": 1,
         "rule": "fold-to-fold MAE coefficient of variation ≤ 0.35 = 1"},
        {"factor": "Interval calibration on validation", "detail": "n/a" if cov is None else f"{cov:.0%} covered (target 80%)", "points": 1 if (cov is not None and 0.65 <= cov <= 0.95) else 0, "max": 1,
         "rule": "validation coverage between 65% and 95% = 1"},
        {"factor": "Scope directly measured", "detail": "fully metered" if fully_metered else "metered subset only", "points": 1 if fully_metered else 0, "max": 1,
         "rule": "every asset in the scope is metered = 1"},
    ]
    pts = sum(f["points"] for f in factors)
    level = "HIGH" if pts >= 5 else ("MEDIUM" if pts >= 3 else "LOW")
    if short_history:
        level = "LOW"
        factors.append({"factor": "Short-history estimate", "detail": "not a fully validated Model Lab forecast", "points": 0, "max": 0, "rule": "short-history estimates are capped at LOW"})
    return {"level": level, "points": pts, "max_points": 6, "factors": factors,
            "summary": f"{level}: {pts} of 6 transparent evidence points (rules listed; not a probability of correctness)."}


# ============================================================================ short history (LOCAL vs TRANSFER vs ABSTAIN)
def _seasonal_index(analog_months: list[str], analog_values: list[float], through: str) -> dict[int, float] | None:
    """Calendar-month index from the analogue (Main) using only months ≤ through and the last 36 such months."""
    pairs = [(m, v) for m, v in zip(analog_months, analog_values) if month_index(m) <= month_index(through)][-36:]
    if len(pairs) < 24:
        return None
    mean = float(np.mean([v for _, v in pairs]))
    if mean <= 0:
        return None
    by: dict[int, list[float]] = {}
    for m, v in pairs:
        by.setdefault(month_index(m) % 12, []).append(v)
    if len(by) < 12:
        return None
    return {k: float(np.mean(vs)) / mean for k, vs in by.items()}


def _short_candidates():
    def naive(y, h, s, ctx):
        return np.repeat(y[-1], h), [{"Last observed month": float(y[-1])}] * h

    def mean(y, h, s, ctx):
        m = float(np.mean(y))
        return np.repeat(m, h), [{"Mean of local history": m}] * h

    def drift(y, h, s, ctx):
        slope = (y[-1] - y[0]) / (len(y) - 1)
        return y[-1] + slope * np.arange(1, h + 1), [{"Last observed month": float(y[-1]), "Average change × horizon": float(slope * (k + 1))} for k in range(h)]

    def ses(y, h, s, ctx):
        best = None
        for a in np.linspace(0.1, 0.9, 9):          # deterministic grid (no optimiser on very short data)
            lvl = y[0]
            sse = 0.0
            for t in range(1, len(y)):
                sse += (y[t] - lvl) ** 2
                lvl = a * y[t] + (1 - a) * lvl
            if best is None or sse < best[0]:
                best = (sse, a, lvl)
        return np.repeat(best[2], h), [{"Smoothed level (α={:.1f})".format(best[1]): float(best[2])}] * h

    def trend(y, h, s, ctx):
        t = np.arange(len(y), dtype=float)
        b1, b0 = np.polyfit(t, y, 1)
        tf = np.arange(len(y), len(y) + h, dtype=float)
        return b0 + b1 * tf, [{"Intercept": float(b0), "Linear trend": float(b1 * x)} for x in tf]

    def shrink(y, h, s, ctx):
        recent, overall = float(np.mean(y[-3:])), float(np.mean(y))
        k = 0.5
        v = (1 - k) * recent + k * overall
        return np.repeat(v, h), [{"Recent 3-month mean × 0.5": (1 - k) * recent, "Local long-run mean × 0.5": k * overall}] * h

    def transfer(y, h, s, ctx):
        idx = ctx.get("index")
        if idx is None:
            raise ValueError("no analogue seasonal index")
        k = min(6, len(y))
        des = [y[-k + i] / idx[(s + len(y) - k + i) % 12] for i in range(k)]
        level = float(np.mean(des))
        out, comps = [], []
        for j in range(h):
            f = idx[(s + len(y) + j) % 12]
            out.append(level * f)
            comps.append({"SAN deseasonalised level": level, "Main seasonal adjustment": level * (f - 1)})
        return np.array(out), comps

    return [
        ("naive", "Naive (persistence)", "BASELINE", naive, False),
        ("mean", "Local mean", "BASELINE", mean, False),
        ("drift", "Drift", "BASELINE", drift, False),
        ("ses_grid", "Simple Exponential Smoothing (grid α)", "EXPONENTIAL_SMOOTHING", ses, False),
        ("trend_reg", "Linear trend regression", "REGRESSION", trend, False),
        ("shrinkage", "Shrinkage estimate (recent ↔ long-run mean)", "BASELINE", shrink, False),
        ("transfer_main", "Transfer from Main seasonal pattern × local level", "TRANSFER", transfer, True),
    ]


def short_history_forecast(months: list[str], values: list[float], *, campus: str, scope: str, data_version: str,
                           analog_months: list[str] | None = None, analog_values: list[float] | None = None) -> dict[str, Any]:
    """Short-history estimate with a KU FORECAST SOURCE decision: LOCAL, TRANSFER or ABSTAIN."""
    y = np.asarray(values, dtype=float)
    n = len(y)
    cutoff = months[-1] if months else None
    rid = str(uuid.uuid5(NAMESPACE, f"short|{campus}|{scope}|{cutoff}|{data_version}|{hashlib.sha256(json.dumps([months, [round(v, 6) for v in values]]).encode()).hexdigest()[:16]}"))
    base = {"forecast_run_id": rid, "status": "UNAVAILABLE", "campus": campus, "scope": scope, "forecast_vintage": cutoff, "cutoff": cutoff,
            "vintage_kind": "SHORT_HISTORY", "training_start": months[0] if months else None, "training_end": cutoff, "n_training_months": n,
            "data_source_version": data_version, "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "method_class": "SHORT-HISTORY ESTIMATE", "evidence": "ESTIMATED", "shap": {"computed": False, "reason": "No ML model is trained."},
            "lab_version": "ku-short-history-1.0", "config_hash": "short-1.0"}
    if n < SHORT_MIN:
        base["reason"] = f"Only {n} months; even a short-history estimate needs ≥{SHORT_MIN}."
        return base
    s = month_index(months[0])
    idx = _seasonal_index(analog_months or [], analog_values or [], cutoff) if analog_months else None
    ctx = {"index": idx}
    origins = list(range(SHORT_MIN_TRAIN, n))
    results = []
    for key, name, fam, fn, is_transfer in _short_candidates():
        pairs, fails = [], 0
        for o in origins:
            h = min(3, n - o)
            try:
                # the analogue index is re-estimated with months ≤ the fold origin (no look-ahead)
                c = {"index": _seasonal_index(analog_months or [], analog_values or [], months[o - 1]) if is_transfer and analog_months else ctx["index"]}
                p, _ = fn(y[:o], h, s, c)
                for j in range(h):
                    pairs.append((float(y[o + j]), max(0.0, float(p[j])), j + 1))
            except Exception:  # noqa: BLE001
                fails += 1
        if fails == len(origins) or not pairs:
            results.append({"key": key, "name": name, "family": fam, "status": "SKIPPED" if is_transfer else "FAILED",
                            "reason": ("No defensible analogue seasonal index (Main needs ≥24 months up to this cutoff)." if is_transfer else "Failed in every fold."),
                            "eligible": False, "source": "TRANSFER" if is_transfer else "LOCAL"})
            continue
        a = np.array([p[0] for p in pairs]); f = np.array([p[1] for p in pairs]); e = a - f
        den = np.abs(a) + np.abs(f)
        smape = float(np.mean(np.where(den > 0, 2 * np.abs(e) / np.where(den > 0, den, 1), 0)) * 100)
        results.append({"key": key, "name": name, "family": fam, "status": "EVALUATED", "eligible": fails == 0, "source": "TRANSFER" if is_transfer else "LOCAL",
                        "reason": None if fails == 0 else f"Failed in {fails} folds.",
                        "validation": {"n_pairs": len(pairs), "mae": round(float(np.mean(np.abs(e))), 3), "rmse": round(float(np.sqrt(np.mean(e ** 2))), 3),
                                       "smape": round(smape, 3), "bias": round(float(np.mean(e)), 3)},
                        "_abs": [abs(x) for x in e.tolist()],
                        "_signed": [(float(x), int(p[2])) for x, p in zip(e.tolist(), pairs)]})
    elig = sorted([r for r in results if r.get("eligible")], key=lambda r: (r["validation"]["mae"], r["key"]))
    for i, r in enumerate(elig, 1):
        r["rank"] = i
    local = [r for r in elig if r["source"] == "LOCAL"]
    trans = [r for r in elig if r["source"] == "TRANSFER"]
    best_local = local[0] if local else None
    best_trans = trans[0] if trans else None
    chosen = None
    if best_local and best_trans:
        chosen = best_trans if best_trans["validation"]["mae"] < best_local["validation"]["mae"] else best_local
    else:
        chosen = best_local or best_trans
    decision_reasons = []
    if best_local:
        decision_reasons.append(f"Best LOCAL: {best_local['name']} — validation MAE {best_local['validation']['mae']:,.0f} kWh, sMAPE {best_local['validation']['smape']:.0f}% ({best_local['validation']['n_pairs']} pairs).")
    if best_trans:
        decision_reasons.append(f"TRANSFER (Main seasonal pattern × SAN level): validation MAE {best_trans['validation']['mae']:,.0f} kWh, sMAPE {best_trans['validation']['smape']:.0f}%.")
    else:
        decision_reasons.append("TRANSFER not available: " + next((r["reason"] for r in results if r["source"] == "TRANSFER"), "no analogue."))
    source = "ABSTAIN"
    if chosen is None:
        decision_reasons.append("No candidate could be validated.")
    elif chosen["validation"]["n_pairs"] < SHORT_MIN_PAIRS:
        decision_reasons.append(f"ABSTAIN: only {chosen['validation']['n_pairs']} validation pairs (< {SHORT_MIN_PAIRS}).")
    elif chosen["validation"]["smape"] > SHORT_ABSTAIN_SMAPE:
        decision_reasons.append(f"ABSTAIN: best validation sMAPE {chosen['validation']['smape']:.0f}% exceeds the declared {SHORT_ABSTAIN_SMAPE:.0f}% threshold.")
    else:
        source = chosen["source"]
        decision_reasons.append(f"{source} selected: lowest validation MAE among defensible candidates.")
    for r in results:
        r["selected"] = chosen is not None and source != "ABSTAIN" and r["key"] == chosen["key"]
    base.update({
        "validation_design": {"method": "Expanding-window one- to three-month-ahead validation on the short local history",
                              "n_folds": len(origins), "warmup_folds": 0, "scoring_folds": len(origins), "origins": [months[o - 1] for o in origins],
                              "max_horizon": 3, "first_fold_training_months": SHORT_MIN_TRAIN, "scoring_origins": [months[o - 1] for o in origins]},
        "forecast_source": source, "forecast_source_label": "KU FORECAST SOURCE",
        "source_reasons": decision_reasons, "abstain_threshold_smape": SHORT_ABSTAIN_SMAPE,
        "leaderboard": [{k: v for k, v in r.items() if not k.startswith("_")} for r in elig + [r for r in results if not r.get("eligible")]],
        "candidates_evaluated": sum(1 for r in results if r["status"] == "EVALUATED"),
        "candidates_considered": len(results),
        "candidates_skipped": [{"key": r["key"], "name": r["name"], "reason": r["reason"]} for r in results if r["status"] == "SKIPPED"],
        "candidates_failed": [{"key": r["key"], "name": r["name"], "reason": r["reason"]} for r in results if r["status"] == "FAILED" or (r["status"] == "EVALUATED" and not r.get("eligible"))],
        "selection_objective": "Lowest short-history validation MAE; ABSTAIN if fewer than 6 validation pairs or best sMAPE above the declared threshold.",
        "interval_method": "Short-history interval: P50 ± 90th percentile of absolute validation errors, widened ×√(h/3) beyond 3 months. Wider than the Model Lab interval and NOT calibrated.",
    })
    if source == "ABSTAIN":
        recent = values[-12:]
        base.update({"status": "ABSTAIN", "reason": " ".join(decision_reasons[-1:]),
                     "scenario_fallback": {"evidence": "SCENARIO", "label": "SCENARIO — recent observed range (not a forecast)",
                                           "low_kwh": round(float(min(recent)), 1), "median_kwh": round(float(np.median(recent)), 1),
                                           "high_kwh": round(float(max(recent)), 1), "months": [months[-len(recent)], cutoff]},
                     "forecast": [], "selected": None})
        return base
    key = chosen["key"]
    fn = next(c[3] for c in _short_candidates() if c[0] == key)
    p, comps = fn(y, SHORT_MAX_H, s, ctx)
    q90 = float(np.quantile(np.array(chosen["_abs"]), 0.9))
    rows = []
    for j in range(SHORT_MAX_H):
        h = j + 1
        hw = q90 * math.sqrt(max(1.0, h / 3))
        p50 = max(0.0, float(p[j]))
        t = add_months(cutoff, h)
        rows.append({"target_month": t, "target_label": month_label(t), "horizon_months": h, "p50_kwh": round(p50, 3),
                     "interval_lo_kwh": round(max(0.0, p50 - hw), 3), "interval_hi_kwh": round(p50 + hw, 3), "interval_level": None,
                     "interval_n_errors": len(chosen["_abs"]), "interval_clipped_at_zero": p50 - hw < 0, "interval_status": "WIDENED SHORT-HISTORY RANGE",
                     "components": [{"name": k2, "kwh": round(v2, 3)} for k2, v2 in comps[j].items()]})
    method_class = "TRANSFER-ASSISTED SCENARIO" if source == "TRANSFER" else "SHORT-HISTORY ESTIMATE"
    v = chosen["validation"]
    base.update({
        "status": "OK", "method_class": method_class, "forecast": rows,
        "selected": {"key": key, "name": chosen["name"], "family": chosen["family"],
                     "explanation_method": {"TRANSFER": "Transfer decomposition (local deseasonalised level × Main seasonal index)",
                                            "BASELINE": "Rule-based baseline (exact formula)", "REGRESSION": "Exact linear-model contributions",
                                            "EXPONENTIAL_SMOOTHING": "Smoothed level"}[chosen["family"]],
                     "params": {}, "validation": {**v, "interval_coverage": None, "fold_mae_cv": None, "n_intervals": 0},
                     "why_selected": {"summary": f"{method_class}: {chosen['name']} (KU FORECAST SOURCE: {source}). Not a fully validated Model Lab forecast.",
                                      "evidence": decision_reasons, "objective": "Lowest short-history validation MAE; ABSTAIN rules declared."},
                     "hybrid_won_validation": False},
        "hybrid": {"evaluated": False, "won": False, "validation": None, "final_weights": [], "fold_trace": []},
        "selected_validation_errors": {"1-1": [round(x, 3) for x, h in chosen["_signed"] if h == 1],
                                       "2-3": [round(x, 3) for x, h in chosen["_signed"] if h in (2, 3)],
                                       "4-6": [round(x * math.sqrt(2), 3) for x, h in chosen["_signed"] if h in (2, 3)],
                                       "7-12": []},
        "selected_validation_errors_note": "Horizons 4–6 reuse 2–3-month validation errors widened ×√2 (no longer-horizon validation exists).",
        "alternatives": {}, "model_params": {key: {}},
        "model_components": {key: [[{"name": k2, "kwh": round(v2, 3)} for k2, v2 in comps[j].items()] for j in range(SHORT_MAX_H)]},
    })
    return base


# ============================================================================ hierarchy
def reconcile_wls(top: list[float], bottoms: dict[str, list[float]], var_top: float, var_bottom: dict[str, float]) -> dict[str, Any]:
    """WLS reconciliation (MinT with a diagonal error-variance matrix) for a 2-level hierarchy: top = Σ bottoms."""
    keys = list(bottoms)
    k = len(keys)
    H = len(top)
    S = np.vstack([np.ones((1, k)), np.eye(k)])
    w = np.array([max(var_top, 1e-6)] + [max(var_bottom[x], 1e-6) for x in keys])
    Winv = np.diag(1.0 / w)
    G = np.linalg.solve(S.T @ Winv @ S, S.T @ Winv)
    rec_b = np.zeros((k, H))
    for h in range(H):
        yhat = np.array([top[h]] + [bottoms[x][h] for x in keys])
        rec_b[:, h] = G @ yhat
    rec_b = np.maximum(rec_b, 0.0)
    return {"bottoms": {x: [round(float(v), 3) for v in rec_b[i]] for i, x in enumerate(keys)},
            "top": [round(float(v), 3) for v in rec_b.sum(axis=0)]}
