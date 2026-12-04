import json
from pathlib import Path
import pandas as pd
R=Path(__file__).resolve().parents[1]
f=[json.loads(x) for x in (R/'data/acn_forecasts.jsonl').read_text().splitlines()]
t=[json.loads(x) for x in (R/'data/acn_outcomes.jsonl').read_text().splitlines()]
assert len(set(x['record_id'] for x in f))==len(f)==2016
assert {x['record_id'] for x in f}=={x['record_id'] for x in t}
assert all(pd.Timestamp(x['issued_at'])<pd.Timestamp(x['target_end']) for x in f)
assert all('actual' not in x and 'recorded_kwh' not in x for x in f)
u=pd.read_csv(R/'data/urbanev_forecasts.csv');d=pd.read_csv(R/'data/monitor_invest_events.csv')
assert 'actual_kwh' not in u
assert not set(['realized_cost_units','oracle_cost_units','oracle_install_day','planning_regret_units','install_day'])&set(d.columns)
assert not u.duplicated(['zone','history_days','task','origin']).any()
joined=d.merge(u[['zone','history_days','task','origin','gate_action']],left_on=['zone','history_days','forecast_task','source_clock_time'],right_on=['zone','history_days','task','origin'],how='left',validate='many_to_one')
assert joined.gate_action.notna().all()
assert not ((joined.action=='INVEST')&(joined.gate_action=='ABSTAIN')).any()
assert (d.groupby('scenario_episode_id').action.apply(lambda x:(x=='INVEST').sum())<=1).all()
result={'passed':True,'forecast_records':len(f),'urbanev_records':len(u),'decision_events':len(d),'decision_forecast_joins_valid':True,'future_evaluation_labels_removed_from_operational_exports':True}
(R/'handoff_verification.json').write_text(json.dumps(result,indent=2));print(result)
