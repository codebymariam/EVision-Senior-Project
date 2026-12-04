import json, sys, urllib.request, urllib.parse

import os
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
BASE=os.environ.get('EVISION_API_BASE', 'http://127.0.0.1:8000')
OUT=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')
os.makedirs(OUT, exist_ok=True)
env={}
for line in open(ROOT+'/.env'):
    if '=' in line and not line.startswith('#'):
        k,v=line.strip().split('=',1); env[k]=v.strip('"\'')
def login(org):
    body=json.dumps({"organization":org,"email":env[f"{org}_LOGIN_EMAIL"],"password":env[f"{org}_LOGIN_PASSWORD"]}).encode()
    r=urllib.request.Request(BASE + '/api/v1/auth/login',data=body,headers={'Content-Type':'application/json'})
    return json.load(urllib.request.urlopen(r))
def get(tok,path,params=None):
    q=('?'+urllib.parse.urlencode(params)) if params else ''
    r=urllib.request.Request(BASE + path + q,headers={'Authorization':'Bearer '+tok})
    return urllib.request.urlopen(r).read()
ext=login('OTHERCOMPANY'); ku=login('KU')
json.dump(ext, open(os.path.join(OUT,'login_ext.json'),'w')); json.dump(ku, open(os.path.join(OUT,'login_ku.json'),'w'))
t=ext['access_token']; k=ku['access_token']
opts=json.loads(get(t,'/api/v1/research/urbanev/options')); zone=opts['zones'][0]; origin=opts['origins'][0]
runs=json.loads(get(t,'/api/v1/research/planning/runs',{'dataset_id':'URBANEV','limit':1}))
abstain_origin=None
series=json.loads(get(t,'/api/v1/research/urbanev/series',{'zone':zone,'history_days':14,'task':'h1'}))
for p in series['points']:
    if p['gate_action']=='ABSTAIN': abstain_origin=p['origin_source_clock']; break
E=[("context","/api/v1/research/context",{},"ResearchContext",t),
("recons","/api/v1/research/acn/reconstructions",{},"[AcnReconstruction]",t),
("replaystate","/api/v1/research/acn/replay/state",{"reconstruction":"ACN_constrained"},"ReplayState",t),
("frame_h24","/api/v1/research/acn/replay/frame",{"reconstruction":"ACN_constrained","horizon":24},"AcnFrame",t),
("frame_h1","/api/v1/research/acn/replay/frame",{"reconstruction":"ACN_uniform","horizon":1},"AcnFrame",t),
("acnseries","/api/v1/research/acn/series",{"reconstruction":"ACN_constrained","horizon":6,"lookback_hours":48},"AcnSeries",t),
("acneval","/api/v1/research/acn/evaluation",{"reconstruction":"ACN_constrained","horizon":1},"ForecastEvaluation",t),
("acnoffline","/api/v1/research/acn/offline-evaluation",{"reconstruction":"ACN_uniform"},"OfflineEvaluation",t),
("urbopts","/api/v1/research/urbanev/options",{},"UrbanEvOptions",t),
("urbrecord","/api/v1/research/urbanev/record",{"zone":zone,"history_days":14,"task":"h1","origin":origin},"UrbanEvRecord",t),
("urbseries","/api/v1/research/urbanev/series",{"zone":zone,"history_days":14,"task":"peak24"},"UrbanEvSeries",t),
("gatesum","/api/v1/research/urbanev/gate-summary",{"zone":zone,"history_days":14},"GateSummary",t),
("urboffline","/api/v1/research/urbanev/offline-evaluation",{"zone":zone,"history_days":14,"task":"h1"},"OfflineEvaluation",t),
("episodes","/api/v1/research/scenarios/episodes",{"zone":zone,"history_days":14},"ScenarioEpisodeList",t),
("episode","/api/v1/research/scenarios/episodes/GATED_7",{},"ScenarioEpisodeDetail",t),
("passport","/api/v1/research/passport",{},"EvidencePassportDoc",t),
("simseries","/api/v1/research/simulator/series",{"horizon":1,"lookback_hours":48},"SimulatorSeries",t),
("simquar","/api/v1/research/simulator/quarantine",{"limit":50},"[SimulatorQuarantineItem]",t),
("profiles","/api/v1/research/planning/profiles",{},"PlanningProfiles",t),
("runs_sim","/api/v1/research/planning/runs",{"dataset_id":"SIMULATOR","limit":5},"[DecisionRun]",t),
("runs_urb","/api/v1/research/planning/runs",{"dataset_id":"URBANEV","limit":5},"[DecisionRun]",t),
("sysalerts","/api/v1/research/alerts/system",{},"SystemAlerts",t),
("simsummary","/api/v1/team1/simulator/summary",{},"Team1SimulatorSummary",t),
("simhours","/api/v1/team1/simulator/hours",{"limit":168},"[Team1SimulatorHour]",t),
("simeval","/api/v1/team1/simulator/evaluation",{},"Team1SimulatorEvaluation",t),
("alerts_ext","/api/v1/alerts",{"site_id":"OTHERCOMPANY_MAIN","limit":50},"[SecurityAlert]",t),
("quar_ext","/api/v1/quarantine",{"site_id":"OTHERCOMPANY_MAIN","limit":50},"[QuarantinedMeasurement]",t),
("health","/api/v1/health",{},"HealthResponse",t),
("ku_infra","/api/v1/infrastructure/profile",{},"KUInfrastructureResponse",k),
("ku_forecast","/api/v1/forecasts/latest",{"site_id":"KU_MAIN"},"Forecast?",k),
("ku_meas","/api/v1/measurements",{"site_id":"KU_MAIN","limit":100},"[Measurement]",k),
("ku_summary","/api/v1/platform/summary",{"site_id":"KU_MAIN"},"PlatformSummary",k),
("ku_opt","/api/v1/optimizations/latest",{"site_id":"KU_MAIN"},"Optimization?",k),
("ku_evidence","/api/v1/evidence/passport/latest",{"site_id":"KU_MAIN"},"EvidencePassport?",k),
("ku_ts","/api/v1/measurements/timeseries",{"site_id":"KU_MAIN","period":"day"},"[TimeSeriesPoint]",k),
("ku_alerts","/api/v1/alerts",{"site_id":"KU_MAIN","limit":50},"[SecurityAlert]",k),
("ku_quar","/api/v1/quarantine",{"site_id":"KU_MAIN","limit":50},"[QuarantinedMeasurement]",k),
]
if abstain_origin:
    E.append(("urbrecord_abstain","/api/v1/research/urbanev/record",{"zone":zone,"history_days":14,"task":"h1","origin":abstain_origin},"UrbanEvRecord",t))
if runs: E.append(("realized",f"/api/v1/research/planning/runs/{runs[0]['decision_run_id']}/realized",{},"RealizedOutcome",t))
manifest=[]
for name,path,params,typ,tok in E:
    try:
        data=get(tok,path,params); open(os.path.join(OUT, name + '.json'),'wb').write(data); manifest.append((name,typ,path))
    except Exception as e:
        print("FETCH FAIL",name,path,e)
manifest.append(("login_ext","LoginResponse","/api/v1/auth/login")); manifest.append(("login_ku","LoginResponse","/api/v1/auth/login"))
json.dump(manifest,open(os.path.join(OUT,'manifest.json'),'w'),indent=1)
print(len(manifest),"fixtures")

# ---------------------------------------------------------------- v18.2 KU monthly workspace
def post(tok, path, body):
    r = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                               headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'})
    return urllib.request.urlopen(r).read()

KU_E = []
def ku_cap(name, path, params, typ, method="GET", body=None):
    try:
        data = post(k, path, body) if method == "POST" else get(k, path, params)
        open(os.path.join(OUT, name + '.json'), 'wb').write(data)
        KU_E.append((name, typ, path))
        return json.loads(data)
    except Exception as e:
        print("FETCH FAIL", name, path, e)

ctl = lambda **b: post(k, '/api/v1/ku/replay/control', {"campus": "MAIN", **b})
ctl(action="reset")
ku_cap("ku_context", "/api/v1/ku/context", {}, "KUContext")
fv = ku_cap("ku_forecast_hist", "/api/v1/ku/forecast", {"campus": "MAIN"}, "KUForecastView")
ku_cap("ku_forecast_san", "/api/v1/ku/forecast", {"campus": "SAN"}, "KUForecastView")
lab = ku_cap("ku_modellab", "/api/v1/ku/model-lab", {"campus": "MAIN"}, "KUModelLab")
tm = fv["forecast"][2]["target_month"]
ku_cap("ku_explain", "/api/v1/ku/explain", {"campus": "MAIN", "target_month": tm}, "KUExplanation")
ku_cap("ku_explain_hybrid", "/api/v1/ku/explain", {"campus": "MAIN", "target_month": tm, "model": "hybrid"}, "KUExplanation")
ku_cap("ku_explain_unavail", "/api/v1/ku/explain", {"campus": "MAIN", "target_month": "2031-01"}, "KUExplanation")
alts = [r["key"] for r in lab["leaderboard"] if r.get("eligible") and not r.get("selected")][:2]
ku_cap("ku_compare", "/api/v1/ku/forecast/compare", {"campus": "MAIN", "models": ",".join(alts)}, "KUCompare")
ku_cap("ku_inventory_main", "/api/v1/ku/inventory", {"campus": "MAIN"}, "KUInventory")
ku_cap("ku_inventory_san", "/api/v1/ku/inventory", {"campus": "SAN"}, "KUInventory")
ku_cap("ku_whatif_options", "/api/v1/ku/whatif/options", {"campus": "MAIN"}, "KUWhatIfOptions")
ku_cap("ku_whatif_options_san", "/api/v1/ku/whatif/options", {"campus": "SAN"}, "KUWhatIfOptions")
ku_cap("ku_decision", "/api/v1/ku/decision", {"campus": "MAIN"}, "KUDecision")
ku_cap("ku_decision_san", "/api/v1/ku/decision", {"campus": "SAN"}, "KUDecision")
ku_cap("ku_whatif_unknown_cost", "/api/v1/ku/whatif", None, "KUWhatIfResult", "POST",
       {"campus": "MAIN", "changes": [{"action": "add", "type_id": "MAIN-T1", "count": 2}], "assumptions": {}})
ku_cap("ku_whatif_sensitivity", "/api/v1/ku/whatif", None, "KUWhatIfResult", "POST",
       {"campus": "MAIN", "changes": [{"action": "remove", "asset_id": "KU-MAIN-A01"}, {"action": "add", "type_id": "MAIN-T4", "count": 1}],
        "assumptions": {"growth_pct": 250, "peak_window_hours": 2, "cost_per_added_asset_aed": 30000, "penalty_per_unserved_kwh_aed": 2, "cvar_alpha": 0.95},
        "name": "decode fixture", "save": True})
ku_cap("ku_whatif_san", "/api/v1/ku/whatif", None, "KUWhatIfResult", "POST", {"campus": "SAN", "changes": [], "assumptions": {}})
ku_cap("ku_scenarios", "/api/v1/ku/whatif/scenarios", {"campus": "MAIN"}, "KUScenarioList")
ku_cap("ku_alerts_sys", "/api/v1/ku/alerts", {}, "SystemAlertsKU")
ku_cap("ku_replay_state", "/api/v1/ku/replay/state", {"campus": "MAIN"}, "KUReplayStateResponse")
ku_cap("ku_ctl_mode", "/api/v1/ku/replay/control", None, "KUControlResponse", "POST", {"campus": "MAIN", "action": "set_mode", "mode": "REPLAY"})
ctl(action="step"); ctl(action="step")
ku_cap("ku_forecast_fixed", "/api/v1/ku/forecast", {"campus": "MAIN"}, "KUForecastView")
ctl(action="set_forecast_mode", forecast_mode="ROLLING")
f2 = ku_cap("ku_forecast_rolling", "/api/v1/ku/forecast", {"campus": "MAIN"}, "KUForecastView")
ku_cap("ku_change", "/api/v1/ku/forecast-change", {"campus": "MAIN", "target_month": f2["forecast"][0]["target_month"]}, "KUForecastChange")
ku_cap("ku_trace", "/api/v1/ku/vintage-trace", {"campus": "MAIN", "target_month": f2["forecast"][0]["target_month"]}, "KUVintageTrace")
ku_cap("ku_vintages", "/api/v1/ku/vintages", {"campus": "MAIN"}, None)
ctl(action="set_mode", mode="SIMULATED_FUTURE"); ctl(action="step")
ku_cap("ku_forecast_sim", "/api/v1/ku/forecast", {"campus": "MAIN"}, "KUForecastView")
ctl(action="reset")
# ---------------------------------------------------------------- v18.3 evidence layer
ctl(action="reset")
ku_cap("ku_scopes_main", "/api/v1/ku/scopes", {"campus": "MAIN"}, "KUScopes")
ku_cap("ku_scopes_san", "/api/v1/ku/scopes", {"campus": "SAN"}, "KUScopes")
ku_cap("ku_coverage_main", "/api/v1/ku/coverage", {"campus": "MAIN"}, "KUCoverage")
ku_cap("ku_coverage_san", "/api/v1/ku/coverage", {"campus": "SAN"}, "KUCoverage")
ku_cap("ku_twin_main", "/api/v1/ku/twin", {"campus": "MAIN"}, "KUTwin")
ku_cap("ku_twin_san", "/api/v1/ku/twin", {"campus": "SAN"}, "KUTwin")
ku_cap("ku_asset_metered", "/api/v1/ku/asset", {"campus": "MAIN", "asset_id": "KU-MAIN-A01"}, "KUAssetDetail")
ku_cap("ku_asset_inferred", "/api/v1/ku/asset", {"campus": "MAIN", "asset_id": "KU-MAIN-A08"}, "KUAssetDetail")
ku_cap("ku_asset_dc", "/api/v1/ku/asset", {"campus": "MAIN", "asset_id": "KU-MAIN-A07"}, "KUAssetDetail")
ku_cap("ku_asset_shared", "/api/v1/ku/asset", {"campus": "SAN", "asset_id": "KU-SAN-A05"}, "KUAssetDetail")
ku_cap("ku_asset_san_unmetered", "/api/v1/ku/asset", {"campus": "SAN", "asset_id": "KU-SAN-A01"}, "KUAssetDetail")
ku_cap("ku_hierarchy_main", "/api/v1/ku/hierarchy", {"campus": "MAIN"}, "KUHierarchy")
ku_cap("ku_hierarchy_san", "/api/v1/ku/hierarchy", {"campus": "SAN"}, "KUHierarchy")
ku_cap("ku_recommendation_main", "/api/v1/ku/recommendation", {"campus": "MAIN"}, "KURecommendation")
ku_cap("ku_recommendation_san", "/api/v1/ku/recommendation", {"campus": "SAN"}, "KURecommendation")
ku_cap("ku_forecast_meter", "/api/v1/ku/forecast", {"campus": "MAIN", "scope": "METER:EXAMPLE-METER-001"}, "KUForecastView")
ku_cap("ku_forecast_asset", "/api/v1/ku/forecast", {"campus": "MAIN", "scope": "ASSET:KU-MAIN-A03"}, "KUForecastView")
ku_cap("ku_modellab_meter", "/api/v1/ku/model-lab", {"campus": "MAIN", "scope": "METER:EXAMPLE-METER-001"}, "KUModelLab")
ku_cap("ku_modellab_san_short", "/api/v1/ku/model-lab", {"campus": "SAN"}, "KUModelLab")
ku_cap("ku_explain_san_short", "/api/v1/ku/explain", {"campus": "SAN", "target_month": "2026-03"}, "KUExplanation")
for sc in ("SAN-FDR-EXAMPLE-B", "SAN-FDR-EXAMPLE-A"):
    ku_cap(f"ku_forecast_san_{sc[-6:].lower()}", "/api/v1/ku/forecast", {"campus": "SAN", "scope": f"METER:{sc}"}, "KUForecastView")
ku_cap("ku_conc", "/api/v1/ku/scenario/concurrency", None, "KUConcurrency", "POST", {"campus": "MAIN", "basis": "FULL_CAMPUS_ESTIMATED"})
ku_cap("ku_occ", "/api/v1/ku/scenario/occupancy", None, "KUOccupancy", "POST", {"campus": "MAIN", "basis": "METERED", "assumptions": {"avg_session_kwh": 20}})
ku_cap("ku_elec", "/api/v1/ku/scenario/electrical", None, "KUElectrical", "POST", {"campus": "MAIN", "basis": "FULL_CAMPUS_ESTIMATED", "assumed_kw": 150})
ku_cap("ku_cost_unknown", "/api/v1/ku/scenario/cost-batch", None, "KUCostBatch", "POST", {"campus": "MAIN"})
ku_cap("ku_cost_sens", "/api/v1/ku/scenario/cost-batch", None, "KUCostBatch", "POST",
       {"campus": "MAIN", "costs": {"hardware_aed": 20000, "installation_aed": 6000}, "demand_scope": "FULL_CAMPUS_ESTIMATED", "counts": [1, 2, 4]})
ku_cap("ku_whatif_full", "/api/v1/ku/whatif", None, "KUWhatIfResult", "POST",
       {"campus": "MAIN", "changes": [{"action": "upgrade", "asset_id": "KU-MAIN-A02", "type_id": "MAIN-T1"}], "assumptions": {}, "demand_scope": "FULL_CAMPUS_ESTIMATED"})
ku_cap("ku_ladder", "/api/v1/ku/evidence-ladder", {}, "KULadder")
ku_cap("ku_context_v183", "/api/v1/ku/context", {}, "KUContext")

# v18.3.5 SAN short-history replay (replay_note) — reset afterwards
post(k, '/api/v1/ku/replay/control', {"campus": "SAN", "action": "set_mode", "mode": "REPLAY"})
post(k, '/api/v1/ku/replay/control', {"campus": "SAN", "action": "step"})
ku_cap("ku_forecast_san_replay", "/api/v1/ku/forecast", {"campus": "SAN"}, "KUForecastView")
post(k, '/api/v1/ku/replay/control', {"campus": "SAN", "action": "reset"})

# v18.5 KU transfer learning & data scarcity (read-only research evidence, KU token)
ku_cap("kutr_overview_main", "/api/v1/ku/transfer-research/overview", {"campus": "MAIN"}, "KUTROverview")
ku_cap("kutr_overview_san", "/api/v1/ku/transfer-research/overview", {"campus": "SAN"}, "KUTROverview")
ku_cap("kutr_e1", "/api/v1/ku/transfer-research/experiments/E1", {}, "KUTRExperiment")
ku_cap("kutr_e2", "/api/v1/ku/transfer-research/experiments/E2", {}, "KUTRExperiment")
ku_cap("kutr_rule", "/api/v1/ku/transfer-research/rule", {}, "KUTRRule")
ku_cap("kutr_san", "/api/v1/ku/transfer-research/san", {}, "KUTRSan")
ku_cap("kutr_provenance", "/api/v1/ku/transfer-research/provenance", {}, "KUTRProvenance")

# v18.4 virtual charging site (External Research token), decoded with KUDecoder like the app
def site_cap(name, path, params, typ, method="GET", body=None):
    try:
        data = post(t, path, body) if method == "POST" else get(t, path, params)
        open(os.path.join(OUT, name + '.json'), 'wb').write(data)
        KU_E.append((name, typ, path))
    except Exception as e:
        print("FETCH FAIL", name, path, e)

site_cap("site_overview", "/api/v1/site/overview", {}, "SiteOverview")
site_cap("site_control", "/api/v1/site/control", {}, "SiteControl")
site_cap("site_timeline", "/api/v1/site/timeline", {"hours": 168}, "SiteTimeline")
site_cap("site_performance", "/api/v1/site/performance", {}, "SitePerformance")
site_cap("site_trust", "/api/v1/site/trust", {}, "SiteTrust")
site_cap("site_config", "/api/v1/site/config", {}, "SiteConfig")
site_cap("site_awareness", "/api/v1/site/recommendation", {}, "SiteAwareness")
site_cap("site_demo_h1", "/api/v1/site/research-demo", None, "SiteResearchDemo", "POST", {"horizon": 1})
site_cap("site_demo_h6_1charger", "/api/v1/site/research-demo", None, "SiteResearchDemo", "POST", {"horizon": 6, "overrides": {"chargers": 1}})
site_cap("site_demo_infeasible", "/api/v1/site/research-demo", None, "SiteResearchDemo", "POST", {"horizon": 24, "overrides": {"electrical_limit_kw": 5, "base_load_kw": 2}})
site_cap("site_decisions", "/api/v1/site/decisions", {}, "[SiteDecision]")
site_cap("site_alerts", "/api/v1/site/alerts", {}, "[SiteAlert]")
site_cap("site_provenance", "/api/v1/site/provenance", {}, "SiteProvenance")

# v19.0 operator analytics, operator settings and EV Growth & Infrastructure Outlook
site_cap("ops_site", "/api/v1/site/operations", {}, "SiteOperations")
site_cap("ops_site_settings", "/api/v1/site/operator-settings", {}, "OperatorSettings")
site_cap("outlook_site_context", "/api/v1/site/outlook/context", {}, "OutlookContext")
ku_cap("ops_ku_main", "/api/v1/ku/operations", {"campus": "MAIN"}, "KUOperations")
ku_cap("ops_ku_san", "/api/v1/ku/operations", {"campus": "SAN"}, "KUOperations")
ku_cap("ops_ku_settings", "/api/v1/ku/operator-settings", {"campus": "MAIN"}, "OperatorSettings")
ku_cap("outlook_ku_context_main", "/api/v1/ku/outlook/context", {"campus": "MAIN"}, "OutlookContext")
ku_cap("outlook_ku_context_san", "/api/v1/ku/outlook/context", {"campus": "SAN"}, "OutlookContext")
# v19.2 forecast history, explanations and CO2e categories
for w in ("24h", "7d", "30d"):
    for h in (1, 6, 24):
        site_cap(f"fh_{w}_h{h}", "/api/v1/site/forecast-history", {"window": w, "horizon": h}, "SiteForecastHistory")
for h in (1, 6, 24):
    site_cap(f"why_forecast_h{h}", "/api/v1/site/explain/forecast", {"horizon": h}, "ForecastExplanation")
site_cap("why_decision_site", "/api/v1/site/explain/decision", {}, "DecisionExplanations")
ku_cap("why_decision_ku_main", "/api/v1/ku/explain/decision", {"campus": "MAIN"}, "DecisionExplanations")
ku_cap("why_decision_ku_san", "/api/v1/ku/explain/decision", {"campus": "SAN"}, "DecisionExplanations")
PLAIN = []   # decoded with OutlookJSON.decoder (plain JSONDecoder, explicit CodingKeys) as in OperationsStore


def plain_cap(name, data, typ, path):
    open(os.path.join(OUT, name + '.json'), 'wb').write(data if isinstance(data, bytes) else json.dumps(data).encode())
    PLAIN.append((name, typ, path))


try:
    tpl_site = json.loads(get(t, "/api/v1/site/outlook/template"))
    plain_cap("outlook_site_template", tpl_site, "OutlookTemplateResponse", "/api/v1/site/outlook/template")
    sc = tpl_site["scenario"]
    site_cap("outlook_site_eval_example", "/api/v1/site/outlook/evaluate", None, "OutlookResult", "POST", {"scenario": sc})
    full = json.loads(json.dumps(sc))
    full["costs"] = {"capex_per_charger_aed": 1, "install_per_charger_aed": 1, "opex_per_charger_year_aed": 1, "discount_rate": 0.05,
                     "asset_life_years": 8, "lead_time_months": 6, "unserved_penalty_aed_per_kwh": 1, "source": "decode-check values"}
    site_cap("outlook_site_eval_costs", "/api/v1/site/outlook/evaluate", None, "OutlookResult", "POST", {"scenario": full})
    created = json.loads(post(t, "/api/v1/site/outlook/scenarios", {"scenario": {**sc, "name": "decode-check (temporary)"}}))
    plain_cap("outlook_site_scenarios", get(t, "/api/v1/site/outlook/scenarios"), "OutlookScenarioList", "/api/v1/site/outlook/scenarios")
    site_cap("outlook_site_eval_saved", f"/api/v1/site/outlook/scenarios/{created['scenario_id']}/evaluation", {}, "OutlookResult")
    site_cap("why_scenario_site", f"/api/v1/site/outlook/scenarios/{created['scenario_id']}/explanation", {}, "DecisionExplanation")
    created2 = json.loads(post(t, "/api/v1/site/outlook/scenarios", {"scenario": {**full, "is_example": False, "name": "decode-check non-example (temporary)"}}))
    site_cap("ops_site_with_scenario", "/api/v1/site/operations", {}, "SiteOperations")
    site_cap("why_decision_site_with_scenario", "/api/v1/site/explain/decision", {}, "DecisionExplanations")
    site_cap("why_scenario_site_costs", f"/api/v1/site/outlook/scenarios/{created2['scenario_id']}/explanation", {}, "DecisionExplanation")
    import urllib.request as _ur2
    _ur2.urlopen(_ur2.Request(BASE + f"/api/v1/site/outlook/scenarios/{created2['scenario_id']}", method="DELETE",
                              headers={"Authorization": "Bearer " + t}))
    import urllib.request as _ur
    _ur.urlopen(_ur.Request(BASE + f"/api/v1/site/outlook/scenarios/{created['scenario_id']}", method="DELETE",
                            headers={"Authorization": "Bearer " + t}))
    tpl_ku = json.loads(get(k, "/api/v1/ku/outlook/template", {"campus": "MAIN"}))
    plain_cap("outlook_ku_template", tpl_ku, "OutlookTemplateResponse", "/api/v1/ku/outlook/template")
    ksc = tpl_ku["scenario"]
    ku_cap("outlook_ku_eval_unknown_profile", "/api/v1/ku/outlook/evaluate?campus=MAIN", None, "OutlookResult", "POST", {"scenario": ksc})
    hyp = json.loads(json.dumps(ksc))
    hyp["load"] = {"profile_mode": "HYPOTHETICAL", "hourly_shares": [0.1 if 8 <= h < 18 else 0 for h in range(24)], "design_day_factor": 1.2}
    ku_cap("outlook_ku_eval_hypothetical", "/api/v1/ku/outlook/evaluate?campus=MAIN", None, "OutlookResult", "POST", {"scenario": hyp})
except Exception as e:  # noqa: BLE001
    print("FETCH FAIL outlook", e)
json.dump(PLAIN, open(os.path.join(OUT, 'manifest_plain.json'), 'w'), indent=1)

# ---------------------------------------------------------------- v21.0 unified platform (all five workspaces)
# Read-only: GET endpoints plus the tariff PREVIEW (validates and prices; stores nothing). Existing simulation runs are read, never created.
PLAT = []
ORGS = ("KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY")
try:
    ptoks = {o: login(o)['access_token'] for o in ORGS}
    def plat_cap(org, name, path, params, typ, body=None):
        try:
            data = post(ptoks[org], path, body) if body is not None else get(ptoks[org], path, params)
            open(os.path.join(OUT, name + '.json'), 'wb').write(data)
            PLAT.append((name, typ, path))
            return json.loads(data)
        except Exception as e:  # noqa: BLE001
            print("FETCH FAIL", name, path, e)
    for org in ORGS:
        o = org.lower()
        plat_cap(org, f"plat_workspace_{o}", "/api/v1/platform/workspace", {}, "PlatWorkspace")
        plat_cap(org, f"plat_datasource_{o}", "/api/v1/platform/data-source", {}, "PlatDataSource")
        # v21.1 Virtual Operations (reads advance the virtual site — the normal running behaviour, never historical data)
        plat_cap(org, f"plat_ops_{o}", "/api/v1/platform/operations", {}, "PlatOpsState")
        for per in ("day", "week", "month"):
            plat_cap(org, f"plat_ops_finance_{o}_{per}", "/api/v1/platform/finance", {"mode": "operations", "period": per}, "PlatOpsFinance")
        plat_cap(org, f"plat_ops_forecast_{o}", "/api/v1/platform/forecast", {"mode": "operations"}, "PlatOpsForecast")
        plat_cap(org, f"plat_alerts_{o}_operations", "/api/v1/platform/alerts", {"mode": "operations"}, "PlatAlerts")
        for ep in ("insights", "infrastructure", "sustainability"):
            plat_cap(org, f"plat_{ep}_{o}_operations", f"/api/v1/platform/{ep}", {"mode": "operations"}, "PlatAny")
        for mode in ("operations", "historical", "replay", "simulation", "security_test"):
            plat_cap(org, f"plat_home_{o}_{mode}", "/api/v1/platform/home", {"mode": mode, "record_visit": "false"}, "PlatHome")
            plat_cap(org, f"plat_decision_{o}_{mode}", "/api/v1/platform/decisions", {"mode": mode}, "PlatDecision")
        for mode in ("historical", "replay"):
            plat_cap(org, f"plat_forecast_{o}_{mode}", "/api/v1/platform/forecast", {"mode": mode}, "PlatForecastView")
            plat_cap(org, f"plat_alerts_{o}_{mode}", "/api/v1/platform/alerts", {"mode": mode}, "PlatAlerts")
            for ep in ("insights", "infrastructure", "finance", "sustainability"):
                plat_cap(org, f"plat_{ep}_{o}_{mode}", f"/api/v1/platform/{ep}", {"mode": mode}, "PlatAny")
        if org in ("MALL", "BUS_STATION", "GOV_AGENCY"):
            plat_cap(org, f"plat_forecast_{o}_sessions", "/api/v1/platform/forecast", {"measure": "sessions"}, "PlatForecastView")
        plat_cap(org, f"plat_tariffs_{o}", "/api/v1/platform/tariffs", {}, "PlatTariffList")
        # v21.5 — decision support (hub + every module), charger detail, timeline, electricity cost, tariff comparison
        plat_cap(org, f"plat_hub_{o}", "/api/v1/platform/decisions/hub", {}, "PlatHub")
        for mod in ("home", "activity", "insights", "forecasting", "infrastructure", "tariffs", "finance", "sustainability", "security"):
            plat_cap(org, f"plat_recs_{o}_{mod}", "/api/v1/platform/recommendations", {"module": mod}, "PlatRecList")
        tl = plat_cap(org, f"plat_timeline_{o}", "/api/v1/platform/operations/timeline", {"hours": "24"}, "PlatTimeline")
        for cid in ((tl or {}).get("chargers") or [])[:2]:
            plat_cap(org, f"plat_ops_charger_{o}_{cid}", f"/api/v1/platform/operations/chargers/{cid}", {}, "PlatOpsChargerDetail")
        plat_cap(org, f"plat_costeditor_{o}", "/api/v1/platform/finance/electricity-cost", {}, "PlatCostEditor")
        plat_cap(org, f"plat_cmpref_{o}", "/api/v1/platform/tariffs/compare-reference", None, "PlatAny",
                 body={"mode": "HOURLY", "definition": {"periods": [{"start": "00:00", "end": "12:00", "price": 0.5},
                                                                   {"start": "12:00", "end": "24:00", "price": 1.0}]}})
        plat_cap(org, f"plat_settings_{o}", "/api/v1/platform/settings", {}, "PlatSettings")
        plat_cap(org, f"plat_replay_{o}", "/api/v1/platform/replay", {}, "PlatReplay")
        runs = plat_cap(org, f"plat_simruns_{o}", "/api/v1/platform/simulation/runs", {}, "PlatSimRunList")
        for r in (runs or {}).get("runs", [])[:2]:
            plat_cap(org, f"plat_simrun_{o}_{r['run_id']}", f"/api/v1/platform/simulation/runs/{r['run_id']}", {}, "PlatSimRun")
        for mode, d in (("FIXED", {"price_per_kwh": 0.5}), ("HOURLY", {"periods": [{"start": "00:00", "end": "08:00", "price": 0.4},
                                                                                    {"start": "08:00", "end": "24:00", "price": 1.0}]}),
                        ("WEEKLY", {"days": {"weekday": [{"start": "00:00", "end": "24:00", "price": 1.0}],
                                             "weekend": [{"start": "00:00", "end": "24:00", "price": 0.6}]},
                                    "special_dates": [{"date": "2021-10-01", "label": "holiday", "free": True}]}), ("FREE", {})):
            plat_cap(org, f"plat_tariff_preview_{o}_{mode.lower()}", "/api/v1/platform/tariffs/preview", None, "PlatTariffPreview",
                     body={"mode": mode, "definition": d})
except Exception as e:  # noqa: BLE001
    print("FETCH FAIL platform", e)
json.dump(PLAT, open(os.path.join(OUT, 'manifest_platform.json'), 'w'), indent=1)
print(len(PLAT), "platform fixtures")

for campus in ("MAIN", "SAN"):
    ku_cap(f"ku_infrastructure_{campus.lower()}", "/api/v1/ku/infrastructure", {"campus": campus}, "KUAssetInfrastructure")

# ---------------------------------------------------------------- v21.0 EVision Security Center (all five workspaces)
# Read-only, except one forecast-input verification on a Security Test Lab (TEST) record of External Research.
try:
    toks = {"KU": k, "OTHERCOMPANY": t, "MALL": login('MALL')['access_token'], "BUS_STATION": login('BUS_STATION')['access_token'],
            "GOV_AGENCY": login('GOV_AGENCY')['access_token']}
    def sec_cap(org, name, path, params, typ, method="GET"):
        try:
            data = post(toks[org], path, {}) if method == "POST" else get(toks[org], path, params)
            open(os.path.join(OUT, name + '.json'), 'wb').write(data)
            KU_E.append((name, typ, path))
            return json.loads(data)
        except Exception as e:  # noqa: BLE001
            print("FETCH FAIL", name, path, e)
    for org in ("KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY"):
        o = org.lower()
        sec_cap(org, f"sec_research_{o}", "/api/v1/security/research", {}, "SecResearch")
        sec_cap(org, f"sec_badge_{o}", "/api/v1/security/badge", {}, "SecBadge")
        for per in ("24h", "7d", "30d", "90d"):
            sec_cap(org, f"sec_overview_{o}_{per}", "/api/v1/security/overview", {"period": per}, "SecOverview")
        for st in ("open", "all"):
            sec_cap(org, f"sec_incidents_{o}_{st}", "/api/v1/security/incidents", {"status": st}, "SecIncidentList")
        ev = sec_cap(org, f"sec_events_{o}", "/api/v1/security/events", {"limit": 300, "scope": "all"}, "SecEventList")
        sec_cap(org, f"sec_events_{o}_advisory", "/api/v1/security/events",
                {"scope": "operational", "incident_class": "ADVISORY", "review": "OPEN", "limit": 50}, "SecEventList")
        for sc in ("operational", "test", "all"):
            sec_cap(org, f"sec_quarantine_{o}_{sc}", "/api/v1/security/quarantine", {"scope": sc}, "SecQuarantineList")
        for per in ("24h", "30d"):
            for sc in ("operational", "test"):
                sec_cap(org, f"sec_an_incidents_{o}_{per}_{sc}", "/api/v1/security/analytics/incidents", {"period": per, "scope": sc}, "SecIncidentAnalytics")
                sec_cap(org, f"sec_an_activity_{o}_{per}_{sc}", "/api/v1/security/analytics/activity", {"period": per, "scope": sc}, "SecActivityAnalytics")
        sec_cap(org, f"sec_logs_{o}", "/api/v1/security/logs", {"limit": 100}, "SecLogList")
        sec_cap(org, f"sec_devices_{o}", "/api/v1/security/devices", {}, "SecDeviceList")
        sec_cap(org, f"sec_gate_{o}", "/api/v1/security/gate", {}, "SecGate")
        fi = sec_cap(org, f"sec_integrity_{o}", "/api/v1/security/forecast-integrity", {}, "SecForecastIntegrity")
        sec_cap(org, f"sec_forecast_inputs_{o}", "/api/v1/security/forecast-inputs", {}, "SecForecastInputList")
        for r in (fi or {}).get("rows", [])[:2]:
            sec_cap(org, f"sec_fi_detail_{o}_{r['id']}", f"/api/v1/security/forecast-inputs/{r['id']}", {}, "SecForecastInputDetail")
        sec_cap(org, f"sec_lab_{o}", "/api/v1/security/lab", {}, "SecLabInfo")
        runs = sec_cap(org, f"sec_demo_runs_{o}", "/api/v1/security/demo/runs", {}, "SecDemoRunList")
        for r in (runs or {}).get("runs", [])[:3]:
            sec_cap(org, f"sec_demo_run_{o}_{r['run_id']}", f"/api/v1/security/demo/runs/{r['run_id']}", {}, "SecDemoRun")
        seen = set()
        for e in (ev or {}).get("events", []):
            kind = (e["status"], e["is_test"], e["channel"])
            if kind not in seen:
                seen.add(kind)
                sec_cap(org, f"sec_event_{o}_{e['status']}_{'test' if e['is_test'] else 'op'}_{e['channel']}", f"/api/v1/security/events/{e['id']}", {}, "SecEventDetail")
    sec_cap("OTHERCOMPANY", "sec_research", "/api/v1/security/research", {}, "SecResearch")
    labfi = sec_cap("OTHERCOMPANY", "sec_forecast_inputs_ext_lab", "/api/v1/security/forecast-inputs", {"limit": 1}, "SecForecastInputList")
    if labfi and labfi["items"] and labfi["items"][0]["target"].startswith("LAB-RUN-"):
        sec_cap("OTHERCOMPANY", "sec_verify_ext_lab", f"/api/v1/security/forecast-inputs/{labfi['items'][0]['id']}/verify", {}, "SecVerifyResponse", "POST")
except Exception as e:  # noqa: BLE001
    print("FETCH FAIL security", e)

KU_E = [e for e in KU_E if e[1]]
json.dump(KU_E, open(os.path.join(OUT, 'manifest_ku.json'), 'w'), indent=1)
print(len(KU_E), "KU fixtures")
