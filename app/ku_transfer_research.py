"""Read-only API over the KU data-scarcity transfer study (E1–E4).

Mounted at /api/v1/ku/transfer-research/* — KU tenant only, GET only.

Every number served here is read from the generated experiment artifacts in
research/ku_transfer/ (config.json, derived/data_manifest.json, results/*.json).
Nothing is computed from or written to evision_ku; no forecast is changed.
Integrity is verified on every load:
  * e4_rule.json SHA-256 == e4_rule.lock (rule unchanged since it was frozen)
  * the E1/E2 evidence files hashed inside the rule == the files on disk
  * config SHA-256 inside the rule == config.json
  * E3 was run against this exact rule
  * derived datasets == data_manifest.json, and the KU Facilities input is unchanged
Experiment IDs are deterministic functions of those hashes.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "research" / "ku_transfer"

METHOD_LABELS = {
    "naive": "Naive (last month)",
    "mean": "Local mean",
    "ses": "Simple exponential smoothing",
    "snaive": "Seasonal naive",
    "transfer_profile": "Source seasonal profile × local level",
    "shrinkage_transfer": "Shrinkage (transfer ↔ local mean)",
    "pooled_ridge": "Pooled ridge across sites",
    "level_shrink_per_kw": "Per-kW level shrinkage (exploratory)",
}
SERIES_LABELS = {}
SAN_SCOPE = "EV-labelled feeder energy — measurement scope UNVERIFIED (Facilities has not confirmed these feeders carry only EV chargers)"
EXCLUDED_NOTE = 'Campus-specific observations are omitted from the public distribution. Their cause is NOT verified.'
PRODUCTION_NOTE = ("SAN's production forecast is unchanged. It still uses the existing short-history selector "
                   "(app.ku_evidence.short_history_forecast: local methods + Main-seasonal transfer, LOCAL / TRANSFER / ABSTAIN by validation). "
                   "The experimental methods below are research evidence only and are never used to produce a KU forecast.")
RETRO_VS_PROSPECTIVE = (
    "Best retrospective error = the method that happened to have the lowest error on SAN once the outcomes were known. "
    "Choosing it would be selection on the test data and overstates future accuracy. "
    "The frozen acceptance decision was fixed from E1 (Main) and E2 (Norway) BEFORE any SAN result existed "
    "(rule hash locked), so it is the only prospective, fair choice. When the two differ, the difference is not evidence for transfer.")


class ResearchUnavailable(Exception):
    pass


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _mtime(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).replace(microsecond=0).isoformat()


def _id(code: str, *parts: str) -> str:
    return f"KUTR-{code}-" + hashlib.sha256("|".join(parts).encode()).hexdigest()[:12]


def _verdict(lo: float, hi: float) -> str:
    if hi < 0:
        return "TRANSFER_BETTER"
    if lo > 0:
        return "TRANSFER_WORSE"
    return "INCONCLUSIVE"


class Bundle:
    """Loaded, integrity-checked artifacts. Rebuilt when any file changes (mtime key)."""

    FILES = ["config.json", "derived/data_manifest.json", "results/e1_summary.json", "results/e2_summary.json",
             "results/e4_rule.json", "results/e4_rule.lock", "results/e3_summary.json",
             "results/e3_san_all_methods.csv", "results/e3_san_rule_selected.csv", "results/e3_san_production.csv",
             "results/sensitivity_pairwise_available.txt", "derived/san_feeders_monthly.csv"]

    def __init__(self, base: Path):
        self.base = base
        missing = [f for f in self.FILES if not (base / f).exists()]
        if missing:
            raise ResearchUnavailable("Research artifacts missing: " + ", ".join(missing) +
                                      ". Run research/ku_transfer/run.py all (see research/ku_transfer/REPORT.md).")
        rd = lambda f: json.loads((base / f).read_text())  # noqa: E731
        self.config, self.manifest = rd("config.json"), rd("derived/data_manifest.json")
        self.e1, self.e2, self.e3 = rd("results/e1_summary.json"), rd("results/e2_summary.json"), rd("results/e3_summary.json")
        self.rule, self.lock = rd("results/e4_rule.json"), rd("results/e4_rule.lock")
        self.sha = {f: _sha(base / f) for f in self.FILES}
        self.mtime = {f: _mtime(base / f) for f in self.FILES}
        self.integrity = self._verify()
        cfg = self.sha["config.json"]
        self.ids = {
            "E1": _id("E1", cfg, self.sha["results/e1_summary.json"]),
            "E2": _id("E2", cfg, self.sha["results/e2_summary.json"]),
            "E4": _id("E4", self.lock["rule_sha256"]),
            "E3": _id("E3", self.lock["rule_sha256"], self.sha["results/e3_summary.json"]),
        }

    # ------------------------------------------------------------------ integrity
    def _verify(self) -> dict[str, Any]:
        b, checks = self.base, []

        def add(name, ok, detail):
            checks.append({"name": name, "ok": bool(ok), "detail": detail})

        add("Rule unchanged since freeze", self.sha["results/e4_rule.json"] == self.lock["rule_sha256"],
            f"e4_rule.json sha256 {self.sha['results/e4_rule.json'][:16]}… vs lock {self.lock['rule_sha256'][:16]}…")
        add("No SAN result existed when the rule was frozen", not self.lock.get("san_results_present_at_freeze", True),
            f"frozen at {self.lock.get('frozen_at')}")
        for f, h in self.rule.get("evidence_files", {}).items():
            add(f"Rule evidence file {f} unchanged", (b / "results" / f).exists() and _sha(b / "results" / f) == h, h[:16] + "…")
        add("Configuration unchanged since freeze", self.rule.get("config_sha256") == self.sha["config.json"], self.sha["config.json"][:16] + "…")
        add("E3 (SAN) ran against this frozen rule", self.e3.get("rule_sha256") == self.lock["rule_sha256"], str(self.e3.get("rule_sha256"))[:16] + "…")
        for name, h in self.manifest.get("outputs", {}).items():
            p = b / "derived" / name
            add(f"Derived dataset {name} matches manifest", p.exists() and _sha(p) == h, h[:16] + "…")
        for rel, h in self.manifest.get("inputs", {}).items():
            p = ROOT / rel
            if not p.exists() and rel.startswith("research/"):
                p = b.parents[1] / rel
            add(f"Input {Path(rel).name} unchanged", p.exists() and _sha(p) == h, h[:16] + "…")
        ok = all(c["ok"] for c in checks)
        return {"status": "VERIFIED" if ok else "MISMATCH", "checks": checks,
                "summary": ("All artifact hashes match the frozen rule, its lock and the data manifest." if ok else
                            "One or more research artifacts changed after freezing — treat these results as unverified.")}

    # ------------------------------------------------------------------ payloads
    def experiment_list(self) -> list[dict[str, Any]]:
        def pairs(s):
            return sum(t["n_pairs"] for b in s["budgets"].values() for m, t in b["methods"].items() if m == "naive")
        return [
            {"id": self.ids["E1"], "code": "E1", "title": "Main pseudo-new sites", "dataset": "KU Main · 6 dedicated charger meters (KU Facilities)",
             "n_sites": len(self.e1["sites"]), "n_pairs": pairs(self.e1), "generated_at": self.mtime["results/e1_summary.json"],
             "sha256": self.sha["results/e1_summary.json"], "role": "Source of evidence for the frozen rule"},
            {"id": self.ids["E2"], "code": "E2", "title": "Norway replication", "dataset": "Norway residential garages (dataset authors' hourly charged energy → complete months)",
             "n_sites": len(self.e2["sites"]), "n_pairs": pairs(self.e2), "generated_at": self.mtime["results/e2_summary.json"],
             "sha256": self.sha["results/e2_summary.json"], "role": "Independent external replication"},
            {"id": self.ids["E4"], "code": "E4", "title": "Frozen transfer acceptance rule", "dataset": "Derived from E1 + E2 only",
             "n_sites": None, "n_pairs": None, "generated_at": self.rule["frozen_at"], "sha256": self.lock["rule_sha256"],
             "role": "Locked before any SAN evaluation"},
            {"id": self.ids["E3"], "code": "E3", "title": "SAN comparison", "dataset": "KU SAN · 5 EV-labelled feeders (scope unverified)",
             "n_sites": len(self.e3["series"]), "n_pairs": sum(next(iter(s["methods"].values()))["n_pairs"] for s in self.e3["series"].values()),
             "generated_at": self.mtime["results/e3_summary.json"], "sha256": self.sha["results/e3_summary.json"],
             "role": "Prospective test of the frozen rule"},
        ]

    def rule_rows(self) -> list[dict[str, Any]]:
        d = self.config["acceptance_rule_E4"]
        out = []
        for k, r in sorted(self.rule["decisions_by_budget"].items(), key=lambda x: int(x[0])):
            ev = []
            for name in ("E1", "E2"):
                e = r["evidence"][name]
                p = e["transfer_vs_best_local"]
                ev.append({"dataset": name, "best_local": e["best_local"], "best_local_label": METHOD_LABELS[e["best_local"]],
                           "transfer_method": p["method"], "relative_change": p["relative_change"], "ci_lo": p["ci95"][0], "ci_hi": p["ci95"][1],
                           "case_worse_share": p["case_worse_share"], "site_worse_share": p["site_worse_share"],
                           "transfer_accepted": e["transfer_accepted_here"], "every_transfer_ci_worse": e["every_transfer_ci_worse"]})
            out.append({"budget_months": int(k), "decision": r["decision"], "method": r["method"],
                        "method_label": METHOD_LABELS.get(r["method"]) if r["method"] else None,
                        "transfer_candidate": r["transfer_candidate"], "transfer_candidate_label": METHOD_LABELS[r["transfer_candidate"]],
                        "local_candidate": r["local_candidate"], "intervals_reliable": r["intervals_reliable"],
                        "coverage_e1": r["coverage80_of_chosen"].get("E1"), "coverage_e2": r["coverage80_of_chosen"].get("E2"),
                        "explanation": self._explain(int(k), r, ev, d), "evidence": ev})
        return out

    @staticmethod
    def _explain(k: int, r: dict, ev: list[dict], d: dict) -> str:
        m = d["margin_relative"]
        parts = [f"{e['dataset']}: {METHOD_LABELS[e['transfer_method']]} {e['relative_change']:+.1%} vs {e['best_local']} "
                 f"(95 % CI {e['ci_lo']:+.3f} to {e['ci_hi']:+.3f})" for e in ev]
        txt = "; ".join(parts) + ". "
        if r["decision"] == "TRANSFER":
            return txt + f"Transfer was ≥ {m:.0%} better with a CI entirely below zero in both E1 and E2 → TRANSFER."
        acc = "Transfer was not accepted: it needed to be ≥ {:.0%} better with a CI entirely below zero in BOTH E1 and E2. ".format(m)
        if r["decision"] == "LOCAL":
            where = " and ".join(e["dataset"] for e in ev if e["every_transfer_ci_worse"])
            return txt + acc + (f"In {where} every transfer method was significantly worse (CI entirely above zero) → LOCAL, "
                                f"using {METHOD_LABELS[r['method']]} (lowest pooled E1 + E2 error among local methods).")
        return txt + acc + ("LOCAL was not triggered either: no dataset showed every transfer method significantly worse. "
                            "Mixed / inconclusive evidence → ABSTAIN (no source is declared for this budget).")

    def experiment(self, code: str) -> dict[str, Any]:
        s = {"E1": self.e1, "E2": self.e2}[code]
        budgets = []
        for k, b in sorted(s["budgets"].items(), key=lambda x: int(x[0])):
            methods = [{"key": m, "label": METHOD_LABELS[m], "family": t["family"], "n_pairs": t["n_pairs"], "n_sites": t["n_sites"],
                        "n_origins": t["n_origins"], "mae_kwh": t["mae_kwh"], "smape": t["smape"], "mean_rae": t["mean_rae"],
                        "coverage80": t["coverage80"], "n_with_interval": t["n_with_interval"], "mean_rel_width": t["mean_rel_width"],
                        "is_best_local": m == b["best_local"],
                        "bands": [{"band": bd, **v} for bd, v in sorted(t["by_band"].items(), key=lambda x: int(x[0].split("-")[0]))]}
                       for m, t in b["methods"].items()]
            paired = [{"method": p["method"], "method_label": METHOD_LABELS[p["method"]], "reference": p["reference"],
                       "mean_rae_diff": p["mean_rae_diff"], "relative_change": p["relative_change"], "ci_lo": p["ci95"][0], "ci_hi": p["ci95"][1],
                       "case_worse_share": p["case_worse_share"], "site_worse_share": p["site_worse_share"],
                       "wilcoxon_p": p["wilcoxon_site_p"], "n_pairs": p["n_pairs"], "n_sites": p["n_sites"], "verdict": _verdict(*p["ci95"])}
                      for p in b["paired"].values()
                      if p["reference"] == b["best_local"] and not p["method"] in ("naive", "mean", "ses", "snaive")]
            budgets.append({"budget_months": int(k), "best_local": b["best_local"], "best_local_label": METHOD_LABELS[b["best_local"]],
                            "methods": methods, "transfer_vs_best_local": paired})
        out = {"id": self.ids[code], "code": code,
               "title": "Main pseudo-new sites" if code == "E1" else "Norway replication",
               "dataset": self.experiment_list()[0 if code == "E1" else 1]["dataset"],
               "sites": [{"site": k, **v} for k, v in s["sites"].items()], "budgets": budgets,
               "metric_note": "RAE = |actual − forecast| ÷ mean of the revealed months (scale-free, used to pool sites). "
                              "CI = 95 % cluster bootstrap over sites (2,000 reps, seed 20261016).",
               "protocol": (f"Each site in turn is a pseudo-new site: only its last k months up to the origin are revealed "
                            f"(k = {', '.join(map(str, self.config['budgets_k']))}); sources are the other sites, months ≤ origin; "
                            f"horizons 1–{self.config['max_horizon']} months; origins every month. Intervals: online relative split-conformal "
                            "at 80 % from matured errors of other sites."),
               "period_split": []}
        if code == "E1":
            for k, per in sorted(s.get("period_split", {}).items(), key=lambda x: int(x[0])):
                for p, vals in sorted(per.items(), reverse=True):
                    out["period_split"].append({"budget_months": int(k), "period": p, "n": next(iter(vals.values()))["n"],
                                                "values": [{"method": m, "mean_rae": v["mean_rae"]} for m, v in vals.items()]})
        return out

    def san(self) -> dict[str, Any]:
        sel = pd.read_csv(self.base / "results/e3_san_rule_selected.csv")
        allm = pd.read_csv(self.base / "results/e3_san_all_methods.csv")
        feeders = pd.read_csv(self.base / "derived/san_feeders_monthly.csv", dtype={"month": str})
        flags = (feeders[feeders.research_flag.fillna("").str.len() > 0][["site", "month", "research_flag", "record_type"]]
                 .query("record_type == 'ORIGINAL_FEEDER_RECORD'"))
        series = []
        order = list(SERIES_LABELS)
        for site in sorted(self.e3["series"], key=lambda x: order.index(x) if x in order else 99):
            d = self.e3["series"][site]
            methods = [{"key": m, "label": METHOD_LABELS[m], "family": t["family"], "n_pairs": t["n_pairs"], "mae_kwh": t["mae_kwh"],
                        "smape": t["smape"], "mean_rae": t["mean_rae"], "coverage80": t["coverage80_frozen"]}
                       for m, t in sorted(d["methods"].items(), key=lambda x: list(METHOD_LABELS).index(x[0]))]
            best_retro = min(methods, key=lambda m: m["mean_rae"])
            rs = d["rule_selected"]
            frozen_methods = sorted({str(x) for x in sel[sel.site == site].rule_method.dropna()})
            track = []
            g = allm[(allm.site == site) & (allm.h == 1) & (allm.status == "OK")]
            for tm, gg in g.groupby("target_month"):
                track.append({"target_month": tm, "origin": gg.origin.iloc[0], "actual_kwh": round(float(gg.actual_kwh.iloc[0]), 3),
                              "forecasts": [{"method": m, "kwh": round(float(v), 3)} for m, v in zip(gg.method, gg.forecast_kwh)]})
            sflags = flags[flags.site == site] if site.startswith("SAN-FDR") else flags.iloc[:0]
            series.append({
                "site": site, "label": SERIES_LABELS.get(site, site),
                "group": "AGGREGATE" if site.startswith("SAN_") else "FEEDER",
                "includes_ruwais": site in ("SAN_TOTAL_5_FEEDERS", "SAN-FDR-EXCLUDED"),
                "scope": SAN_SCOPE, "methods": methods,
                "best_retrospective": {"method": best_retro["key"], "label": best_retro["label"], "mean_rae": best_retro["mean_rae"]},
                "best_local_in_hindsight": d["best_local_in_hindsight"],
                "frozen_rule": {"decisions": [{"decision": k2, "n": v} for k2, v in rs["decisions"].items()],
                                "methods": frozen_methods, "n_pairs": rs["n_forecast_pairs"], "mae_kwh": rs["mae_kwh"],
                                "mean_rae": rs["mean_rae"], "coverage80": rs["coverage80_frozen"]},
                "production": {"n_pairs": d["production"]["n_pairs"],
                               "statuses": [{"status": k2, "n": v} for k2, v in d["production"]["statuses"].items()],
                               "sources": [{"source": k2, "n": v} for k2, v in d["production"]["sources"].items()],
                               "mae_kwh": d["production"]["mae_kwh"]},
                "production_vs_rule": d.get("production_vs_rule_same_pairs"),
                "transfer_vs_best_local": [{"method": m, "method_label": METHOD_LABELS[m], **v} for m, v in d["transfer_vs_best_local"].items()],
                "flags": [{"flag": f, "months": sorted(gf.month.tolist())} for f, gf in sflags.groupby("research_flag")],
                "h1_track": track,
            })
        return {"id": self.ids["E3"], "rule_id": self.ids["E4"], "rule_sha256": self.lock["rule_sha256"],
                "scope": SAN_SCOPE, "ruwais_note": EXCLUDED_NOTE, "production_note": PRODUCTION_NOTE,
                "retrospective_vs_prospective": RETRO_VS_PROSPECTIVE,
                "design": (f"Origins with {self.config['e3_san']['min_revealed_months']}–10 revealed months (Apr 2025 onward), "
                           f"horizons 1–{self.config['e3_san']['max_horizon']}; sources = all six Main meters, months ≤ origin. "
                           "Intervals use the quantiles frozen in the rule. The production method needs ≥ 9 months, so it can be "
                           "compared on at most 3 pairs per series."),
                "original_records_note": "The five original SAN feeder records are preserved verbatim; research flags are kept in a separate column.",
                "series": series}

    def rule_payload(self) -> dict[str, Any]:
        d = self.config["acceptance_rule_E4"]
        return {"id": self.ids["E4"], "rule_version": self.rule["rule_version"], "frozen_at": self.rule["frozen_at"],
                "rule_sha256": self.lock["rule_sha256"], "config_sha256": self.rule["config_sha256"],
                "definition": [{"name": "TRANSFER", "text": d["TRANSFER"]}, {"name": "LOCAL", "text": d["LOCAL"]},
                               {"name": "ABSTAIN", "text": d["ABSTAIN"]}, {"name": "Reference", "text": d["reference"]},
                               {"name": "Local method used for LOCAL", "text": d["local_method_for_LOCAL"]},
                               {"name": "Budget mapping for SAN", "text": d["budget_mapping_for_SAN"]},
                               {"name": "Interval reliability", "text": d["interval_reliability"]}],
                "margin_relative": d["margin_relative"], "ci_level": d["ci_level"],
                "candidate_methods": [{"key": m, "label": METHOD_LABELS[m]} for m in d["applies_to_methods"]],
                "budgets": self.rule_rows(), "retrospective_vs_prospective": RETRO_VS_PROSPECTIVE,
                "separation_note": "Team 2 research rule on monthly KU data. It is separate from Team 1's UrbanEV TRANSFER / LOCAL / ABSTAIN gate and makes no probability-of-correctness claim."}

    def overview(self, campus: str) -> dict[str, Any]:
        rows = self.rule_rows()
        transfer_any = any(r["decision"] == "TRANSFER" for r in rows)
        san = self.e3["series"]
        rule_picks = {r["budget_months"]: r["decision"] for r in rows}
        headline = ("Transfer is NOT justified on current evidence: the frozen rule accepted TRANSFER for no data budget "
                    f"({', '.join(f'{k} mo → {v}' for k, v in sorted(rule_picks.items()))}), and the frozen rule chose LOCAL for every SAN case."
                    if not transfer_any else "The frozen rule accepted TRANSFER for at least one data budget — see the rule section.")
        san_rows = [{"site": s, "label": SERIES_LABELS.get(s, s), "frozen_rae": v["rule_selected"]["mean_rae"],
                     "best_local": v["best_local_in_hindsight"],
                     "best_local_rae": v["methods"][v["best_local_in_hindsight"]]["mean_rae"],
                     "best_retrospective": min(v["methods"], key=lambda m: v["methods"][m]["mean_rae"]),
                     "best_retrospective_rae": min(t["mean_rae"] for t in v["methods"].values())}
                    for s, v in san.items() if s.startswith("SAN_")]
        return {"study": self.config["study"], "version": self.config["version"], "campus": campus,
                "label": "RESEARCH EVIDENCE · READ-ONLY · does not change any KU forecast",
                "headline": headline, "transfer_justified": transfer_any,
                "integrity": self.integrity, "experiments": self.experiment_list(),
                "rule_by_budget": [{"budget_months": r["budget_months"], "decision": r["decision"], "method": r["method"]} for r in rows],
                "san_aggregates": sorted(san_rows, key=lambda r: r["site"], reverse=True),
                "production_note": PRODUCTION_NOTE, "scope_note": SAN_SCOPE, "ruwais_note": EXCLUDED_NOTE,
                "retrospective_vs_prospective": RETRO_VS_PROSPECTIVE,
                "campus_note": ("Main's six dedicated charger meters are the E1 evidence: each meter was treated in turn as a pseudo-new site."
                                if campus == "MAIN" else
                                "SAN is the target campus (E3). Its production forecast is unchanged; SAN figures are feeder energy with unverified scope."),
                "limitations": [
                    "E1 is within one campus (shared car park and calendar), an optimistic setting for transfer — and transfer still did not help.",
                    "Cases overlap; site-level bootstrap confidence intervals are approximate.",
                    "Norway is residential with strong winter seasonality — a replication of the method, not evidence about KU.",
                    "Campus evaluation results are omitted from the public distribution.",
                    "Metered history may cover only a subset of site demand.",
                    "The common-case-set definition was an implementation choice; a sensitivity re-run on all available pairs leaves every decision unchanged.",
                ]}

    def provenance(self) -> dict[str, Any]:
        files = []
        for f in self.FILES:
            p = self.base / f
            rows = None
            if f.endswith(".csv"):
                with p.open() as fh:
                    rows = sum(1 for _ in fh) - 1
            files.append({"path": f"research/ku_transfer/{f}", "sha256": self.sha[f], "modified_at": self.mtime[f], "rows": rows})
        return {"experiment_ids": [{"code": k, "id": v} for k, v in self.ids.items()],
                "config_version": self.config["version"], "config_declared_on": self.config["declared_on"],
                "config_sha256": self.sha["config.json"], "rule_sha256": self.lock["rule_sha256"], "frozen_at": self.lock["frozen_at"],
                "inputs": [{"path": k, "sha256": v} for k, v in self.manifest["inputs"].items()],
                "derived": [{"path": f"research/ku_transfer/derived/{k}", "sha256": v} for k, v in self.manifest["outputs"].items()],
                "n_exclusions": len(self.manifest["exclusions"]),
                "exclusions_sample": self.manifest["exclusions"][:12],
                "files": files, "integrity": self.integrity,
                "methods": [{"key": k, "label": v} for k, v in METHOD_LABELS.items()],
                "settings": [{"name": "Data budgets (months revealed)", "value": ", ".join(map(str, self.config["budgets_k"]))},
                             {"name": "Max horizon (months)", "value": str(self.config["max_horizon"])},
                             {"name": "Shrinkage prior n0", "value": str(self.config["methods"]["shrinkage_n0"])},
                             {"name": "Ridge λ", "value": str(self.config["methods"]["ridge_lambda"])},
                             {"name": "Interval level / min errors", "value": f"{self.config['intervals']['level']} / {self.config['intervals']['min_errors']}"},
                             {"name": "Bootstrap", "value": f"{self.config['bootstrap']['reps']} reps, seed {self.config['bootstrap']['seed']}"},
                             {"name": "Acceptance margin / CI", "value": f"{self.config['acceptance_rule_E4']['margin_relative']:.0%} / {self.config['acceptance_rule_E4']['ci_level']:.0%}"}],
                "reproduce": ["python research/ku_transfer/prepare_data.py", "python research/ku_transfer/run.py all",
                              "python research/ku_transfer/make_tables.py", "python -m unittest tests.test_ku_transfer_research"],
                "database_note": "No database is read or written by the study or by this API; evision_ku is untouched."}


_cache: dict[str, Any] = {"key": None, "bundle": None}
_lock = Lock()


def load(base: Path = DEFAULT_DIR) -> Bundle:
    key = (str(base), tuple((f, (base / f).stat().st_mtime_ns if (base / f).exists() else None) for f in Bundle.FILES))
    with _lock:
        if _cache["key"] != key:
            _cache["bundle"] = Bundle(base)
            _cache["key"] = key
        return _cache["bundle"]


def build_transfer_research_router(get_db: Callable[..., Any], base: Optional[Path] = None) -> APIRouter:
    r = APIRouter(prefix="/api/v1/ku/transfer-research", tags=["ku-transfer-research"])
    base = base or DEFAULT_DIR

    def ku_only(db=Depends(get_db)):
        if db.info.get("organization") != "KU":
            raise HTTPException(403, "Transfer research is part of the KU workspace (Khalifa University tenant only).")
        return db

    def bundle() -> Bundle:
        try:
            return load(base)
        except ResearchUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc

    @r.get("/overview")
    def overview(campus: str = "MAIN", _=Depends(ku_only)):
        c = campus.upper()
        if c not in ("MAIN", "SAN"):
            raise HTTPException(400, "campus must be MAIN or SAN")
        return bundle().overview(c)

    @r.get("/experiments/{code}")
    def experiment(code: str, _=Depends(ku_only)):
        c = code.upper()
        if c not in ("E1", "E2"):
            raise HTTPException(404, "experiment must be E1 or E2 (E3: /san, E4: /rule)")
        return bundle().experiment(c)

    @r.get("/rule")
    def rule(_=Depends(ku_only)):
        return bundle().rule_payload()

    @r.get("/san")
    def san(_=Depends(ku_only)):
        return bundle().san()

    @r.get("/provenance")
    def provenance(_=Depends(ku_only)):
        return bundle().provenance()

    return r
