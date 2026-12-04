"""Per-workspace settings and tariff versions (evision_platform). Every change is a new version with author and time."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select

from app.platform import changes, store, tariffs as T
from app.platform.models import PlatSettings, PlatTariff
from app.platform.workspaces import EMISSION_DEFAULTS, WORKSPACES


def default_settings(workspace: str) -> dict[str, Any]:
    ef = EMISSION_DEFAULTS[workspace]
    w = WORKSPACES[workspace]
    return {
        "currency": w["currency"],
        "procurement_cost_per_kwh": None,
        "procurement_cost_source": None,
        "emission_factor_kg_per_kwh": ef["kg_per_kwh"], "emission_factor_year": ef["year"],
        "emission_factor_source": ef["source"], "emission_factor_class": ef["class"],
        "ku_campus": "MAIN" if workspace == "KU" else None,
        "home_window_days": 30,
        # v21.5 — electricity purchasing cost (Finance), separate from customer prices (Tariffs).
        #   SOURCE_TOU   the imported Time-of-use_Price.csv schedule as a reference cost estimate (China workspaces only)
        #   TOU_SCHEDULE the operator's own time-of-day cost schedule (electricity_cost_periods)
        #   FLAT         one cost per kWh (procurement_cost_per_kwh)
        #   NONE         not configured
        "electricity_cost_mode": "SOURCE_TOU" if w["kind"] == "SESSIONS" else "NONE",
        "electricity_cost_periods": None,
    }


def get_settings(workspace: str) -> dict[str, Any]:
    with store.platform() as s:
        row = s.execute(select(PlatSettings).where(PlatSettings.workspace == workspace).order_by(PlatSettings.version.desc())).scalars().first()
        base = default_settings(workspace)
        if row is None:
            return {"version": 0, "values": base, "updated_at": None, "is_default": True}
        vals = dict(row.values or {})
        if "electricity_cost_mode" not in vals and vals.get("procurement_cost_per_kwh") is not None:
            vals["electricity_cost_mode"] = "FLAT"           # settings saved before v21.5 with a flat operator cost
        return {"version": row.version, "values": {**base, **vals}, "is_default": False,
                "updated_at": row.created_at.isoformat() if row.created_at else None}


def put_settings(workspace: str, body: dict[str, Any], by: str) -> dict[str, Any]:
    cur = get_settings(workspace)["values"]
    allowed = {"procurement_cost_per_kwh", "procurement_cost_source", "emission_factor_kg_per_kwh", "emission_factor_year",
               "emission_factor_source", "ku_campus", "home_window_days", "electricity_cost_mode", "electricity_cost_periods"}
    unknown = set(body) - allowed
    if unknown:
        raise ValueError(f"Unknown settings: {', '.join(sorted(unknown))}")
    new = {**cur, **body}
    # v21.5: an explicit flat cost (older clients send only procurement_cost_per_kwh) selects FLAT; clearing it falls back
    # to the workspace default (the imported reference for the China workspaces, otherwise not configured).
    if "electricity_cost_mode" not in body and "procurement_cost_per_kwh" in body:
        new["electricity_cost_mode"] = "FLAT" if body["procurement_cost_per_kwh"] is not None else default_settings(workspace)["electricity_cost_mode"]
    mode = new.get("electricity_cost_mode") or "NONE"
    if mode not in ("SOURCE_TOU", "TOU_SCHEDULE", "FLAT", "NONE"):
        raise ValueError("electricity_cost_mode must be SOURCE_TOU, TOU_SCHEDULE, FLAT or NONE")
    if mode == "SOURCE_TOU" and not tou_reference(workspace):
        raise ValueError("this workspace has no imported time-of-use schedule; choose a flat cost or your own schedule")
    if mode == "TOU_SCHEDULE":
        periods = new.get("electricity_cost_periods")
        rows = T.validate_periods(periods or [], "electricity cost schedule")
        if not (new.get("procurement_cost_source") or "").strip():
            raise ValueError("state the source of the electricity cost schedule")
        new["electricity_cost_periods"] = [{"start": f"{a // 60:02d}:{a % 60:02d}", "end": "24:00" if b == 1440 else f"{b // 60:02d}:{b % 60:02d}",
                                            "price": p} for a, b, p in rows]
    if mode == "FLAT" and new.get("procurement_cost_per_kwh") is None:
        raise ValueError("enter the electricity cost per kWh")
    if mode != "FLAT":
        new["procurement_cost_per_kwh"] = None
    pc = new.get("procurement_cost_per_kwh")
    if pc is not None:
        pc = float(pc)
        if not 0 <= pc <= 50:
            raise ValueError("procurement cost must be 0–50 per kWh")
        if not (new.get("procurement_cost_source") or "").strip():
            raise ValueError("state the source of the procurement cost assumption")
        new["procurement_cost_per_kwh"] = pc
    ef = new.get("emission_factor_kg_per_kwh")
    if ef is not None:
        ef = float(ef)
        if not 0 <= ef <= 2:
            raise ValueError("emission factor must be 0–2 kg CO₂e per kWh")
        new["emission_factor_kg_per_kwh"] = ef
        if body.get("emission_factor_kg_per_kwh") is not None:
            if not (body.get("emission_factor_source") or "").strip():
                raise ValueError("state the source of the emission factor")
            new["emission_factor_class"] = "OPERATOR_ENTERED"
    if new.get("ku_campus") not in (None, "MAIN", "SAN"):
        raise ValueError("ku_campus must be MAIN or SAN")
    if workspace != "KU":
        new["ku_campus"] = None
    if not 7 <= int(new.get("home_window_days") or 30) <= 90:
        raise ValueError("home_window_days must be 7–90")
    with store.platform() as s:
        v = (s.execute(select(func.max(PlatSettings.version)).where(PlatSettings.workspace == workspace)).scalar() or 0) + 1
        s.add(PlatSettings(workspace=workspace, version=v, values=new, created_by=by))
    changes.log(workspace, "SETTINGS_CHANGED", f"Settings version {v} saved.", {"keys": sorted(body)})
    return get_settings(workspace)


# ------------------------------------------------------------------ tariffs
def _tdict(t: PlatTariff) -> dict[str, Any]:
    return {"id": t.id, "workspace": t.workspace, "version": t.version, "name": t.name, "mode": t.mode, "currency": t.currency,
            "definition": t.definition, "effective_from": t.effective_from.isoformat() if t.effective_from else None,
            "effective_to": t.effective_to.isoformat() if t.effective_to else None, "status": t.status, "notes": t.notes,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "activated_at": t.activated_at.isoformat() if t.activated_at else None,
            "activated_virtual_at": t.activated_virtual_at.isoformat() if getattr(t, "activated_virtual_at", None) else None,
            "is_default": t.created_by == "system-default",
            "description": T.describe({"mode": t.mode, "currency": t.currency, "definition": t.definition})}


def ensure_default_tariff(workspace: str) -> None:
    """Idempotently seed the five customer pricing policies when *no active tariff* exists.

    KU and External Research default to FREE. The three Jiaxing workspaces use
    the source TOU schedule as a clearly labeled customer PRICING SCENARIO, not a
    claim about the actual historic selling price or verified supplier invoice.
    Existing ACTIVE operator tariffs are NEVER overwritten; draft versions remain.
    Called again after the first import, since the TOU table may not yet exist.
    """
    default_mode = WORKSPACES[workspace]["default_tariff"]
    if default_mode not in ("FREE", "IMPORTED_TOU"):
        return
    with store.platform() as s:
        rows = s.execute(select(PlatTariff).where(PlatTariff.workspace == workspace)).scalars().all()
        if any(r.status == "ACTIVE" for r in rows):
            return
        next_version = 1 + max((r.version for r in rows), default=0)
    if default_mode == "FREE":
        definition = T.normalize("FREE", {}, WORKSPACES[workspace]["currency"])
        name = "Default — free customer charging"
        notes = ("Default customer charging is free (0 per kWh); this does not imply free electricity to the organisation. "
                 "Original research/historical payments are not changed.")
    else:
        # Avoid constructing an imported tariff from fictional/hard-coded rates.
        try:
            ref = tou_reference(workspace)
        except (LookupError, ValueError, RuntimeError):
            ref = None
        if not ref:
            return  # importer has not registered the source schedule; retry afterwards
        definition = T.normalize("IMPORTED_TOU", {}, "CNY", ref)
        name = "Default — imported China time-of-use reference"
        notes = ("ACTIVE customer pricing SCENARIO from Time-of-use_Price.csv, not verified historical customer prices. "
                 "Do not change original recorded payments; electricity procurement uses a distinct reference estimate.")
    with store.platform() as s:
        # Recheck inside the transaction (other concurrent initializers may have activated).
        active = s.execute(select(PlatTariff).where(PlatTariff.workspace == workspace,
                                                  PlatTariff.status == "ACTIVE")).scalars().first()
        if active is not None:
            return
        version = (s.execute(select(func.max(PlatTariff.version)).where(PlatTariff.workspace == workspace)).scalar() or 0) + 1
        s.add(PlatTariff(workspace=workspace, version=version, name=name, mode=default_mode,
                         currency=WORKSPACES[workspace]["currency"], definition=definition,
                         effective_from=None, status="ACTIVE", notes=notes,
                         created_by="system-default", activated_at=datetime.now(timezone.utc)))


def tou_reference(workspace: str) -> Optional[list]:
    if WORKSPACES[workspace]["kind"] != "SESSIONS":
        return None
    from app.platform.providers import provider
    return provider(workspace).tou


REFERENCE_ADOPTED_NOTE = ("Adopted pricing SCENARIO: the seven periods and rates are the imported Time-of-use_Price.csv schedule "
                          "(CNY/kWh). They are used as the starting customer price — this is NOT a verified historical customer "
                          "tariff. The imported schedule itself is kept unchanged as reference data.")


def _virtual_now(workspace: str) -> datetime:
    """The workspace's virtual-operations clock (tariff activation and effective dates apply to virtual sessions)."""
    from app.platform import operations as OPS
    try:
        return OPS._st(workspace)["clock"]
    except Exception:  # noqa: BLE001 — the virtual site has not started yet
        return OPS.local_now(workspace)


def reference_info(workspace: str) -> Optional[dict[str, Any]]:
    """The imported source schedule exactly as stored (reference data — never edited)."""
    rows = tou_reference(workspace)
    if not rows:
        return None
    periods = [{"start": f"{a // 60:02d}:{a % 60:02d}", "end": "24:00" if b == 1440 else f"{b // 60:02d}:{b % 60:02d}",
                "price": p, "free": p == 0, "source_period": txt} for a, b, p, txt in rows]
    return {"source_file": "Time-of-use_Price.csv", "currency": "CNY", "unit": "CNY/kWh", "periods": periods,
            "label": "IMPORTED REFERENCE", "note": ("Imported unchanged from the dataset archive (verified against the SHA-256 "
                                                    "of Dataset.zip at import). The source end '23:59' is read as 24:00."),
            "adopted_note": REFERENCE_ADOPTED_NOTE}


def _is_reference(workspace: str, t: Optional[dict[str, Any]]) -> bool:
    if not t:
        return False
    if t["mode"] == "IMPORTED_TOU":
        return True
    ref = reference_info(workspace)
    return bool(ref) and t["mode"] == "HOURLY" and not (t["definition"].get("service_fee_per_kwh") or 0) and \
        T.same_periods(t["definition"].get("periods") or [], ref["periods"])


def promote_scheduled(workspace: str, virtual_date) -> Optional[dict[str, Any]]:
    """Make a SCHEDULED tariff ACTIVE once the virtual clock reaches its effective date (archiving the previous one)."""
    with store.platform() as s:
        due = s.execute(select(PlatTariff).where(PlatTariff.workspace == workspace, PlatTariff.status == "SCHEDULED")
                        .order_by(PlatTariff.effective_from, PlatTariff.version)).scalars().all()
        due = [t for t in due if t.effective_from is None or t.effective_from <= virtual_date]
        if not due:
            return None
        t = due[-1]
        for o in s.execute(select(PlatTariff).where(PlatTariff.workspace == workspace, PlatTariff.status == "ACTIVE")).scalars():
            o.status = "ARCHIVED"
        for o in due[:-1]:
            o.status = "ARCHIVED"                 # superseded before it took effect
        t.status = "ACTIVE"
        t.activated_at = datetime.now(timezone.utc)
        t.activated_virtual_at = datetime.combine(t.effective_from or virtual_date, datetime.min.time())
        out = _tdict(t)
    changes.log(workspace, "TARIFF_ACTIVATED", f"Tariff version {out['version']} took effect: {out['description']}.", {"tariff_id": out["id"]})
    return out


def next_scheduled(workspace: str) -> Optional[dict[str, Any]]:
    with store.platform() as s:
        t = s.execute(select(PlatTariff).where(PlatTariff.workspace == workspace, PlatTariff.status == "SCHEDULED")
                      .order_by(PlatTariff.effective_from, PlatTariff.version.desc())).scalars().first()
        return _tdict(t) if t else None


def list_tariffs(workspace: str) -> dict[str, Any]:
    ensure_default_tariff(workspace)
    with store.platform() as s:
        rows = s.execute(select(PlatTariff).where(PlatTariff.workspace == workspace).order_by(PlatTariff.version.desc())).scalars().all()
        items = [_tdict(t) for t in rows]
    active = next((t for t in items if t["status"] == "ACTIVE"), None)
    scheduled = [t for t in items if t["status"] == "SCHEDULED"]
    ref = reference_info(workspace)
    adopted = _is_reference(workspace, active)
    note = None
    if active is None:
        note = "No active customer tariff yet. Enter prices below and save them as a new version."
    elif adopted:
        note = REFERENCE_ADOPTED_NOTE + " Historical recorded payments are unchanged."
    elif active["mode"] == "FREE":
        note = ("Free customer charging (0 per kWh) — the default for this workspace; no customer charging revenue. "
                "The organisation's electricity cost is separate (Finance).")
    if active is not None:
        av = active.get("activated_virtual_at")
        active["effective_text"] = (f"In effect since virtual time {datetime.fromisoformat(av):%d %b %Y, %H:%M}" if av else
                                    "In effect since the virtual site started (workspace default)")
        active["is_reference_adopted"] = adopted
    w = WORKSPACES[workspace]
    cur = w["currency"]
    editor = T.editable_form(active) if active else T.editable_form({"mode": "FREE", "definition": {}, "currency": cur})
    if active is None and ref:
        editor = {**editor, "mode": "HOURLY", "schedule_type": "SAME_EVERY_DAY",
                  "periods": [{k: p[k] for k in ("start", "end", "price", "free")} for p in ref["periods"]]}
    return {"workspace": workspace, "currency": cur, "currency_symbol": T.currency_symbol(cur), "active": active,
            "scheduled": scheduled, "versions": items, "modes": list(T.MODES), "imported_tou_available": ref is not None,
            "reference": ref, "editor": editor, "note": note,
            "virtual_now": _virtual_now(workspace).isoformat(),
            "rules": ["Saving creates a new version; earlier versions stay in the history.",
                      "Activating applies the version to virtual charging sessions that START after it takes effect "
                      "(immediately, or at 00:00 of its effective date on the virtual clock). Sessions in progress keep their price.",
                      "Recorded historical payments are never re-priced."]}


def get_tariff(workspace: str, tid: int) -> dict[str, Any]:
    with store.platform() as s:
        t = s.get(PlatTariff, tid)
        if t is None or t.workspace != workspace:
            raise LookupError("Tariff not found")
        return _tdict(t)


def create_tariff(workspace: str, body: dict[str, Any], by: str) -> dict[str, Any]:
    currency = (body.get("currency") or WORKSPACES[workspace]["currency"]).upper()
    if currency != WORKSPACES[workspace]["currency"]:
        raise T.TariffError(f"This workspace prices in {WORKSPACES[workspace]['currency']}; no currency conversion is applied.")
    mode = (body.get("mode") or "").upper()
    definition = T.normalize(mode, body.get("definition") or {}, currency, tou_reference(workspace))
    # v21.5: an unchanged imported schedule keeps its provenance (stored as the imported reference, not a typed copy).
    ref = reference_info(workspace)
    if mode == "HOURLY" and ref and not definition.get("service_fee_per_kwh") and T.same_periods(definition["periods"], ref["periods"]):
        mode = "IMPORTED_TOU"
        definition = T.normalize("IMPORTED_TOU", {}, currency, tou_reference(workspace))
    ef = date.fromisoformat(body["effective_from"]) if body.get("effective_from") else None
    et = date.fromisoformat(body["effective_to"]) if body.get("effective_to") else None
    if ef and et and et < ef:
        raise T.TariffError("effective_to must be on or after effective_from")
    name = (body.get("name") or "").strip() or ("Imported time-of-use schedule (adopted scenario)" if mode == "IMPORTED_TOU"
                                               else "Free charging" if mode == "FREE" else f"{mode.title()} tariff")
    notes = body.get("notes") or (REFERENCE_ADOPTED_NOTE if mode == "IMPORTED_TOU" else None)
    with store.platform() as s:
        v = (s.execute(select(func.max(PlatTariff.version)).where(PlatTariff.workspace == workspace)).scalar() or 0) + 1
        t = PlatTariff(workspace=workspace, version=v, name=name[:120], mode=mode, currency=currency,
                       definition=definition, effective_from=ef, effective_to=et, status="DRAFT", notes=notes,
                       created_by=by)
        s.add(t)
        s.flush()
        out = _tdict(t)
    changes.log(workspace, "TARIFF_SAVED", f"Tariff version {v} saved ({out['description']}).", {"tariff_id": out["id"]})
    if body.get("activate"):
        return activate_tariff(workspace, out["id"], by)
    return out


def activate_tariff(workspace: str, tid: int, by: str) -> dict[str, Any]:
    """Activate now (virtual clock) — or SCHEDULE it when its effective date is after the virtual date."""
    vnow = _virtual_now(workspace)
    with store.platform() as s:
        t = s.get(PlatTariff, tid)
        if t is None or t.workspace != workspace:
            raise LookupError("Tariff not found")
        if t.status == "ACTIVE":
            return _tdict(t)
        if t.effective_from is not None and t.effective_from > vnow.date():
            for o in s.execute(select(PlatTariff).where(PlatTariff.workspace == workspace, PlatTariff.status == "SCHEDULED")).scalars():
                o.status = "DRAFT"                    # only one scheduled change at a time; the earlier one returns to drafts
            t.status = "SCHEDULED"
            out = _tdict(t)
            msg = f"Tariff version {out['version']} scheduled to take effect on {t.effective_from:%d %b %Y} (virtual date)."
        else:
            for o in s.execute(select(PlatTariff).where(PlatTariff.workspace == workspace, PlatTariff.status.in_(("ACTIVE",)))).scalars():
                o.status = "ARCHIVED"
            t.status = "ACTIVE"
            t.activated_at = datetime.now(timezone.utc)
            t.activated_virtual_at = vnow
            out = _tdict(t)
            msg = f"Tariff version {out['version']} activated: {out['description']}."
    changes.log(workspace, "TARIFF_ACTIVATED" if out["status"] == "ACTIVE" else "TARIFF_SCHEDULED", msg, {"tariff_id": tid})
    return out


def cost_model(workspace: str) -> dict[str, Any]:
    """Electricity PURCHASING cost (never customer prices). → basis, a tariff-like schedule for pricing, display periods."""
    v = get_settings(workspace)["values"]
    mode = v.get("electricity_cost_mode")
    if not mode:                      # values saved before v21.5: a flat cost wins, otherwise the workspace default
        mode = "FLAT" if v.get("procurement_cost_per_kwh") is not None else default_settings(workspace)["electricity_cost_mode"]
    cur = WORKSPACES[workspace]["currency"]
    ref = reference_info(workspace)
    if mode == "FLAT" and v.get("procurement_cost_per_kwh") is not None:
        pc = float(v["procurement_cost_per_kwh"])
        return {"mode": "FLAT", "basis": "OPERATOR ASSUMPTION", "flat": pc, "currency": cur,
                "tariff": {"mode": "FIXED", "currency": cur, "definition": {"price_per_kwh": pc, "service_fee_per_kwh": 0.0}},
                "periods": [{"start": "00:00", "end": "24:00", "price": pc, "free": pc == 0}],
                "source": v.get("procurement_cost_source"),
                "note": "Operator-entered flat electricity cost per kWh — an assumption, NOT verified spending."}
    if mode == "TOU_SCHEDULE" and v.get("electricity_cost_periods"):
        per = v["electricity_cost_periods"]
        return {"mode": "TOU_SCHEDULE", "basis": "OPERATOR ASSUMPTION", "flat": None, "currency": cur,
                "tariff": {"mode": "HOURLY", "currency": cur, "definition": {"periods": per, "service_fee_per_kwh": 0.0}},
                "periods": [{**p, "free": float(p["price"]) == 0} for p in per], "source": v.get("procurement_cost_source"),
                "note": "Operator-entered time-of-day electricity cost schedule — an assumption, NOT verified spending."}
    if mode == "SOURCE_TOU" and ref:
        return {"mode": "SOURCE_TOU", "basis": "SOURCE TARIFF ESTIMATE", "flat": None, "currency": "CNY",
                "tariff": {"mode": "IMPORTED_TOU", "currency": "CNY",
                           "definition": T.normalize("IMPORTED_TOU", {}, "CNY", tou_reference(workspace))},
                "periods": [{k: p[k] for k in ("start", "end", "price", "free")} for p in ref["periods"]],
                "source": "Time-of-use_Price.csv (imported reference)",
                "note": ("Reference electricity-cost estimate from the imported time-of-use schedule (CNY/kWh); each session's "
                         "energy is spread evenly over its duration. NOT verified utility spending.")}
    return {"mode": "NONE", "basis": "NOT CONFIGURED", "flat": None, "currency": cur, "tariff": None, "periods": [],
            "source": None, "note": "Electricity purchasing cost is not configured. Free customer charging does not mean free electricity."}


def cost_editor(workspace: str) -> dict[str, Any]:
    """Finance › Electricity cost — the fields exactly as they will be shown (prefilled)."""
    m = cost_model(workspace)
    v = get_settings(workspace)["values"]
    ref = reference_info(workspace)
    if m["periods"]:
        periods = m["periods"]
    elif ref:
        periods = [{k: p[k] for k in ("start", "end", "price", "free")} for p in ref["periods"]]
    else:
        periods = [{"start": "00:00", "end": "24:00", "price": 0.0, "free": False}]
    return {"workspace": workspace, "currency": m["currency"] if m["mode"] == "SOURCE_TOU" else WORKSPACES[workspace]["currency"],
            "currency_symbol": T.currency_symbol(WORKSPACES[workspace]["currency"]), "mode": m["mode"], "basis": m["basis"],
            "flat": v.get("procurement_cost_per_kwh"), "periods": periods, "source": m.get("source") or v.get("procurement_cost_source"),
            "note": m["note"], "reference_available": ref is not None, "reference": ref,
            "modes": (["SOURCE_TOU"] if ref else []) + ["TOU_SCHEDULE", "FLAT", "NONE"]}


def active_tariff(workspace: str) -> Optional[dict[str, Any]]:
    return list_tariffs(workspace)["active"]
