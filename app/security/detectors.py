"""Run-time statistical detectors — ADVISORY (flag for review; never reject unless EVISION_SECURITY_STATISTICAL_MODE=enforce).

v20.2 (pre-registered follow-up, research/security_detection/results/RESULTS_v20_2.md): the Forecast-Residual Detector
(D4) replaces the Contextual Anomaly Detector (C2) as the advisory runtime detector; C2 remains the fallback when no
+1 h forecast exists for an hour. Each workspace's detectors are fitted only on that workspace's own data:

* External Research Security Test Lab (archived ACN replay): Isolation Forest Baseline (refit with the original EVGuard
  procedure, checked against the archived threshold) + Forecast-Residual Detector (EVision forecaster fitted on the ACN
  training split; thresholds from the ACN calibration split) + C2 fallback.
* Mall Security Test Lab: Forecast-Residual Detector + C2 fallback fitted on SYNTHETIC Mall training / calibration data
  (app/security/mall_lab_data.py). Never ACN data.
* Mall production meters: Forecast-Residual Detector on the Mall forecaster's stored +1 h forecasts once ≥ 168 matured
  forecast/reading pairs exist for the charger (thresholds from those earlier pairs, then frozen); C2 fallback fitted on
  the charger's own signed history (≥ 21 days). Thresholds were fitted on SIMULATED Mall data: nothing here is validated
  on real Mall measurements.
* KU: no device-signed stream, no statistical detector.

No pickles are loaded. The archived Isolation Forest artifact (scikit-learn 1.9.1) is refit with the original code instead
(identical threshold and scores — research/security_detection/results/A_baseline_reproduction.json).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select

from app.security import config, contextual as ctx, forecast_residual as fr
from app.security.models import SecAccepted, SecDetectorModel, SecDetectorState

UTC = timezone.utc
HOUR = timedelta(hours=1)
_lock = threading.Lock()
_cache: dict[str, Any] = {}
MIN_MALL_DAYS = 21
MIN_PAIRS = 168
NAMES = {"B0": "Isolation Forest Baseline", "C2": "Contextual Anomaly Detector", "D4": "Forecast-Residual Detector"}


def runtime_candidate() -> tuple[str, str]:
    """(detector code, label) from the pre-registered studies; falls back to the v20.1 choice, then to C1."""
    p2 = config.STUDY_ROOT / "results" / "v20_2" / "D_detection_study.json"
    try:
        d = json.loads(p2.read_text())
        if d.get("runtime_replacement"):
            u = d["summary"]["UNSEEN"][d["runtime_replacement"]]
            return d["runtime_replacement"], f"ADVISORY — met the targets on {u['sites_passed']} of {u['sites']} unseen sites"
    except (OSError, KeyError, ValueError):
        pass
    try:
        d = json.loads((config.STUDY_ROOT / "results" / "B_detection_study.json").read_text())
        return d["runtime_advisory_detector"], d["runtime_label"]
    except (OSError, KeyError, ValueError):
        return "C1", "ADVISORY — UNVALIDATED (study results not found)"


def detector_name(code: str) -> str:
    return NAMES.get(code, code)


# ---------------------------------------------------------------- Isolation Forest Baseline (archived EVGuard model, refit)
def isolation_forest_baseline():
    with _lock:
        if "b0" in _cache:
            return _cache["b0"]
        import sys
        root = str(config.CONTRIB_ROOT)
        if root not in sys.path:
            sys.path.insert(0, root)
        from evguard.experiments import read_data, split_data
        from app.security.evguard_v1.anomaly import FrozenIsolationForest
        rows = read_data(config.CONTRIB_ROOT / "data" / "acn_hourly.csv")
        train, calibration, _ = split_data(rows)
        model = FrozenIsolationForest.fit(train, calibration)
        saved = json.loads((config.CONTRIB_ROOT / "results" / "model" / "model_metadata.json").read_text())
        model.compatibility = {"threshold_refit": model.threshold, "threshold_archived": saved["threshold"],
                               "identical": abs(model.threshold - saved["threshold"]) < 1e-9}
        _cache["b0"] = model
        return model


mohammed_isolation_forest = isolation_forest_baseline        # v20.1 name kept for compatibility


class B0Advisory:
    version = "if-calendar-v1 (refit)"

    def __init__(self, model):
        self.model = model

    def assess(self, packet):
        r = self.model.assess(packet)
        return {**r, "detector": NAMES["B0"], "detail": {"score": r["score"], "threshold": r["threshold"]}}


class Composite:
    def __init__(self, parts: list[Any], on_done=None):
        self.parts = parts
        self.on_done = on_done
        self.version = " + ".join(getattr(p, "version", "?") for p in parts)

    def assess(self, packet):
        results = [p.assess(dict(packet)) for p in self.parts]
        flagged = [r for r in results if r["is_anomaly"]]
        main = flagged[0] if flagged else results[-1]
        if self.on_done:
            self.on_done()
        return {"is_anomaly": bool(flagged), "score": main["score"], "threshold": main["threshold"],
                "trust_score": 40.0 if flagged else 100.0,
                "detector": " + ".join(r["detector"] for r in flagged) if flagged else "none flagged",
                "detail": {r["detector"]: {"flag": r["is_anomaly"], "score": r["score"], "threshold": r["threshold"],
                                           **({"context": r["detail"]} if isinstance(r.get("detail"), dict) else {})} for r in results}}


# ---------------------------------------------------------------- parameter storage
def _load(db, tenant, key, name) -> Optional[dict]:
    row = db.execute(select(SecDetectorModel).where(SecDetectorModel.tenant == tenant, SecDetectorModel.stream_key == key,
                                                    SecDetectorModel.detector == name)).scalars().first()
    return row.params if row else None


def _save(db, tenant, key, name, params) -> None:
    db.add(SecDetectorModel(tenant=tenant, stream_key=key, detector=name, version=params.get("version", "?"), params=params))
    db.flush()


def _conv(rows):
    return [(datetime.fromisoformat(r["measurement_timestamp_utc"]).astimezone(UTC), float(r["energy_kwh"])) for r in rows]


def _acn_split():
    import sys
    root = str(config.CONTRIB_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    from evguard.experiments import read_data, split_data
    tr, ca, te = split_data(read_data(config.CONTRIB_ROOT / "data" / "acn_hourly.csv"))
    return _conv(tr), _conv(ca), _conv(te)


def _lab_split(device):
    if device.source_dataset == "ACN":
        tr, ca, _ = _acn_split()
        return tr, ca, "archived ACN training / calibration split (External Research; no test data)"
    if device.source_dataset == "MALL_SIM_LAB":       # retired v20.2 synthetic lab (legacy tenant only)
        from app.security import mall_lab_data
        cid = device.device_id.replace("mall-lab-", "")
        tr, ca, _ = mall_lab_data.split(cid)
        return tr, ca, f"synthetic Mall charging data for {cid} (retired v20.2 lab)"
    from app.security import lab_fixtures
    tr, ca, label = lab_fixtures.split_for_device(device)
    return tr, ca, label + " — days 1–35 train, 36–49 calibration"


# ---------------------------------------------------------------- forecaster for the labs (fitted on the training split only)
def lab_model(device):
    key = f"lab-model:{device.tenant}:{device.source_dataset}:{device.device_id if device.source_dataset != 'ACN' else 'acn'}"
    with _lock:
        if key in _cache:
            return _cache[key]
    from app.team1_simulator_forecast import Team1QuantileForecaster
    tr, ca, _ = _lab_split(device)
    rec = [{"timestamp_hour": (t + HOUR).isoformat(), "energy_kwh": max(0.0, v)} for t, v in tr]
    model = Team1QuantileForecaster().fit(rec, issued_at=datetime(2026, 10, 28, tzinfo=UTC))
    with _lock:
        _cache[key] = model
    return model


def batch_p50(model, warm, series) -> dict[datetime, float]:
    """{hour_start: P50 of the +1 h forecast for that hour} computed from the observed history (horizon 1, batch)."""
    import pandas as pd
    from app import team1_simulator_forecast as tf
    times = [t + HOUR for t, _ in warm + series]                      # hour-end convention of the forecaster
    vals = [max(0.0, v) for _, v in warm + series]
    raw = pd.Series(vals, index=pd.DatetimeIndex(times).tz_convert(tf.PROFILE_TIMEZONE), dtype=float)
    origins, hist = tf._history_windows(raw, raw.ffill(limit=3))
    q = tf._quantiles(model.models[1], tf.feature_frame(hist, origins, 1))
    return {o.tz_convert("UTC").to_pydatetime(): float(row[1]) for o, row in zip(origins, q)}   # origin end = target start


def _lab_fr_params(db, tenant, device, key):
    params = _load(db, tenant, key, "forecast_residual")
    if params is None:
        tr, ca, src = _lab_split(device)
        p50 = batch_p50(lab_model(device), tr[-200:], ca)
        pairs = [(v, p50[t]) for t, v in ca if t in p50]
        params = fr.fit_params(pairs, sum(v for _, v in tr) / len(tr))
        params["fitted_on"] = src
        _save(db, tenant, key, "forecast_residual", params)
    return params


def _lab_c2_params(db, tenant, device, key):
    params = _load(db, tenant, key, "contextual")
    if params is None:
        tr, ca, src = _lab_split(device)
        params = ctx.fit_all(tr, ca)
        params["fitted_on"] = src
        _save(db, tenant, key, "contextual", params)
    return params


def _lab_predictor(db, tenant, device, stream_id):
    """P50 for hour t from the lab stream's own accepted history (requires the previous hour to be accepted)."""
    model = lab_model(device)

    def predict(t: datetime) -> Optional[float]:
        rows = db.execute(select(SecAccepted.source_time, SecAccepted.energy_kwh).where(
            SecAccepted.tenant == tenant, SecAccepted.stream_id == stream_id, SecAccepted.source_time < t)
            .order_by(SecAccepted.source_time.desc()).limit(400)).all()
        if not rows or rows[0][0].astimezone(UTC) != t - HOUR:
            return None
        rec = [{"timestamp_hour": (s.astimezone(UTC) + HOUR).isoformat(), "energy_kwh": max(0.0, float(v))} for s, v in reversed(rows)]
        try:
            res = model.predict(rec)
        except Exception:  # noqa: BLE001 — not enough contiguous history
            return None
        return next(f["p50_kwh"] for f in res["forecasts"] if f["horizon_hours"] == 1)
    return predict


# ---------------------------------------------------------------- Mall production
def _mall_c2_params(db, tenant, device, key):
    params = _load(db, tenant, key, "contextual")
    if params is not None:
        return params
    rows = db.execute(select(SecAccepted.source_time, SecAccepted.energy_kwh).where(
        SecAccepted.tenant == tenant, SecAccepted.device_id == device.device_id, SecAccepted.is_test.is_(False))
        .order_by(SecAccepted.source_time)).all()
    if not rows or (rows[-1][0] - rows[0][0]) < timedelta(days=MIN_MALL_DAYS):
        return None
    first, last = rows[0][0], rows[-1][0]
    cut = first + (last - first) * 2 / 3
    params = ctx.fit_all([(t.astimezone(UTC), float(v)) for t, v in rows if t <= cut],
                         [(t.astimezone(UTC), float(v)) for t, v in rows if t > cut])
    params["fitted_on"] = f"{device.device_id}: signed simulated history {first.isoformat()} → {last.isoformat()}"
    _save(db, tenant, key, "contextual", params)
    return params


def _mall_fr_params(db, tenant, device, key):
    params = _load(db, tenant, key, "forecast_residual")
    if params is not None:
        return params
    from app.mall import store as mstore
    from app.mall.models import MallForecastDB, MallMeterReadingDB
    cid = device.device_id.replace("mall-meter-", "")
    with mstore.session_scope() as m:
        fc = m.query(MallForecastDB.target_hour_end, MallForecastDB.p50_kwh).filter(
            MallForecastDB.target == cid, MallForecastDB.horizon_hours == 1).order_by(MallForecastDB.target_hour_end).all()
        act = {r.hour_end.astimezone(UTC): float(r.energy_kwh) for r in
               m.query(MallMeterReadingDB).filter(MallMeterReadingDB.charger_id == cid).all()}
    pairs = [(act[t.astimezone(UTC)], float(p)) for t, p in fc if t.astimezone(UTC) in act][-336:]
    if len(pairs) < MIN_PAIRS:
        return None
    params = fr.fit_params(pairs, sum(a for a, _ in pairs) / len(pairs))
    params["fitted_on"] = f"{cid}: last {len(pairs)} matured +1 h forecast / reading pairs of the simulated Mall (frozen)"
    _save(db, tenant, key, "forecast_residual", params)
    return params


def _mall_predictor(device):
    from app.mall import store as mstore
    from app.mall.models import MallForecastDB
    cid = device.device_id.replace("mall-meter-", "")

    def predict(t: datetime) -> Optional[float]:
        with mstore.session_scope() as m:
            row = m.query(MallForecastDB.p50_kwh).filter(MallForecastDB.target == cid, MallForecastDB.horizon_hours == 1,
                                                         MallForecastDB.target_hour_end == t + HOUR).first()
        return float(row[0]) if row else None
    return predict


# ---------------------------------------------------------------- engine hook
def provider(db, tenant: str, device, stream_id: str):
    """Return the advisory detector for this device / stream, or None (deterministic rules only)."""
    if config.statistical_mode() == "off":
        return None
    key = f"{device.device_id}:{device.stream_base}"
    if device.purpose == "security_lab" and (device.source_dataset == "KU_SYNTHETIC_TEST" or device.source_dataset.endswith("_HIST_TESTCOPY")):
        from app.security import lab_fixtures
        key = f"{key}:{lab_fixtures.FIXTURE_VERSION}"
    if device.purpose == "security_lab":
        c2p = _lab_c2_params(db, tenant, device, key)
        frp = _lab_fr_params(db, tenant, device, key)
        predictor = _lab_predictor(db, tenant, device, stream_id)
    elif device.purpose == "production_simulated":
        c2p = _mall_c2_params(db, tenant, device, key)
        frp = _mall_fr_params(db, tenant, device, key)
        predictor = _mall_predictor(device)
    else:
        return None
    if c2p is None and frp is None:
        return None
    skey = f"{key}:{stream_id}"
    c2_state = db.get(SecDetectorState, (tenant, skey, "C2"))
    sd = None
    if c2p is not None:
        sd = ctx.StreamDetector(c2p, "C2", dict(c2_state.state) if c2_state else None)
        for t, v in db.execute(select(SecAccepted.source_time, SecAccepted.energy_kwh).where(
                SecAccepted.tenant == tenant, SecAccepted.stream_id == stream_id).order_by(SecAccepted.source_time.desc()).limit(170)).all():
            sd.observe_accepted(t.astimezone(UTC), float(v))

    class _C2:
        version = sd.version if sd else "-"

        def assess(self, packet):
            return {**sd.assess(packet), "detector": NAMES["C2"]}

    fr_state = db.get(SecDetectorState, (tenant, skey, "D4"))
    det = fr.ForecastResidualDetector(frp, predictor, dict(fr_state.state) if fr_state else None,
                                      fallback=_C2() if sd else None, label=NAMES["D4"]) if frp else None

    def persist():
        for name, st in (("C2", sd.state if sd else None), ("D4", det.state if det else None)):
            if st is None:
                continue
            row = db.get(SecDetectorState, (tenant, skey, name))
            if row is None:
                db.add(SecDetectorState(tenant=tenant, stream_key=skey, detector=name, state=dict(st)))
            else:
                row.state = dict(st)

    parts = []
    if device.purpose == "security_lab" and device.source_dataset == "ACN":
        parts.append(B0Advisory(isolation_forest_baseline()))
    parts.append(det if det else _C2())
    return Composite(parts, on_done=persist)
