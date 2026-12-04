"""EVision v20.2 security detection follow-up (pre-registered: PREREGISTRATION_v20_2.json).

Development sites (revealed in v20.1): ACN + 7 Norway sites. Unseen sites: Norway TRO + 8 UrbanEV zones selected by a
hash rule. Candidates D1–D3 (app/security/contextual_v2.py) and D4 (forecast-residual EWMA with EVision's forecaster) are
compared with the Isolation Forest Baseline (B0), the v20.1 runtime detector C2 and rules only.

    .venv/bin/python research/security_detection/run_study_v20_2.py [--part D|E|all]

Part D: detection metrics.  Part E: forecast coverage / contamination on unseen sites with EVision's forecaster.
Outputs: research/security_detection/results/v20_2/. Offline: no database, no network, no KU data.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_study as v1                                    # noqa: E402  (v20.1 study: data, attacks, metrics — unchanged)
from app.security import contextual as ctx                # noqa: E402
from app.security import contextual_v2 as c2v             # noqa: E402

OUT = HERE / "results" / "v20_2"
PREREG = json.loads((HERE / "PREREGISTRATION_v20_2.json").read_text())
UTC = timezone.utc
DETECTORS = ["rules_only", "B0", "C2", "D1", "D2", "D3", "D4"]
ATTACKS = v1.ATTACKS


def prereg_digest() -> str:
    return hashlib.sha256((HERE / "PREREGISTRATION_v20_2.json").read_bytes()).hexdigest()


def split(name, kind, s):
    a, b = int(len(s) * 0.6), int(len(s) * 0.8)
    return {"name": name, "kind": kind, "train": s[:a], "calib": s[a:b], "test": s[b:]}


def datasets():
    dev = [v1.acn_series()]
    for d in v1.norway_series():
        d["kind"] = "DEVELOPMENT_FRESH_V20_1"
        dev.append(d)
    unseen = []
    by = defaultdict(list)
    with v1.NORWAY_FILE.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["location"] == "TRO":
                by["TRO"].append((datetime.fromisoformat(r["timestamp_hour"]).replace(tzinfo=UTC), float(r["energy_kwh"])))
    unseen.append(split("NORWAY_TRO", "UNSEEN", sorted(by["TRO"])))
    zones = defaultdict(list)
    with (HERE / "inputs" / "urbanev_unseen_zones.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            zones[r["location"]].append((datetime.fromisoformat(r["timestamp_hour"]).replace(tzinfo=UTC), float(r["energy_kwh"])))
    for z in json.loads((HERE / "inputs" / "urbanev_unseen_zones.provenance.json").read_text())["selected"]:
        s = sorted(zones[z])
        assert all(b[0] - a[0] == timedelta(hours=1) for a, b in zip(s, s[1:]))
        unseen.append(split(f"URBANEV_{z}", "UNSEEN", s))
    return dev, unseen


def attack_params(ds):
    if ds["name"] == "ACN_CALTECH_2":
        return {"mode": "mohammed_absolute", "limit": 500.0}
    tv = np.asarray([v for _, v in ds["train"]])
    return {"mode": "scaled", "p90": float(np.percentile(tv, 90)), "mean": float(tv.mean()), "limit": 2.0 * float(tv.max())}


def seeds_for(ds):
    if ds["name"] == "ACN_CALTECH_2":
        return (11, 29, 47)
    return (101, 202, 303) if ds["kind"] != "UNSEEN" else tuple(PREREG["unseen_sites"]["seeds"])


def wire_for(ds, scenario, seed, ap):
    test = ds["test"]
    episodes = v1.mexp.episodes_for(len(test), seed) if scenario != "clean" else []
    rng = np.random.default_rng(seed)
    out = []
    for j, (t, v) in enumerate(test):
        ep = v1.mexp.episode_at(j, episodes)
        out.append((t, v1.mutate(v, scenario, ep, j, rng, ap) if ep else v, ep))
    return out, episodes


# ---------------------------------------------------------------- D4: forecaster residuals (batch, horizon 1)
class D4Model:
    def __init__(self, ds):
        import pandas as pd
        from app import team1_simulator_forecast as tf
        self.tf, self.pd = tf, pd
        rec = [{"timestamp_hour": t.isoformat(), "energy_kwh": max(0.0, v)} for t, v in ds["train"]]
        self.model = tf.Team1QuantileForecaster().fit(rec, issued_at=datetime(2026, 10, 28, tzinfo=UTC))
        self.mean = float(np.mean([v for _, v in ds["train"]]))
        cal_res = self.residuals(ds["train"][-200:], ds["calib"])
        r = np.asarray([x for x in cal_res if x is not None])
        self.scale = float(1.4826 * np.median(np.abs(r - np.median(r))) + 0.1 * self.mean)
        zs = [x / self.scale for x in r]
        self.tau = float(np.quantile(np.abs(zs), 0.995))
        self.h = c2v._first(c2v.GRID_E, lambda g: c2v.ewma_alarms(zs, g))

    def residuals(self, warm, series):
        tf, pd = self.tf, self.pd
        times = [t for t, _ in warm] + [t for t, _ in series]
        vals = [max(0.0, v) for _, v in warm] + [max(0.0, v) for _, v in series]
        raw = pd.Series(vals, index=pd.DatetimeIndex(times).tz_convert(tf.PROFILE_TIMEZONE), dtype=float)
        origins, hist = tf._history_windows(raw, raw.ffill(limit=3))
        q = tf._quantiles(self.model.models[1], tf.feature_frame(hist, origins, 1))
        p50 = {o: float(row[1]) for o, row in zip(origins, q)}
        out = []
        for t, v in series:
            o = pd.Timestamp(t).tz_convert(tf.PROFILE_TIMEZONE) - pd.Timedelta(hours=1)
            out.append(None if o not in p50 else max(0.0, v) - p50[o])
        return out


def run_detector(ds, det, wire, ap, fits):
    """Returns events (enforce semantics for B0 / C2 / D1–D3; advisory forecaster input for D4)."""
    params, b0, p2, d4 = fits["params"], fits["b0"], fits["p2"], fits.get("d4")
    test = ds["test"]
    sd = None
    if det == "C2":
        sd = ctx.StreamDetector(params, "C2")
    elif det in ("D1", "D2", "D3"):
        sd = c2v.StreamDetectorV2(p2, det)
    if sd is not None:
        for t, v in ds["calib"][-168:]:
            sd.observe_accepted(t, v)
            if det in ("D1", "D2", "D3"):
                sd.step(t, v)          # warm the memory on clean calibration tail (never scored)
                sd.observe_accepted(t, v)
    b0s = None
    if det == "B0":
        b0s = b0.model.score_samples(v1.mexp.features([{"measurement_timestamp_utc": t.isoformat(), "energy_kwh": max(0.0, x)}
                                                       for t, x, _ in wire]))
    d4z = None
    if det == "D4":
        res = d4.residuals(ds["calib"][-200:], [(t, x) for t, x, _ in wire])
        d4z = [None if r is None else r / d4.scale for r in res]
        e = 0.0
    events = []
    for j, (t, x, ep) in enumerate(wire):
        rule = x < 0 or x > ap["limit"]
        alarm = False
        if not rule and det != "rules_only":
            if det == "B0":
                alarm = bool(b0s[j] < b0.threshold)
            elif det == "D4":
                z = d4z[j]
                if z is not None:
                    e = c2v.LAMBDA * c2v._clip(z) + (1 - c2v.LAMBDA) * e
                    alarm = abs(e) > d4.h or abs(z) > d4.tau
            else:
                alarm = sd.step(t, x)["is_anomaly"]
        rejected = rule or alarm
        if sd is not None and not rejected:
            sd.observe_accepted(t, x)
        events.append({"j": j, "t": t, "truth": test[j][1], "wire": x, "malicious": ep is not None,
                       "episode": ep["episode_id"] if ep else None, "rejected": rejected, "rule": rule})
    return events


def part_d():
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    dev, unseen = datasets()
    rows, fits_out, verdicts = [], [], []
    for ds in dev + unseen:
        ap = attack_params(ds)
        params = ctx.fit_all(ds["train"], ds["calib"])
        p2 = c2v.fit_v2(ds["train"], ds["calib"])
        if ds["name"] == "ACN_CALTECH_2":
            b0 = v1.FrozenIsolationForest.fit(ds["train_rows"], ds["calib_rows"])
        else:
            b0 = v1.FrozenIsolationForest.fit(v1.as_packets(ds["train"]), v1.as_packets(ds["calib"]))
        fits = {"params": params, "b0": b0, "p2": p2, "d4": D4Model(ds)}
        fits_out.append({"dataset": ds["name"], "kind": ds["kind"], "train": len(ds["train"]), "calib": len(ds["calib"]),
                         "test": len(ds["test"]), "c2_tau": params["c2_tau"], "c2_tau_half": p2["c2_tau_half"],
                         "d1_tau_p": p2["d1_tau_p"], "d2_h": p2["d2_h"], "d3_h": p2["d3_h"], "d4_tau": fits["d4"].tau,
                         "d4_h": fits["d4"].h, "b0_threshold": b0.threshold})
        clean_wire, _ = wire_for(ds, "clean", 0, ap)
        per = {}
        for det in DETECTORS:
            clean = run_detector(ds, det, clean_wire, ap, fits)
            fpr = sum(e["rejected"] for e in clean) / len(clean)
            rows.append({"dataset": ds["name"], "kind": ds["kind"], "detector": det, "scenario": "clean", "seed": None,
                         "clean_fpr": fpr, "clean_false_alarms": sum(e["rejected"] for e in clean), "test_hours": len(clean)})
            agg = defaultdict(list)
            for sc in ATTACKS:
                for seed in seeds_for(ds):
                    wire, eps = wire_for(ds, sc, seed, ap)
                    ev = run_detector(ds, det, wire, ap, fits)
                    m = v1.metrics_for(ev, eps, clean)
                    rows.append({"dataset": ds["name"], "kind": ds["kind"], "detector": det, "scenario": sc, "seed": seed,
                                 "clean_fpr": fpr, **m})
                    agg[sc].append(m)
            rate = {sc: statistics.mean(m["episode_detection_rate_new"] for m in agg[sc]) for sc in ATTACKS}
            delay = {sc: [m["median_delay_new_h"] for m in agg[sc] if m["median_delay_new_h"] is not None] for sc in ATTACKS}
            v = {"dataset": ds["name"], "kind": ds["kind"], "detector": det, "clean_fpr": fpr,
                 **{f"episode_rate_{sc.split('_')[1]}": rate[sc] for sc in ATTACKS},
                 **{f"recall_{sc.split('_')[1]}": statistics.mean(m["recall"] for m in agg[sc]) for sc in ATTACKS},
                 **{f"missed_attack_hours_{sc.split('_')[1]}": sum(m["fn"] for m in agg[sc]) for sc in ATTACKS},
                 **{f"median_delay_h_{sc.split('_')[1]}": (statistics.median(delay[sc]) if delay[sc] else None) for sc in ATTACKS},
                 "passes": fpr <= 0.02 and rate["signed_spike"] >= 0.9 and rate["signed_drift"] >= 0.5 and rate["signed_bias"] >= 0.5}
            verdicts.append(v)
            per[det] = v
        print(f"  {ds['name']:<22} " + "  ".join(f"{d}:{'P' if per[d]['passes'] else '-'} fpr {per[d]['clean_fpr']:.3f}" for d in DETECTORS),
              f"({time.time() - t0:.0f} s)", flush=True)
    summary = {}
    for kind in ("DEVELOPMENT", "UNSEEN"):
        for det in DETECTORS:
            sel = [v for v in verdicts if v["detector"] == det and (v["kind"] == "UNSEEN") == (kind == "UNSEEN")]
            summary.setdefault(kind, {})[det] = {
                "sites": len(sel), "sites_passed": sum(v["passes"] for v in sel),
                "median_clean_fpr": statistics.median(v["clean_fpr"] for v in sel),
                **{f"mean_episode_rate_{a}": statistics.mean(v[f"episode_rate_{a}"] for v in sel) for a in ("spike", "bias", "drift")},
                **{f"mean_recall_{a}": statistics.mean(v[f"recall_{a}"] for v in sel) for a in ("spike", "bias", "drift")},
                **{f"missed_attack_hours_{a}": sum(v[f"missed_attack_hours_{a}"] for v in sel) for a in ("spike", "bias", "drift")}}
    u = summary["UNSEEN"]
    need = int(np.ceil(0.75 * u["C2"]["sites"]))
    enforce = [d for d in ("D1", "D2", "D3", "D4") if u[d]["sites_passed"] >= need]
    better = [d for d in ("D1", "D2", "D3", "D4") if u[d]["sites_passed"] > u["C2"]["sites_passed"]
              and u[d]["median_clean_fpr"] <= u["C2"]["median_clean_fpr"] + 0.005]
    best = max(better, key=lambda d: (u[d]["sites_passed"], -u[d]["median_clean_fpr"])) if better else None
    out = {"part": "D", "preregistration_sha256": prereg_digest(), "fits": fits_out, "summary": summary,
           "enforce_eligible": enforce, "runtime_replacement": best,
           "decision": (f"{best} replaces C2 as advisory runtime detector" if best else "C2 stays the advisory runtime detector") +
                       ("; " + ",".join(enforce) + " eligible for enforcement" if enforce else "; no candidate eligible for enforcement"),
           "elapsed_s": round(time.time() - t0, 1)}
    v1.write_csv(OUT / "D_detection_metrics.csv", rows)
    v1.write_csv(OUT / "D_site_verdicts.csv", verdicts)
    (OUT / "D_detection_study.json").write_text(json.dumps(out, indent=2, default=str))
    print(json.dumps({k: {d: (s["sites_passed"], round(s["median_clean_fpr"], 4)) for d, s in v.items()} for k, v in summary.items()}))
    print("Decision:", out["decision"])
    return out


def part_e():
    """Forecast coverage / contamination with EVision's forecaster (enforce semantics) on unseen sites."""
    import pandas as pd
    from app import team1_simulator_forecast as tf
    t0 = time.time()
    _, unseen = datasets()
    pick = [unseen[0], unseen[1], unseen[2]]
    rows = []
    for ds in pick:
        ap = attack_params(ds)
        params = ctx.fit_all(ds["train"], ds["calib"])
        p2 = c2v.fit_v2(ds["train"], ds["calib"])
        b0 = v1.FrozenIsolationForest.fit(v1.as_packets(ds["train"]), v1.as_packets(ds["calib"]))
        fits = {"params": params, "b0": b0, "p2": p2}
        rec = [{"timestamp_hour": t.isoformat(), "energy_kwh": max(0.0, v)} for t, v in ds["train"] + ds["calib"]]
        model = tf.Team1QuantileForecaster().fit(rec, issued_at=datetime(2026, 10, 28, tzinfo=UTC))
        warm = ds["calib"][-200:]
        times = [t for t, _ in warm] + [t for t, _ in ds["test"]]
        n = len(ds["test"])

        def origins_ok(values):
            raw = pd.Series(values, index=pd.DatetimeIndex(times).tz_convert(tf.PROFILE_TIMEZONE), dtype=float)
            origins, _ = tf._history_windows(raw, raw.ffill(limit=3))
            return set(origins)

        for sc in ("signed_spike", "signed_bias"):
            for seed in PREREG["unseen_sites"]["seeds"]:
                wire, _ = wire_for(ds, sc, seed, ap)
                truth = [v for _, v in ds["test"]]
                for det in ("rules_only", "B0", "C2", "D1", "D2", "D3"):
                    ev = run_detector(ds, det, wire, ap, fits)
                    acc = [None if e["rejected"] else e["wire"] for e in ev]
                    vals = [v for _, v in warm] + [np.nan if x is None else max(0.0, x) for x in acc]
                    ok = origins_ok(vals)
                    ots = [pd.Timestamp(t).tz_convert(tf.PROFILE_TIMEZONE) for t, _ in ds["test"]]
                    issued = [j for j in range(n - 24) if ots[j] in ok]
                    contaminated = [j for j in issued if any(acc[k] is not None and abs(acc[k] - truth[k]) > 1e-9
                                                             for k in range(max(0, j - 167), j + 1))]
                    rows.append({"dataset": ds["name"], "scenario": sc, "seed": seed, "policy": det,
                                 "coverage": len(issued) / (n - 24), "contaminated_share": len(contaminated) / len(issued) if issued else None})
        print(f"  {ds['name']}: impact done ({time.time() - t0:.0f} s)", flush=True)
    v1.write_csv(OUT / "E_forecast_impact_unseen.csv", rows)
    agg = defaultdict(list)
    for r in rows:
        agg[(r["scenario"], r["policy"])].append(r)
    summ = [{"scenario": k[0], "policy": k[1], "coverage": statistics.mean(x["coverage"] for x in v),
             "contaminated_share": statistics.mean(x["contaminated_share"] or 0 for x in v), "runs": len(v)} for k, v in sorted(agg.items())]
    (OUT / "E_forecast_impact_unseen.json").write_text(json.dumps({"part": "E", "preregistration_sha256": prereg_digest(),
                                                                   "sites": [d["name"] for d in pick], "summary": summ}, indent=2))
    for s in summ:
        print(f"  {s['scenario']:<13} {s['policy']:<10} coverage {s['coverage']:.3f} contaminated {s['contaminated_share']:.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default="all", choices=["D", "E", "all"])
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    print("Pre-registration v20.2 sha256:", prereg_digest())
    if a.part in ("D", "all"):
        part_d()
    if a.part in ("E", "all"):
        part_e()


if __name__ == "__main__":
    main()
