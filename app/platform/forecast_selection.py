"""The common selected forecaster for recorded demand across platform modules."""
from datetime import datetime
from functools import lru_cache
from app.platform import forecasting as F, time_machine as TM
from app.platform.providers import Period


@lru_cache(maxsize=64)
def _run(rows, origin, unit):
    periods = [Period(datetime.fromisoformat(a),datetime.fromisoformat(b),v,None,datetime.fromisoformat(c)) for a,b,v,c in rows]
    return TM.run(periods,datetime.fromisoformat(origin),unit)


def selection(periods, origin, unit, measure="energy_kwh"):
    rows = tuple((p.start.isoformat(),p.end.isoformat(),float(p.sessions if measure=="sessions" else p.energy_kwh),p.available_at.isoformat())
                 for p in sorted(periods,key=lambda p:p.start) if p.available_at<=origin and p.end<=origin
                 and (measure!="sessions" or p.sessions is not None))
    return _run(rows,origin.isoformat(),unit)


def forecast(periods, origin, unit, measure="energy_kwh", horizons=None):
    result = selection(periods,origin,unit,measure)
    name = result["selected_model"]
    points = []
    for p in result["points"]:
        if horizons and p["horizon"] not in horizons:
            continue
        # Sparse data retains the seasonal method; no forecast is invented.
        model = name if name in p["predictions"] else TM.MODELS[0]
        band = p["ranges"].get(model)
        points.append(F.Fcst(datetime.fromisoformat(p["target"]).date(),p["horizon"],p["predictions"][model],
                             band[0] if band else None,band[1] if band else None,p["predictions"][TM.MODELS[0]]))
    return points


def evaluation(result):
    import numpy as np
    chosen=result["selected_model"]
    rows=result["backtest_rows"]
    metrics=[]
    for h in TM.HORIZONS[result["period"]]:
        pairs=[r for r in rows if r["horizon"]==h]
        if not pairs:
            continue
        a=np.array([r["actual"] for r in pairs])
        predicted=np.array([r["predictions"][chosen] for r in pairs])
        base=np.array([r["predictions"][TM.MODELS[0]] for r in pairs])
        mae=float(np.mean(abs(a-predicted)))
        baseline=float(np.mean(abs(a-base)))
        total=float(abs(a).sum())
        coverage=[]
        for r in pairs:
            residuals=[q["actual"]-q["predictions"][chosen] for q in pairs if q["actual_available_at"]<=r["origin"]]
            if len(residuals)>=8:
                lo,hi=np.quantile(residuals,[.1,.9])+r["predictions"][chosen]
                coverage.append(max(0.,lo)<=r["actual"]<=max(0.,hi))
        metrics.append({"horizon":h,"origins":len(pairs),"mae":mae,"mae_baseline":baseline,
                        "skill_vs_baseline":1-mae/baseline if baseline else None,
                        "wape":float(abs(a-predicted).sum())/total if total else None,
                        "p10_p90_coverage":float(np.mean(coverage)) if coverage else None})
    return {"available":bool(metrics),"model":chosen,"baseline":TM.MODELS[0],"metrics":metrics,"rows":[],
            "paired_models":result["metrics"],"method":result["selection_reason"]}
