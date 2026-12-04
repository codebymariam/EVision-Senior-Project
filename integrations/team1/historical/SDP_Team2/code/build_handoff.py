"""Package existing results; no new model fitting or investment recommendation."""
from pathlib import Path
import pandas as pd
import numpy as np
import json,hashlib
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'team2_handoff'

def dump(path,data):path.write_text(json.dumps(data,indent=2,allow_nan=False))

def build():
 records=[];truth=[];replay=[]
 for scenario in ['uniform','constrained']:
  base=ROOT/'alia_evaluation'/('ACN_'+scenario+'_results')/'hybrid_flag_only'
  f=pd.read_csv(base/'test_predictions.csv')
  for _,r in f.iterrows():
   issued=pd.Timestamp(r.origin).isoformat();target=pd.Timestamp(r.target_hour_end).isoformat()
   key=f'ACN_{scenario}_{issued}_h{int(r.horizon)}'
   item={'record_id':key,'passport_id':'ACN_PROXY_V1','dataset':'ACN_'+scenario,'site':'Caltech_2',
    'mode':'HISTORICAL_REPLAY','issued_at':issued,'target_start':(pd.Timestamp(target)-pd.Timedelta(hours=1)).isoformat(),
    'target_end':target,'timezone':'America/Los_Angeles','horizon_hours':int(r.horizon),'target_kind':'single_hour_energy',
    'energy_unit':'kWh','p10':float(r.P10_kWh),'p50':float(r.P50_kWh),'p90':float(r.P90_kWh),
    'interval80_lower':float(r.lower80_kWh),'interval80_upper':float(r.upper80_kWh),
    'transfer_action':None,'monitor_invest_action':None,
    'decision_status':'Not evaluated for this ACN record; use separate UrbanEV scenario stream.',
    'emissions_proxy':{'p50_kgCO2':float(r.P50_kWh*.243),'lower80_kgCO2':float(r.lower80_kWh*.243),
      'upper80_kgCO2':float(r.upper80_kWh*.243),'factor_kgCO2_kWh':.243,'factor_year':2024,'factor_scope':'EWEC annual generation reference applied counterfactually; not California or actual KU emissions.'}}
   records.append(item)
   truth.append({'record_id':key,'available_at':target,'recorded_kwh':float(r.actual_kWh),'kind':'RECONSTRUCTED_REFERENCE_NOT_METER_TRUTH'})
   if scenario=='constrained' and r.horizon==1:
    replay.append({'issued':issued,'target':target,'p50':item['p50'],'lo':item['interval80_lower'],'hi':item['interval80_upper'],'actual':float(r.actual_kWh)})
 with (OUT/'data/acn_forecasts.jsonl').open('w') as f:
  for x in records:f.write(json.dumps(x,allow_nan=False)+'\n')
 with (OUT/'data/acn_outcomes.jsonl').open('w') as f:
  for x in truth:f.write(json.dumps(x,allow_nan=False)+'\n')
 u=pd.read_csv(ROOT/'transfer_work/results/predictions.csv')
 # Remove all future evaluation labels and test-only metrics from operational handoff.
 operational=u.drop(columns=['actual_kwh'])
 operational.insert(0,'passport_id','URBANEV_TRANSFER_V1')
 operational.insert(1,'mode','HISTORICAL_SOURCE_CLOCK_UNVERIFIED')
 operational.to_csv(OUT/'data/urbanev_forecasts.csv',index=False)
 d=pd.read_csv(ROOT/'transfer_work/results/decision_episodes.csv');d=d[d.policy=='GATED']
 events=[]
 for index,r in d.iterrows():
  start=pd.Timestamp(r.episode_start);install=None if pd.isna(r.install_day) else int(r.install_day)
  for day in range(7):
   action='MONITOR' if install is None or day<install else ('INVEST' if day==install else 'ALREADY_INVESTED')
   events.append({'scenario_episode_id':f'GATED_{index}','passport_id':'URBANEV_TRANSFER_V1','zone':r.zone,
     'history_days':int(r.history_days),'source_clock_time':str(start+pd.Timedelta(days=day)),
     'timezone':None,'mode':'HISTORICAL_HYPOTHETICAL_POLICY','action':action,
     'capacity_percentile':int(r.capacity_percentile),'capacity_proxy_kwh':float(r.capacity_proxy_kwh),
     'upgrade_fraction':float(r.upgrade_fraction),'installation_cost_normalized_units':float(r.capex_units),
     'lead_days':int(r.lead_days),'forecast_risk':r.risk,
     'upgrade_active':bool(install is not None and day>=install+int(r.lead_days)),
     'forecast_task':'peak24' if r.lead_days==0 else 'peak48',
     'instruction':'Join to same zone/history/source-clock forecast. Scenario policy only; do not send to equipment.'})
 pd.DataFrame(events).to_csv(OUT/'data/monitor_invest_events.csv',index=False)
 passports={'version':'1.0','created':'2026-09-28','status':'PREPARED_FOR_TEAM2_REVIEW_NOT_SENT_OR_INTEGRATED',
 'ACN_PROXY_V1':{'model':'Rule checks + frozen Isolation Forest + direct quantile HistGradientBoosting + widening-only CQR',
   'data':'Alia ACN uniform/constrained session reconstructions, tested separately; zero session contribution for omitted hours conditional on complete export.',
   'timezone':'UTC source alignment restored, calendar America/Los_Angeles; interval-end model convention.',
   'data_quality':'Flags are not faults; originals retained; no independent fault labels.',
   'emissions':'0.243 kgCO2/kWh EWEC 2024 generation proxy; counterfactual Abu Dhabi application, not measured KU or actual California emissions.',
   'decisions':'No transfer/investment action evaluated on these ACN rows. Null is intentional, not ABSTAIN.'},
 'URBANEV_TRANSFER_V1':json.loads((ROOT/'transfer_work/results/protocol.json').read_text()),
 'decision_evidence':json.loads((ROOT/'transfer_work/results/decision_protocol.json').read_text()),
 'emissions_evidence':json.loads((ROOT/'emissions_work/results/emissions_evidence.json').read_text()),
 'trust_rule':{'validation_margin':.02,'anomaly_contamination':.01,'max_interval_width_training_mean_ratio':2.,
   'TRANSFER':'Validation RMSE beats LOCAL and best seasonal baseline by 2%.',
   'LOCAL':'Otherwise local validation RMSE beats seasonal baseline by 2%.',
   'ABSTAIN':'Neither qualifies, current anomaly flag, or too-wide/nonfinite interval. Fallback forecast untrusted; planning waits.',
   'limitation':'Gate can block beneficial upgrades; has not been validated for real infrastructure decisions.'},
 'required_before_deployment':['Verify KU meter boundaries, timezone and data provenance.','Resolve actual infrastructure capacity/cost inputs.','Agree schema and UI with Team 2.','Validate on fresh measured data; test outages and delayed arrivals.','Do not present hypotheses as live measurements.'],
 'time_contract':'A record is visible only if issued_at <= replay clock; outcomes only if available_at <= clock. Instant data availability at interval end is assumed. Real reporting delay must be added for production.',
 'uncertainty':'P50 is median. Raw quantiles differ from calibrated endpoints. No summing hourly bounds into a period-wide 80% interval.',
 'known_results':{'forecast_transfer_gain_mean_percent':{'h1':28.32,'h6':16.70,'h24':-5.93},'decision_cost_reduction_vs_local_percent':4.26,'gate_limitation':'Worse average planning cost than monitoring only in tested assumptions.'}}
 passports['code_sha256']={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in [ROOT/'alia_evaluation/code/hybrid.py',ROOT/'alia_evaluation/code/task5_forecast.py',ROOT/'transfer_work/code/experiment.py',ROOT/'transfer_work/code/decisions.py',ROOT/'emissions_work/code/emissions.py']}
 passports['evaluation_files']='evaluation/ contains retrospective metrics and fit/calibration boundaries; never online inputs.'
 dump(OUT/'Forecast_Evidence_Passport.json',passports)
 dump(OUT/'data/replay_data.json',replay)
 manifest={str(p.relative_to(OUT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (OUT/'data').iterdir()}
 dump(OUT/'data_sha256.json',manifest)
 print({'acn_forecasts':len(records),'acn_outcomes':len(truth),'urbanev_forecasts':len(u),'decision_events':len(events),'replay_steps':len(replay)+1})
if __name__=='__main__':build()
