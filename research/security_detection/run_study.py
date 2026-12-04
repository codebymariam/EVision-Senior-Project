"""EVision v20.1 security detection study (pre-registered: PREREGISTRATION.json).

Part A  reproduces Mohammed's Isolation Forest baseline with his own code (contrib/…/evguard) in EVision's
        environment and compares with his saved summary.json — nothing of his is overwritten.
Part B  evaluates the pre-registered candidates C1–C4 and the baseline B0 on (i) Mohammed's ACN data
        (DEVELOPMENT: his test period was already revealed) and (ii) seven untouched Norway sites (FRESH).
Part C  forecast / decision impact with EVision's production forecaster (Team1QuantileForecaster) and EVision's
        target-hour awareness rule + one-hour CVaR demonstration.

    .venv/bin/python research/security_detection/run_study.py [--part A|B|C|all]

Outputs go to research/security_detection/results/. Offline: no database, no network, no KU data.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
MOHAMMED = ROOT / "contrib" / "mohammed_cybersecurity" / "SDP2_Cybersecurity"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(MOHAMMED))

from evguard import experiments as mexp                     # noqa: E402  (Mohammed's original code)
from evguard.anomaly import FrozenIsolationForest           # noqa: E402
from app.security import contextual as ctx                  # noqa: E402

PREREG = json.loads((HERE / "PREREGISTRATION.json").read_text())
NORWAY_FILE = ROOT / "research" / "ku_transfer" / "inputs" / "Norway_Hourly_Demand_corrected.csv"
UTC = timezone.utc
DETECTORS = ["rules_only", "B0", "C1", "C2", "C3", "C4"]
ATTACKS = ["signed_spike", "signed_bias", "signed_drift"]


def prereg_digest() -> str:
    return hashlib.sha256((HERE / "PREREGISTRATION.json").read_bytes()).hexdigest()


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


# ============================================================================ data
def acn_series():
    rows = mexp.read_data(MOHAMMED / "data" / "acn_hourly.csv")
    tr, ca, te = mexp.split_data(rows)
    conv = lambda rs: [(datetime.fromisoformat(r["measurement_timestamp_utc"]), float(r["energy_kwh"])) for r in rs]
    return {"name": "ACN_CALTECH_2", "kind": "DEVELOPMENT", "train": conv(tr), "calib": conv(ca), "test": conv(te),
            "train_rows": tr, "calib_rows": ca, "test_rows": te}


def norway_series():
    by: dict[str, list] = defaultdict(list)
    with NORWAY_FILE.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["location"] in PREREG["fresh_holdouts"]["sites"]:
                # Naive local Norway time used as the series clock (declared simulation convention, like Mohammed's ACN).
                by[r["location"]].append((datetime.fromisoformat(r["timestamp_hour"]).replace(tzinfo=UTC), float(r["energy_kwh"])))
    out = []
    for site in PREREG["fresh_holdouts"]["sites"]:
        s = sorted(by[site])
        assert all(b[0] - a[0] == timedelta(hours=1) for a, b in zip(s, s[1:])), f"{site} not contiguous"
        a, b = int(len(s) * 0.6), int(len(s) * 0.8)
        out.append({"name": f"NORWAY_{site}", "kind": "FRESH", "train": s[:a], "calib": s[a:b], "test": s[b:]})
    return out


def as_packets(series):
    return [{"measurement_timestamp_utc": t.isoformat(), "energy_kwh": float(v)} for t, v in series]


# ============================================================================ attacks
def attack_params(ds):
    tv = np.asarray([v for _, v in ds["train"]])
    if ds["kind"] == "DEVELOPMENT":
        return {"mode": "mohammed_absolute", "limit": 500.0}
    return {"mode": "scaled", "p90": float(np.percentile(tv, 90)), "mean": float(tv.mean()), "limit": 2.0 * float(tv.max())}


def mutate(value, scenario, ep, j, rng, ap):
    if ap["mode"] == "mohammed_absolute":     # Mohammed's exact definitions (experiments.mutate_packet)
        if scenario == "signed_spike":
            return value + float(rng.uniform(70, 140))
        if scenario == "signed_bias":
            return value * 1.15 + 1.0
        if scenario == "signed_drift":
            f = (j - ep["start_index"] + 1) / ep["length"]
            return value * (1 + 0.45 * f) + 2.0 * f
    else:
        if scenario == "signed_spike":
            return value + float(rng.uniform(1.375, 2.75)) * ap["p90"]
        if scenario == "signed_bias":
            return value * 1.15 + 0.0405 * ap["mean"]
        if scenario == "signed_drift":
            f = (j - ep["start_index"] + 1) / ep["length"]
            return value * (1 + 0.45 * f) + 0.081 * ap["mean"] * f
    raise ValueError(scenario)


# ============================================================================ Part A — baseline reproduction
def part_a():
    t0 = time.time()
    rows = mexp.read_data(MOHAMMED / "data" / "acn_hourly.csv")
    train, calibration, test = mexp.split_data(rows)
    detector = FrozenIsolationForest.fit(train, calibration)
    saved = json.loads((MOHAMMED / "results" / "summary.json").read_text())
    metrics, events = [], []
    for scenario in ["clean"] + ATTACKS:
        for seed in ((11, 29, 47) if scenario != "clean" else (11,)):
            for mode in ("rules_only", "rules_if"):
                r = mexp.replay_run(calibration[-24:], test, scenario, seed, mode, detector)
                metrics.append(r["metrics"])
                events.extend(r["events"])
    mexp.add_clean_counterfactual(metrics, events)
    seeds = mexp.seed_summary(metrics)
    clean = next(m for m in metrics if m["scenario"] == "clean" and m["mode"] == "rules_if")
    saved_clean = next(m for m in saved["security"] if m["scenario"] == "clean" and m["mode"] == "rules_if")
    comparison = []
    for r in seeds:
        s = next(x for x in saved["seed_summary"] if x["scenario"] == r["scenario"] and x["mode"] == r["mode"])
        comparison.append({"scenario": r["scenario"], "mode": r["mode"], "recall_mean_reproduced": r["recall_mean"],
                           "recall_mean_mohammed": s["recall_mean"], "new_alert_fraction_reproduced": r["new_alert_fraction_mean"],
                           "new_alert_fraction_mohammed": s["new_alert_fraction_mean"],
                           "identical": abs(r["recall_mean"] - s["recall_mean"]) < 1e-12 and abs(r["new_alert_fraction_mean"] - s["new_alert_fraction_mean"]) < 1e-12})
    gate = sum(1 for e in events if e["scenario"] == "clean" and e["mode"] == "rules_if" and e["gate"] == "ALLOW")
    out = {"part": "A", "environment": {"python": sys.version.split()[0], "numpy": np.__version__,
                                         "sklearn": __import__("sklearn").__version__},
           "threshold_reproduced": detector.threshold, "threshold_mohammed": saved["model"]["threshold"],
           "clean_fp_reproduced": clean["fp"], "clean_fp_mohammed": saved_clean["fp"], "clean_samples": clean["samples"],
           "clean_fpr_reproduced": clean["false_positive_rate"], "clean_fpr_mohammed": saved_clean["false_positive_rate"],
           "gate_allow_source_intervals": gate, "gate_allow_fraction_of_1206": gate / 1206,
           "seed_summary_comparison": comparison, "all_identical": all(c["identical"] for c in comparison)
           and clean["fp"] == saved_clean["fp"], "elapsed_s": round(time.time() - t0, 1),
           "note": "Run with Mohammed's unmodified experiments.replay_run / add_clean_counterfactual / seed_summary in EVision's Python environment. His saved results under contrib/ are not modified."}
    (OUT / "A_baseline_reproduction.json").write_text(json.dumps(out, indent=2))
    print("Part A:", "IDENTICAL" if out["all_identical"] else "DIFFERENT", f"FP {clean['fp']}/{clean['samples']}", f"{out['elapsed_s']} s")
    return out


# ============================================================================ Part B — detection study
def fit_detectors(ds):
    calib, train = ds["calib"], ds["train"]
    params = ctx.fit_all(train, calib)
    b0 = FrozenIsolationForest.fit(as_packets(train), as_packets(calib)) if ds["kind"] == "FRESH" else \
        FrozenIsolationForest.fit(ds["train_rows"], ds["calib_rows"])
    return params, b0


def run_stream(ds, params, b0, detector, scenario, seed, ap, b0_scores_clean=None):
    """Hour-level replay of the test period after a 168-hour clean warm-up (end of calibration).
    Enforce semantics: an alarm rejects the value (excluded from accepted history and forecasts)."""
    test = ds["test"]
    episodes = mexp.episodes_for(len(test), seed) if scenario != "clean" else []
    rng = np.random.default_rng(seed)
    sd = ctx.StreamDetector(params, detector) if detector.startswith("C") else None
    warm = ds["calib"][-168:]
    if sd is not None:
        for t, v in warm:
            sd.observe_accepted(t, v)
            if detector in ("C3", "C4"):
                sd.step(t, v)          # bring CUSUM to a steady state on clean warm-up (never scored)
    wire = []
    for j, (t, v) in enumerate(test):
        ep = mexp.episode_at(j, episodes)
        x = mutate(v, scenario, ep, j, rng, ap) if ep else v
        wire.append((t, x, ep))
    b0_scores = None
    if detector == "B0":
        b0_scores = b0.model.score_samples(mexp.features([{"measurement_timestamp_utc": t.isoformat(), "energy_kwh": max(0.0, x)} for t, x, _ in wire]))
    events = []
    for j, (t, x, ep) in enumerate(wire):
        rule = x < 0 or x > ap["limit"]
        alarm = False
        if not rule and detector != "rules_only":
            if detector == "B0":
                alarm = bool(b0_scores[j] < b0.threshold)
            else:
                alarm = sd.step(t, x)["is_anomaly"]
        rejected = rule or alarm
        if sd is not None and not rejected:
            sd.observe_accepted(t, x)
        events.append({"j": j, "t": t, "truth": test[j][1], "wire": x, "malicious": ep is not None,
                       "episode": ep["episode_id"] if ep else None, "rejected": rejected, "rule": rule})
    return events, episodes


def metrics_for(events, episodes, clean_events):
    mal = [e for e in events if e["malicious"]]
    ben = [e for e in events if not e["malicious"]]
    tp = sum(e["rejected"] for e in mal)
    fp = sum(e["rejected"] for e in ben)
    base = {e["j"]: e["rejected"] for e in clean_events}
    new = sum(1 for e in mal if e["rejected"] and not base[e["j"]])
    det, delays, det_new, delays_new = 0, [], 0, []
    for ep in episodes:
        hits = [e["j"] for e in events if e["episode"] == ep["episode_id"] and e["rejected"]]
        if hits:
            det += 1
            delays.append(min(hits) - ep["start_index"])
        # Supplementary (added after the first run, see RESULTS.md): only alarms that the SAME detector would NOT raise
        # on the clean counterfactual count — removes episodes "detected" by coincident clean false alarms.
        new_hits = [j for j in hits if not base[j]]
        if new_hits:
            det_new += 1
            delays_new.append(min(new_hits) - ep["start_index"])
    return {"tp": tp, "fn": len(mal) - tp, "fp": fp, "tn": len(ben) - fp,
            "recall": tp / len(mal) if mal else None, "fpr_benign_slots": fp / len(ben) if ben else None,
            "new_alert_fraction": new / len(mal) if mal else None,
            "episodes": len(episodes), "episodes_detected": det,
            "episode_detection_rate": det / len(episodes) if episodes else None,
            "median_delay_h": statistics.median(delays) if delays else None,
            "episodes_detected_new": det_new,
            "episode_detection_rate_new": det_new / len(episodes) if episodes else None,
            "median_delay_new_h": statistics.median(delays_new) if delays_new else None}


def part_b():
    t0 = time.time()
    datasets = [acn_series()] + norway_series()
    rows, fits = [], []
    for ds in datasets:
        params, b0 = fit_detectors(ds)
        ap = attack_params(ds)
        fits.append({"dataset": ds["name"], "kind": ds["kind"], "train": len(ds["train"]), "calib": len(ds["calib"]),
                     "test": len(ds["test"]), "c1_tau": params["c1_tau"], "c2_tau": params["c2_tau"], "c3_h": params["c3_h"],
                     "c3_h_half": params["c3_h_half"], "b0_threshold": b0.threshold, "attack_params": ap})
        seeds = (11, 29, 47) if ds["kind"] == "DEVELOPMENT" else tuple(PREREG["fresh_holdouts"]["seeds"])
        for det in DETECTORS:
            clean, _ = run_stream(ds, params, b0, det, "clean", 0, ap)
            clean_fpr = sum(e["rejected"] for e in clean) / len(clean)
            rows.append({"dataset": ds["name"], "kind": ds["kind"], "detector": det, "scenario": "clean", "seed": None,
                         "clean_fpr": clean_fpr, "clean_false_alarms": sum(e["rejected"] for e in clean), "test_hours": len(clean)})
            for sc in ATTACKS:
                for seed in seeds:
                    ev, eps = run_stream(ds, params, b0, det, sc, seed, ap)
                    m = metrics_for(ev, eps, clean)
                    rows.append({"dataset": ds["name"], "kind": ds["kind"], "detector": det, "scenario": sc, "seed": seed,
                                 "clean_fpr": clean_fpr, **m})
        print(f"  {ds['name']}: done ({time.time() - t0:.0f} s)", flush=True)
    # per site pass / fail against the pre-registered targets
    verdicts = []
    for ds in datasets:
        for det in DETECTORS:
            sel = [r for r in rows if r["dataset"] == ds["name"] and r["detector"] == det]
            fpr = next(r["clean_fpr"] for r in sel if r["scenario"] == "clean")
            rates = {sc: statistics.mean(r["episode_detection_rate"] for r in sel if r["scenario"] == sc) for sc in ATTACKS}
            recalls = {sc: statistics.mean(r["recall"] for r in sel if r["scenario"] == sc) for sc in ATTACKS}
            newf = {sc: statistics.mean(r["new_alert_fraction"] for r in sel if r["scenario"] == sc) for sc in ATTACKS}
            rates_new = {sc: statistics.mean(r["episode_detection_rate_new"] for r in sel if r["scenario"] == sc) for sc in ATTACKS}
            delay_new = {sc: [r["median_delay_new_h"] for r in sel if r["scenario"] == sc and r["median_delay_new_h"] is not None] for sc in ATTACKS}
            ok = fpr <= 0.02 and rates["signed_spike"] >= 0.9 and rates["signed_drift"] >= 0.5 and rates["signed_bias"] >= 0.5
            verdicts.append({"dataset": ds["name"], "kind": ds["kind"], "detector": det, "clean_fpr": fpr,
                             **{f"episode_rate_{k.split('_')[1]}": v for k, v in rates.items()},
                             **{f"recall_{k.split('_')[1]}": v for k, v in recalls.items()},
                             **{f"new_alert_{k.split('_')[1]}": v for k, v in newf.items()},
                             **{f"episode_rate_new_{k.split('_')[1]}": v for k, v in rates_new.items()},
                             **{f"median_delay_new_h_{k.split('_')[1]}": (statistics.median(v) if v else None) for k, v in delay_new.items()},
                             "passes_targets": ok,
                             "passes_targets_counterfactual": fpr <= 0.02 and rates_new["signed_spike"] >= 0.9 and rates_new["signed_drift"] >= 0.5 and rates_new["signed_bias"] >= 0.5})
    fresh = [v for v in verdicts if v["kind"] == "FRESH"]
    summary = {}
    for det in DETECTORS:
        sel = [v for v in fresh if v["detector"] == det]
        summary[det] = {"fresh_sites_passed": sum(v["passes_targets"] for v in sel), "fresh_sites": len(sel),
                        "median_clean_fpr": statistics.median(v["clean_fpr"] for v in sel),
                        "mean_episode_rate_spike": statistics.mean(v["episode_rate_spike"] for v in sel),
                        "mean_episode_rate_bias": statistics.mean(v["episode_rate_bias"] for v in sel),
                        "mean_episode_rate_drift": statistics.mean(v["episode_rate_drift"] for v in sel),
                        "mean_recall_spike": statistics.mean(v["recall_spike"] for v in sel),
                        "mean_recall_bias": statistics.mean(v["recall_bias"] for v in sel),
                        "mean_recall_drift": statistics.mean(v["recall_drift"] for v in sel),
                        "mean_episode_rate_new_spike": statistics.mean(v["episode_rate_new_spike"] for v in sel),
                        "mean_episode_rate_new_bias": statistics.mean(v["episode_rate_new_bias"] for v in sel),
                        "mean_episode_rate_new_drift": statistics.mean(v["episode_rate_new_drift"] for v in sel),
                        "fresh_sites_passed_counterfactual": sum(v["passes_targets_counterfactual"] for v in sel),
                        "promote_to_enforce": sum(v["passes_targets"] for v in sel) >= 6}
    cands = [d for d in ("C1", "C2", "C3", "C4")]
    best = max(cands, key=lambda d: (summary[d]["fresh_sites_passed"], -summary[d]["median_clean_fpr"]))
    runtime = best if summary[best]["fresh_sites_passed"] > 0 else "C1"
    out = {"part": "B", "preregistration_sha256": prereg_digest(), "fits": fits, "per_site_verdicts": verdicts,
           "fresh_summary": summary, "runtime_advisory_detector": runtime,
           "runtime_label": ("VALIDATED FOR ENFORCE" if summary[runtime]["promote_to_enforce"] else
                             "ADVISORY — " + ("partially validated" if summary[runtime]["fresh_sites_passed"] else "UNVALIDATED")),
           "elapsed_s": round(time.time() - t0, 1)}
    write_csv(OUT / "B_detection_metrics.csv", rows)
    write_csv(OUT / "B_site_verdicts.csv", verdicts)
    (OUT / "B_detection_study.json").write_text(json.dumps(out, indent=2, default=str))
    print("Part B summary:", json.dumps(summary, indent=1))
    print("Runtime advisory detector:", runtime, out["runtime_label"])
    return out


# ============================================================================ Part C — forecast / decision impact
def part_c(candidate: str):
    import pandas as pd
    from app import site_optimizer as so
    from app import team1_simulator_forecast as tf
    t0 = time.time()
    norway = {d["name"]: d for d in norway_series()}
    datasets = [acn_series(), norway["NORWAY_OSL_S"], norway["NORWAY_TRO_R"]]
    rows, decisions, supplementary = [], [], []
    for ds in datasets:
        params, b0 = fit_detectors(ds)
        ap = attack_params(ds)
        pre = ds["train"] + ds["calib"]
        rec = [{"timestamp_hour": t.isoformat(), "energy_kwh": v} for t, v in pre]
        model = tf.Team1QuantileForecaster().fit(rec, issued_at=datetime(2026, 10, 27, tzinfo=UTC))
        p90 = float(np.percentile([v for _, v in ds["train"]], 90))
        cfg = so.validate_config({"chargers": max(1, round(p90 / (0.85 * 7.4))), "charger_kw": 7.4, "port_kw": 7.4, "availability": 0.85})
        seeds = (11, 29, 47) if ds["kind"] == "DEVELOPMENT" else tuple(PREREG["fresh_holdouts"]["seeds"])
        test = ds["test"]
        n = len(test)
        warm = ds["calib"][-200:]
        times = [t for t, _ in warm] + [t for t, _ in test]

        def predict_all(values: list):
            raw = pd.Series(values, index=pd.DatetimeIndex(times).tz_convert(tf.PROFILE_TIMEZONE), dtype=float)
            filled = raw.ffill(limit=3)
            origins, hist = tf._history_windows(raw, filled)
            res = {}
            for h in tf.HORIZONS:
                q = tf._quantiles(model.models[h], tf.feature_frame(hist, origins, h))
                for o, row in zip(origins, q):
                    res.setdefault(o, {})[h] = {"horizon_hours": h, "p10_kwh": float(row[0]), "p50_kwh": float(row[1]),
                                                "p90_kwh": float(row[2]),
                                                "interval80_lower_kwh": max(0.0, float(row[0]) - model.radii_kwh[h]),
                                                "interval80_upper_kwh": float(row[2]) + model.radii_kwh[h]}
            return res

        # equivalence check of the batch path with the forecaster's own predict() at three origins
        if True:
            vals = [v for _, v in warm] + [v for _, v in test]
            batch = predict_all(vals)
            for k in (len(warm) + 10, len(warm) + 400, len(warm) + 900):
                recs = [{"timestamp_hour": times[i].isoformat(), "energy_kwh": vals[i]} for i in range(k + 1)]
                single = model.predict(recs)
                o = pd.Timestamp(times[k]).tz_convert(tf.PROFILE_TIMEZONE)
                for f in single["forecasts"]:
                    assert abs(f["p50_kwh"] - batch[o][f["horizon_hours"]]["p50_kwh"]) < 1e-9, "batch path differs from predict()"
        for sc in ["clean"] + ATTACKS:
            for seed in (seeds if sc != "clean" else (0,)):
                episodes = mexp.episodes_for(n, seed) if sc != "clean" else []
                rng = np.random.default_rng(seed)
                wire = []
                for j, (t, v) in enumerate(test):
                    ep = mexp.episode_at(j, episodes)
                    wire.append(mutate(v, sc, ep, j, rng, ap) if ep else v)
                truth = [v for _, v in test]
                policies = {"clean_reference": truth, "no_defense": wire}
                for det, name in (("rules_only", "rules_only"), ("B0", "rules_if"), (candidate, f"rules_{candidate}")):
                    ev, _ = run_stream(ds, params, b0, det, sc, seed, ap)
                    policies[name] = [None if e["rejected"] else e["wire"] for e in ev]
                gate_ok = []
                acc = policies["rules_if"]
                for j in range(n):
                    window = acc[max(0, j - 23): j + 1]
                    gate_ok.append(j >= 23 and all(x is not None for x in window))
                preds = {}
                for name, series in policies.items():
                    vals = [v for _, v in warm] + [np.nan if x is None else max(0.0, float(x)) for x in series]
                    preds[name] = predict_all(vals)
                preds["rules_if_gate24"] = {o: p for o, p in preds["rules_if"].items()}
                origin_ts = [pd.Timestamp(t).tz_convert(tf.PROFILE_TIMEZONE) for t, _ in test]
                candidates = [j for j in range(n - 24)]
                avail = {name: {j for j in candidates if origin_ts[j] in preds[name]} for name in preds}
                avail["rules_if_gate24"] = {j for j in avail["rules_if"] if gate_ok[j]}
                common = set.intersection(*avail.values())
                for name in preds:
                    for h in (1, 6, 24):
                        errs, inside = [], []
                        for j in sorted(common):
                            f = preds[name][origin_ts[j]][h]
                            y = truth[j + h]
                            errs.append(abs(f["p50_kwh"] - y))
                            inside.append(f["interval80_lower_kwh"] <= y <= f["interval80_upper_kwh"])
                        rows.append({"dataset": ds["name"], "kind": ds["kind"], "scenario": sc, "seed": seed or None, "policy": name,
                                     "horizon_h": h, "candidates": len(candidates), "forecasts": len(avail[name]),
                                     "coverage": len(avail[name]) / len(candidates), "common_targets": len(common),
                                     "common_mae_kwh": float(np.mean(errs)) if errs else None,
                                     "common_interval80_coverage": float(np.mean(inside)) if inside else None})
                    changes_flag = changes_cvar = 0
                    for j in sorted(common):
                        batch = [{**preds[name][origin_ts[j]][h], "target_hour_end": str(j + h)} for h in (1, 6, 24)]
                        ref = [{**preds["clean_reference"][origin_ts[j]][h], "target_hour_end": str(j + h)} for h in (1, 6, 24)]
                        aw = so.target_hour_awareness(cfg, batch, trust_action="LOCAL", trust_reason="study")
                        aw0 = so.target_hour_awareness(cfg, ref, trust_action="LOCAL", trust_reason="study")
                        r1 = [x["risk"] for x in aw["target_hours"]]
                        r0 = [x["risk"] for x in aw0["target_hours"]]
                        changes_flag += r1 != r0
                        b1 = so._best(so.evaluate_hour(cfg, batch[2]), "objective_cvar")
                        b2 = so._best(so.evaluate_hour(cfg, ref[2]), "objective_cvar")
                        changes_cvar += (b1 or {}).get("added_chargers") != (b2 or {}).get("added_chargers")
                    # SUPPLEMENTARY (post-hoc, added after the first Part C run): the pre-registered common-target view
                    # drops almost every origin whose input window holds a manipulated value (the strictest policy has
                    # no forecast there), so it cannot show contamination. Here each policy is scored on its OWN issued
                    # forecasts, and we count forecasts whose 168-h input window still contains a manipulated value.
                    own = sorted(avail[name])
                    series = policies[name] if name in policies else policies["rules_if"]
                    contaminated = [j for j in own if any(series[k] is not None and abs(float(series[k]) - truth[k]) > 1e-9
                                                          for k in range(max(0, j - 167), j + 1))]
                    cset = set(contaminated)
                    e_own = [abs(preds[name][origin_ts[j]][h]["p50_kwh"] - truth[j + h]) for j in own for h in (1, 6, 24)]
                    e_c = [abs(preds[name][origin_ts[j]][h]["p50_kwh"] - truth[j + h]) for j in contaminated for h in (1, 6, 24)]
                    e_c0 = [abs(preds["clean_reference"][origin_ts[j]][h]["p50_kwh"] - truth[j + h]) for j in contaminated for h in (1, 6, 24)]
                    dchg = 0
                    for j in own:
                        b = [{**preds[name][origin_ts[j]][h], "target_hour_end": str(j + h)} for h in (1, 6, 24)]
                        r = [{**preds["clean_reference"][origin_ts[j]][h], "target_hour_end": str(j + h)} for h in (1, 6, 24)]
                        x1 = [x["risk"] for x in so.target_hour_awareness(cfg, b, trust_action="LOCAL", trust_reason="study")["target_hours"]]
                        x0 = [x["risk"] for x in so.target_hour_awareness(cfg, r, trust_action="LOCAL", trust_reason="study")["target_hours"]]
                        dchg += x1 != x0
                    supplementary.append({"dataset": ds["name"], "kind": ds["kind"], "scenario": sc, "seed": seed or None, "policy": name,
                                          "forecasts_issued": len(own), "coverage": len(own) / len(candidates),
                                          "contaminated_forecasts": len(contaminated),
                                          "contaminated_share": len(contaminated) / len(own) if own else None,
                                          "mae_own_kwh": float(np.mean(e_own)) if e_own else None,
                                          "mae_contaminated_kwh": float(np.mean(e_c)) if e_c else None,
                                          "mae_same_origins_clean_kwh": float(np.mean(e_c0)) if e_c0 else None,
                                          "awareness_changed_vs_clean_own": dchg,
                                          "awareness_change_rate_own": dchg / len(own) if own else None})
                    decisions.append({"dataset": ds["name"], "kind": ds["kind"], "scenario": sc, "seed": seed or None, "policy": name,
                                      "common_origins": len(common), "awareness_flags_changed_vs_clean": changes_flag,
                                      "cvar_added_chargers_changed_vs_clean": changes_cvar,
                                      "awareness_change_rate": changes_flag / len(common) if common else None,
                                      "cvar_change_rate": changes_cvar / len(common) if common else None,
                                      "capacity_kwh": so.hourly_capacity_kwh(cfg, cfg["chargers"]), "chargers": cfg["chargers"]})
        print(f"  {ds['name']}: impact done ({time.time() - t0:.0f} s)", flush=True)
    write_csv(OUT / "C_forecast_impact.csv", rows)
    write_csv(OUT / "C_decision_impact.csv", decisions)
    write_csv(OUT / "C_supplementary_own_forecasts.csv", supplementary)
    out = {"part": "C", "candidate": candidate, "preregistration_sha256": prereg_digest(), "elapsed_s": round(time.time() - t0, 1),
           "forecaster": "app.team1_simulator_forecast.Team1QuantileForecaster (fitted once on clean pre-test history)",
           "decision": "app.site_optimizer.target_hour_awareness + evaluate_hour (one-hour CVaR demonstration)"}
    (OUT / "C_forecast_impact.json").write_text(json.dumps(out, indent=2))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default="all", choices=["A", "B", "C", "all"])
    ap.add_argument("--candidate", default=None)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    print("Pre-registration sha256:", prereg_digest())
    if a.part in ("A", "all"):
        part_a()
    if a.part in ("B", "all"):
        part_b()
    if a.part in ("C", "all"):
        cand = a.candidate or json.loads((OUT / "B_detection_study.json").read_text())["runtime_advisory_detector"]
        part_c(cand)


if __name__ == "__main__":
    main()
