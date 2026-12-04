from datetime import datetime, timedelta
from copy import deepcopy
import pytest
from app.platform.providers import Period
from app.platform import time_machine as TM


def sample(unit, count):
    start = datetime(2020,1,1)
    return [Period(TM.step(start,unit,i),TM.step(start,unit,i+1),float(80+(i%12)*3+i*.2),None,TM.step(start,unit,i+1)) for i in range(count)]


def test_reveal_cannot_change_predictions_or_recommendation():
    per = sample('MONTH',60)
    o = per[48].start
    hidden=TM.run(per,o,'MONTH')
    shown=TM.run(per,o,'MONTH',True)
    assert hidden['selected_model']==shown['selected_model']
    assert hidden['metrics']==shown['metrics']
    assert all(p['actual'] is None for p in hidden['points'])
    assert all(p['actual'] is not None for p in shown['points'])
    assert [p['predictions'] for p in hidden['points']]==[p['predictions'] for p in shown['points']]


def test_future_mutation_and_delayed_observation_do_not_leak():
    per=sample('MONTH',55)
    o=per[40].start
    old=TM.run(per,o,'MONTH')
    changed=deepcopy(per)
    for p in changed:
        if p.available_at>o: p.energy_kwh=1e9
    assert TM.run(changed,o,'MONTH')==old
    delayed=Period(datetime(2019,12,1),datetime(2020,1,1),1e9,None,datetime(2025,1,1))
    assert TM.run([delayed]+per,o,'MONTH')==old


def test_hybrid_is_seasonal_plus_regularized_correction():
    p=TM.run(sample('MONTH',60),datetime(2024,1,1),'MONTH')['points'][0]
    assert p['predictions']['Hybrid']==pytest.approx(max(0,p['terms']['seasonal']+p['terms']['correction']))
    assert sum(p['terms']['ridge_contributions'])==pytest.approx(p['terms']['correction'])


def test_sparse_baseline_fallback_no_invented_intervals():
    r=TM.run(sample('MONTH',6),datetime(2020,7,1),'MONTH')
    assert r['selected_model']=='Seasonal Baseline'
    assert r['decision']['action']=='ABSTAIN'
    assert all(set(p['predictions'])=={'Seasonal Baseline'} and not p['ranges'] for p in r['points'])


@pytest.mark.parametrize('unit,count', [('DAY',100),('HOUR',250)])
def test_workspace_resolution_and_horizons(unit,count):
    per=sample(unit,count)
    r=TM.run(per,per[-1].end,unit)
    assert [p['horizon'] for p in r['points']]==TM.HORIZONS[unit]
    assert all(p['actual'] is None for p in r['points'])
    assert all(p['value']>=0 for p in r['history'])


def test_origin_validation():
    with pytest.raises(ValueError): TM.run(sample('MONTH',12),datetime(2020,5,2),'MONTH')


def test_prediction_training_window_is_independent_of_later_rows():
    per=sample('DAY',720)
    origin=per[650].start
    a=TM.predict(per,origin,'DAY',7)
    b=TM.predict(per[:650],origin,'DAY',7)
    assert a==b


def test_historical_prediction_availability_respected():
    per=sample('DAY',100)
    per[70].available_at=per[98].end
    rows=TM.evaluation(per,per[-1].end,'DAY')
    for row in rows:
        assert datetime.fromisoformat(row['actual_available_at']) <= per[-1].end


def test_smappee_receipt_time_survives_duplicates_and_restart(tmp_path):
    from app.smappee import Store
    path=tmp_path/'receipt.sqlite3'
    store=Store(path)
    row={'timestamp_ms':1000,'circuit':'EV','energy_kwh':1.,'source_hash':'hash'}
    store.ingest('MAIN','mapping',[row],[],2000.)
    store.ingest('MAIN','mapping',[row],[],3000.)
    restarted=Store(path)
    assert restarted.receipt_times('MAIN','mapping')[(1000,'EV')]==2000.
    assert restarted.receipt_times('SAN','mapping')=={}
