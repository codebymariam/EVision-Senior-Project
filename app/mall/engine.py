"""Mall Use Case (Simulated) — session-level charging simulator.

Charging demand is DERIVED from individual simulated sessions, never generated as random hourly numbers:

  arrivals (time-varying Poisson, weekday/weekend and shopping-hour profile, slow growth)
    → vehicle attributes (AC or DC wish, vehicle power limit, energy wanted, planned stay, patience)
    → charger assignment (free compatible charger; otherwise an explicit FIFO queue with patience; otherwise lost demand)
    → 5-minute power allocation under each charger rating, the vehicle limit, a DC taper and the SHARED SITE LIMIT
      (proportional scaling when the requested total exceeds the limit)
    → energy delivered only while the vehicle is actually charging (it can stay plugged in afterwards: idle time)
    → per-charger hourly meter readings = the exact sum of the 5-minute energies, so session energy reconciles with the
      hourly readings (a missing meter reading is reported as missing; the energy still exists in the session record).

Determinism: every random draw comes from a generator seeded by (seed, purpose, time index[, charger]), so the result
does not depend on how the run is split. Running 0→T in one go equals running 0→t, saving the state (JSON), and
continuing t→T. Everything produced here is SIMULATED.
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

import numpy as np

from app.mall import config as cfg

STEP_MIN = 5
STEPS_PER_HOUR = 60 // STEP_MIN
STEP = timedelta(minutes=STEP_MIN)
DT_H = STEP_MIN / 60.0
QUEUE_MAX = 8
ENGINE_VERSION = "mall-sessions-1.0"

# Expected arrivals per hour on a Monday–Thursday, by local hour (mall open 10:00–24:00; a few overnight visitors).
HOURLY_ARRIVALS = (0.12, 0.07, 0.04, 0.03, 0.03, 0.04, 0.12, 0.25, 0.42, 0.75, 1.35, 1.70,
                   2.00, 2.20, 2.00, 1.95, 2.20, 2.70, 3.30, 3.70, 3.80, 3.30, 2.20, 0.85)
WEEKDAY_FACTOR = (1.0, 1.0, 1.0, 1.0, 1.15, 1.35, 1.20)     # Mon … Sun (Fri busier, Sat/Sun weekend)
GROWTH_PER_DAY = 0.0015                                     # slow adoption growth, +0.15 % per day
DAY_SIGMA = 0.12                                            # day-to-day variation (log-normal)
P_FAULT_PER_DAY = 0.012                                     # charger goes OFFLINE (fault) on a given day
MAINTENANCE_EVERY_DAYS = 35                                 # planned UNAVAILABLE window 02:00–05:00
P_METER_MISSING = 0.003                                     # a charger's hourly meter reading is not reported


@dataclass
class EngineParams:
    seed: int = cfg.DEFAULT_SEED
    chargers: tuple = cfg.CHARGERS
    site_limit_kw: float = cfg.SITE_LIMIT_KW
    demand_multiplier: float = 1.0          # expansion scenarios: 1.0 = simulated baseline demand
    start: datetime = cfg.HISTORY_START
    faults: bool = True
    missing_meters: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"seed": self.seed, "chargers": [c.as_dict() for c in self.chargers], "site_limit_kw": self.site_limit_kw,
                "demand_multiplier": self.demand_multiplier, "start": self.start.isoformat(), "faults": self.faults,
                "missing_meters": self.missing_meters, "engine_version": ENGINE_VERSION}


def _rng(seed: int, *key: int) -> np.random.Generator:
    return np.random.default_rng([int(seed)] + [int(k) for k in key])


@dataclass
class Prices:
    customer_price_aed_per_kwh: float = 1.25
    purchase_tariff_aed_per_kwh: float = 0.40
    session_fee_aed: float = 0.0
    settings_version: Optional[int] = None

    @classmethod
    def from_settings(cls, s: dict[str, Any], version: Optional[int] = None) -> "Prices":
        return cls(float(s["customer_price_aed_per_kwh"]), float(s["purchase_tariff_aed_per_kwh"]),
                   float(s.get("session_fee_aed") or 0.0), version)


class MallEngine:
    """Stateful, resumable simulator. `state` is plain JSON-serialisable data."""

    def __init__(self, params: Optional[EngineParams] = None, state: Optional[dict[str, Any]] = None):
        self.p = params or EngineParams()
        self.specs = list(self.p.chargers)
        self.index = {c.charger_id: i for i, c in enumerate(self.specs)}
        self.state = state or {"step": 0, "connected": {}, "queue": [], "engine_version": ENGINE_VERSION}
        self._windows_cache: dict[int, list[dict[str, Any]]] = {}

    # ------------------------------------------------------------------ time
    def t(self, step: int | float) -> datetime:
        return self.p.start + timedelta(minutes=STEP_MIN * step)

    def iso(self, step: int | float) -> str:
        return self.t(step).isoformat()

    def hour_end(self, hour_index: int) -> datetime:
        return self.p.start + timedelta(hours=hour_index + 1)

    @property
    def clock(self) -> datetime:
        """End of the last fully simulated hour."""
        return self.hour_end(self.state["step"] // STEPS_PER_HOUR - 1)

    # ------------------------------------------------------------------ deterministic schedule
    def windows_for_day(self, day: int) -> list[dict[str, Any]]:
        if day in self._windows_cache:
            return self._windows_cache[day]
        out = []
        sp_day = 24 * STEPS_PER_HOUR
        for ci, c in enumerate(self.specs):
            if self.p.faults:
                r = _rng(self.p.seed, 3, day, ci)
                if r.random() < P_FAULT_PER_DAY:
                    start = day * sp_day + int(r.integers(7, 23)) * STEPS_PER_HOUR + int(r.integers(0, STEPS_PER_HOUR))
                    dur = int(r.integers(1 * STEPS_PER_HOUR, 6 * STEPS_PER_HOUR + 1))
                    out.append({"charger_id": c.charger_id, "status": "OFFLINE", "start_step": start, "end_step": start + dur,
                                "reason": "Simulated charger fault (communication / hardware error)"})
            if (day + ci * 7) % MAINTENANCE_EVERY_DAYS == 0 and day > 0:
                start = day * sp_day + 2 * STEPS_PER_HOUR
                out.append({"charger_id": c.charger_id, "status": "UNAVAILABLE", "start_step": start, "end_step": start + 3 * STEPS_PER_HOUR,
                            "reason": "Simulated planned maintenance (02:00–05:00)"})
        self._windows_cache[day] = out
        return out

    def status_at(self, charger_id: str, step: int) -> Optional[dict[str, Any]]:
        day = step // (24 * STEPS_PER_HOUR)
        for d in (day - 1, day):
            if d < 0:
                continue
            for w in self.windows_for_day(d):
                if w["charger_id"] == charger_id and w["start_step"] <= step < w["end_step"]:
                    return w
        return None

    def windows_iso(self, day: int) -> list[dict[str, Any]]:
        return [{**w, "start": self.iso(w["start_step"]), "end": self.iso(w["end_step"])} for w in self.windows_for_day(day)]

    def day_factor(self, day: int) -> float:
        return float(math.exp(_rng(self.p.seed, 2, day).normal(0.0, DAY_SIGMA)))

    def arrival_rate(self, step: int) -> float:
        t = self.t(step)
        day = step // (24 * STEPS_PER_HOUR)
        lam_h = HOURLY_ARRIVALS[t.hour] * WEEKDAY_FACTOR[t.weekday()] * self.day_factor(day) * (1 + GROWTH_PER_DAY * day)
        return lam_h * self.p.demand_multiplier / STEPS_PER_HOUR

    def arrivals(self, step: int) -> list[dict[str, Any]]:
        r = _rng(self.p.seed, 1, step)
        n = int(r.poisson(self.arrival_rate(step)))
        hour = self.t(step).hour
        out = []
        for k in range(n):
            want = "DC" if r.random() < (0.42 if 12 <= hour < 15 else 0.32) else "AC"
            ac_limit = float(r.choice([7.4, 11.0, 22.0], p=[0.3, 0.5, 0.2]))
            dc_limit = float(r.choice([40.0, 50.0, 100.0], p=[0.2, 0.4, 0.4]))
            req_ac = float(np.clip(r.lognormal(math.log(12.0), 0.5), 3.0, 45.0))
            req_dc = float(np.clip(r.lognormal(math.log(22.0), 0.4), 6.0, 55.0))
            dwell = float(np.clip(r.lognormal(math.log(95.0), 0.45), 30.0, 300.0))
            dc_idle = float(r.uniform(2.0, 10.0))
            flex = bool(r.random() < (0.30 if want == "AC" else 0.20))
            patience = float(r.uniform(10.0, 30.0) if want == "AC" else r.uniform(5.0, 20.0))
            bay = float(r.random())                                    # which free bay the driver picks
            out.append({"vehicle_ref": f"{step:07d}-{k:02d}", "arrival_step": step, "want": want, "ac_limit_kw": ac_limit,
                        "dc_limit_kw": dc_limit, "requested_kwh": req_dc if want == "DC" else req_ac, "requested_ac_kwh": req_ac,
                        "planned_stay_min": dwell, "dc_idle_min": dc_idle, "flexible": flex,
                        "patience_until_step": step + int(math.ceil(patience / STEP_MIN)), "bay": bay})
        return out

    def meter_missing(self, hour_index: int, charger_id: str) -> bool:
        if not self.p.missing_meters:
            return False
        return bool(_rng(self.p.seed, 4, hour_index, self.index[charger_id]).random() < P_METER_MISSING)

    # ------------------------------------------------------------------ helpers
    def _available(self, charger_id: str, step: int) -> bool:
        return self.status_at(charger_id, step) is None

    def _free(self, step: int) -> list[str]:
        busy = {s["charger_id"] for s in self.state["connected"].values()}
        return [c.charger_id for c in self.specs if c.charger_id not in busy and self._available(c.charger_id, step)]

    def _pick(self, v: dict[str, Any], free: list[str]) -> Optional[str]:
        want = [c for c in free if self.specs[self.index[c]].kind == v["want"]]
        if want:
            return want[min(len(want) - 1, int(v["bay"] * len(want)))]
        other = [c for c in free if self.specs[self.index[c]].kind != v["want"]]
        return other[min(len(other) - 1, int(v["bay"] * len(other)))] if (other and v["flexible"]) else None

    def _connect(self, v: dict[str, Any], charger_id: str, step: int) -> None:
        spec = self.specs[self.index[charger_id]]
        if spec.kind == "DC":
            vlimit = v["dc_limit_kw"]
            requested = v["requested_kwh"] if v["want"] == "DC" else v["requested_ac_kwh"]
            depart = step + int(math.ceil(75 / STEP_MIN))                       # DC bays: at most 75 minutes
        else:
            vlimit = v["ac_limit_kw"]
            requested = v["requested_ac_kwh"] if v["want"] == "DC" else v["requested_kwh"]
            depart = max(step + 1, v["arrival_step"] + int(math.ceil(v["planned_stay_min"] / STEP_MIN)))
        sid = f"MS-{v['vehicle_ref']}"
        self.state["connected"][sid] = {
            "session_id": sid, "charger_id": charger_id, "connector_id": spec.connector_ids[0], "charger_kind": spec.kind,
            "wanted": v["want"], "arrival_step": v["arrival_step"], "connect_step": step, "charge_start": None, "charge_end": None,
            "depart_step": depart, "requested_kwh": requested, "delivered_kwh": 0.0, "vehicle_limit_kw": vlimit,
            "max_feasible_kw": min(vlimit, spec.rated_kw), "peak_kw": 0.0, "hourly": {}, "charging": True,
            "status": "ACTIVE", "interruption": None, "dc_idle_min": v["dc_idle_min"],
        }

    def _session_record(self, s: dict[str, Any], prices: Optional[Prices], final_step: Optional[int]) -> dict[str, Any]:
        cs, ce = s["charge_start"], s["charge_end"]
        ch_h = ((ce if ce is not None else (final_step if final_step is not None else self.state["step"])) - cs) * DT_H if cs is not None else 0.0
        energy = s["delivered_kwh"]
        rec = {
            "session_id": s["session_id"], "charger_id": s["charger_id"], "connector_id": s["connector_id"],
            "charger_kind": s["charger_kind"], "wanted_kind": s["wanted"],
            "arrival_at": self.iso(s["arrival_step"]), "connected_at": self.iso(s["connect_step"]),
            "charge_start_at": self.iso(cs) if cs is not None else None,
            "charge_end_at": self.iso(ce) if ce is not None else None,
            "departure_at": self.iso(final_step) if final_step is not None else None,
            "energy_kwh": energy, "requested_kwh": s["requested_kwh"],
            "charging_minutes": round(ch_h * 60.0, 3),
            "connected_minutes": round(((final_step if final_step is not None else self.state["step"]) - s["connect_step"]) * STEP_MIN, 3),
            "queue_wait_minutes": (s["connect_step"] - s["arrival_step"]) * STEP_MIN,
            "avg_power_kw": (energy / ch_h) if ch_h > 1e-9 else 0.0, "peak_power_kw": s["peak_kw"],
            "max_feasible_kw": s["max_feasible_kw"], "vehicle_limit_kw": s["vehicle_limit_kw"],
            "status": s["status"], "interruption_reason": s["interruption"],
            "hourly_kwh": {k: v for k, v in sorted(s["hourly"].items())},
            "data_kind": "SIMULATED",
        }
        rec["idle_minutes"] = round(max(0.0, rec["connected_minutes"] - rec["charging_minutes"]), 3)
        if prices is not None:
            rec.update({"customer_price_aed_per_kwh": prices.customer_price_aed_per_kwh,
                        "purchase_tariff_aed_per_kwh": prices.purchase_tariff_aed_per_kwh,
                        "session_fee_aed": prices.session_fee_aed if energy > 0 else 0.0,
                        "billed_aed": energy * prices.customer_price_aed_per_kwh + (prices.session_fee_aed if energy > 0 else 0.0),
                        "purchase_cost_aed": energy * prices.purchase_tariff_aed_per_kwh,
                        "settings_version": prices.settings_version})
        return rec

    def _finish(self, sid: str, step: int, prices: Prices, ended: list) -> None:
        s = self.state["connected"].pop(sid)
        if s["charging"] and s["charge_start"] is not None and s["charge_end"] is None:
            s["charge_end"] = step
        if s["status"] == "ACTIVE":
            s["status"] = "COMPLETED" if s["delivered_kwh"] >= s["requested_kwh"] - 1e-6 else "ENDED_BY_DRIVER"
        ended.append(self._session_record(s, prices, step))

    # ------------------------------------------------------------------ simulation
    def step_once(self, prices: Prices, acc: dict[str, Any]) -> None:
        st = self.state
        s = st["step"]
        hour_index = s // STEPS_PER_HOUR
        hour_key = self.hour_end(hour_index).isoformat()

        # 1. faults / maintenance: a session on a charger that becomes unavailable is interrupted
        for sid, ses in list(st["connected"].items()):
            w = self.status_at(ses["charger_id"], s)
            if w is not None and ses["status"] == "ACTIVE":
                ses["status"] = "INTERRUPTED"
                ses["interruption"] = w["reason"]
                if ses["charging"]:
                    ses["charging"] = False
                    if ses["charge_start"] is not None:
                        ses["charge_end"] = s
                delay = int(_rng(self.p.seed, 5, s, self.index[ses["charger_id"]]).integers(1, 4))
                ses["depart_step"] = min(ses["depart_step"], s + delay)
        # 2. departures
        for sid in [k for k, v in st["connected"].items() if v["depart_step"] <= s]:
            self._finish(sid, s, prices, acc["ended"])
        # 3. queue: abandonment, then FIFO assignment
        keep = []
        for v in st["queue"]:
            if v["patience_until_step"] <= s:
                acc["unserved"].append(self._unserved(v, s, "WAITED_TOO_LONG"))
            else:
                keep.append(v)
        st["queue"] = keep
        remaining = []
        for v in st["queue"]:
            c = self._pick(v, self._free(s))
            if c is not None:
                self._connect(v, c, s)
            else:
                remaining.append(v)
        st["queue"] = remaining
        # 4. new arrivals
        for v in self.arrivals(s):
            acc["arrivals"] += 1
            c = self._pick(v, self._free(s))     # queued vehicles were offered free chargers first (step 3)
            if c is not None:
                self._connect(v, c, s)
            elif len(st["queue"]) < QUEUE_MAX:
                st["queue"].append(v)
            else:
                acc["unserved"].append(self._unserved(v, s, "QUEUE_FULL"))
        # 5. power allocation under ratings and the shared site limit
        req: dict[str, float] = {}
        for sid, ses in st["connected"].items():
            if not ses["charging"] or ses["status"] != "ACTIVE":
                continue
            p = ses["max_feasible_kw"]
            if ses["charger_kind"] == "DC":                          # DC taper over the last 20 % of the energy wanted
                frac = ses["delivered_kwh"] / max(ses["requested_kwh"], 1e-9)
                if frac > 0.8:
                    p *= max(0.35, (1.0 - frac) / 0.2)
            req[sid] = p
        total_req = sum(req.values())
        scale = min(1.0, self.p.site_limit_kw / total_req) if total_req > 0 else 1.0
        site_kw = 0.0
        for sid, p_req in req.items():
            ses = st["connected"][sid]
            p = p_req * scale
            rem = ses["requested_kwh"] - ses["delivered_kwh"]
            e = min(rem, p * DT_H)
            if e <= 0:
                continue
            if ses["charge_start"] is None:
                ses["charge_start"] = s
            ses["delivered_kwh"] += e
            ses["hourly"][hour_key] = ses["hourly"].get(hour_key, 0.0) + e
            ses["peak_kw"] = max(ses["peak_kw"], p)
            acc["charger_kwh"][ses["charger_id"]] += e
            acc["charger_peak_kw"][ses["charger_id"]] = max(acc["charger_peak_kw"][ses["charger_id"]], p)
            site_kw += p
            acc["curtailed_kwh"] += (p_req - p) * DT_H
            if ses["requested_kwh"] - ses["delivered_kwh"] <= 1e-9:
                ses["charging"] = False
                ses["charge_end"] = s + (e / p) / DT_H if p > 0 else s + 1
                if ses["charger_kind"] == "DC":
                    ses["depart_step"] = min(ses["depart_step"], int(math.ceil(ses["charge_end"] + ses["dc_idle_min"] / STEP_MIN)))
        acc["peak_site_kw"] = max(acc["peak_site_kw"], site_kw)
        acc["limit_binding_steps"] += 1 if scale < 1.0 else 0
        acc["max_active"] = max(acc["max_active"], sum(1 for v in st["connected"].values() if v["charging"]))
        acc["max_connected"] = max(acc["max_connected"], len(st["connected"]))
        acc["max_queue"] = max(acc["max_queue"], len(st["queue"]))
        st["step"] = s + 1

    def _unserved(self, v: dict[str, Any], step: int, reason: str) -> dict[str, Any]:
        return {"event_id": f"MU-{v['vehicle_ref']}", "arrival_at": self.iso(v["arrival_step"]), "left_at": self.iso(step),
                "wanted_kind": v["want"], "requested_kwh": v["requested_kwh"], "waited_minutes": (step - v["arrival_step"]) * STEP_MIN,
                "reason": reason, "data_kind": "SIMULATED"}

    def advance_hour(self, prices: Optional[Prices] = None) -> dict[str, Any]:
        """Simulate the next complete hour and return its packet (what a charging-management system would report)."""
        prices = prices or Prices()
        assert self.state["step"] % STEPS_PER_HOUR == 0, "engine must be on an hour boundary"
        h = self.state["step"] // STEPS_PER_HOUR
        acc = {"ended": [], "unserved": [], "arrivals": 0, "charger_kwh": {c.charger_id: 0.0 for c in self.specs},
               "charger_peak_kw": {c.charger_id: 0.0 for c in self.specs}, "curtailed_kwh": 0.0, "peak_site_kw": 0.0,
               "limit_binding_steps": 0, "max_active": 0, "max_connected": 0, "max_queue": 0}
        for _ in range(STEPS_PER_HOUR):
            self.step_once(prices, acc)
        hour_end = self.hour_end(h)
        readings = []
        for c in self.specs:
            missing = self.meter_missing(h, c.charger_id)
            readings.append({"charger_id": c.charger_id, "energy_kwh": acc["charger_kwh"][c.charger_id],
                             "peak_kw": acc["charger_peak_kw"][c.charger_id], "missing": missing})
        day = (h * STEPS_PER_HOUR) // (24 * STEPS_PER_HOUR)
        windows = [w for w in self.windows_iso(day) if h * STEPS_PER_HOUR <= w["start_step"] < (h + 1) * STEPS_PER_HOUR]
        return {
            "hour_end": hour_end.isoformat(), "hour_index": h, "engine_version": ENGINE_VERSION,
            "readings": readings,
            "site": {"peak_kw": acc["peak_site_kw"], "energy_kwh": sum(acc["charger_kwh"].values()), "limit_kw": self.p.site_limit_kw,
                     "limit_binding_minutes": acc["limit_binding_steps"] * STEP_MIN, "curtailed_kwh": acc["curtailed_kwh"],
                     "max_charging_sessions": acc["max_active"], "max_connected_sessions": acc["max_connected"],
                     "max_queue": acc["max_queue"], "arrivals": acc["arrivals"]},
            "sessions_ended": acc["ended"],
            "sessions_active": [self._session_record(s, prices, None) for s in self.state["connected"].values()],
            "unserved": acc["unserved"],
            "status_windows": [{k: w[k] for k in ("charger_id", "status", "start", "end", "reason")} for w in windows],
            "queue_now": len(self.state["queue"]),
            "data_kind": "SIMULATED",
        }

    def run_hours(self, n: int, prices: Optional[Prices] = None) -> list[dict[str, Any]]:
        return [self.advance_hour(prices) for _ in range(n)]

    def dump_state(self) -> str:
        return json.dumps(self.state, sort_keys=True)

    @classmethod
    def from_state(cls, params: EngineParams, state_json: str) -> "MallEngine":
        return cls(params, json.loads(state_json))
