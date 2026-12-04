from datetime import datetime, timedelta, timezone
from pathlib import Path
import gzip
import csv
import json

import numpy as np
import pytest

from evguard.anomaly import FrozenIsolationForest, features
from evguard.experiments import (classification_metrics, episodes_for, evaluate_impacts,
    plan_cost, read_data, seasonal_prediction, split_data, add_clean_counterfactual)

ROOT=Path(__file__).resolve().parents[1]


def test_provenance_and_chronological_split():
    rows=read_data(ROOT/'data'/'acn_hourly.csv')
    train,calibration,test=split_data(rows)
    assert (len(train),len(calibration),len(test))==(3618,1206,1206)
    assert train[-1]['measurement_timestamp_utc']<calibration[0]['measurement_timestamp_utc']
    assert calibration[-1]['measurement_timestamp_utc']<test[0]['measurement_timestamp_utc']
    assert sum(r['reconstructed_zero'] for r in rows)==24
    assert all(r['energy_kwh']==0 and r['source_timestamp_text']=='' for r in rows if r['reconstructed_zero'])
    assert sum(r['energy_kwh'] for r in rows)==pytest.approx(138202.408232829,abs=1e-6)


def test_detector_refuses_overlapping_calibration_and_is_frozen(tmp_path):
    rows=read_data(ROOT/'data'/'acn_hourly.csv')
    with pytest.raises(ValueError,match='strictly precede'):
        FrozenIsolationForest.fit(rows[:100],rows[99:120])
    detector=FrozenIsolationForest.fit(rows[:100],rows[100:150])
    before=detector.assess(rows[200])
    detector.assess({**rows[201],'energy_kwh':400.0})
    assert detector.assess(rows[200])==before
    detector.save(tmp_path)
    assert FrozenIsolationForest.load(tmp_path/'isolation_forest.joblib').assess(rows[200])==before
    assert detector.metadata['future_or_attack_data_used'] is False


def test_replay_alert_definition_does_not_depend_on_labels():
    events=[{'malicious':True,'status':'duplicate','processing_ms':1},
            {'malicious':False,'status':'duplicate','processing_ms':2},
            {'malicious':True,'status':'quarantined','processing_ms':3},
            {'malicious':False,'status':'quarantined','processing_ms':4}]
    m=classification_metrics(events)
    assert (m['tp'],m['fn'],m['fp'],m['tn'])==(1,1,1,1)
    assert m['recall']==.5
    assert m['malicious_not_inserted_fraction']==1
    assert m['duplicate_suppressed']==2


def test_forecaster_never_uses_future_and_never_fills_rejected_with_zero():
    history={i:float(i+100) for i in range(-24,101)}
    assert seasonal_prediction(history,0,1)==77
    assert seasonal_prediction(history,0,6)==82
    assert seasonal_prediction(history,0,24)==100
    history[10]=9999999  # future change cannot influence any horizon <=24
    assert seasonal_prediction(history,0,24)==100
    del history[0]
    assert seasonal_prediction(history,0,24)==99  # prior accepted fallback
    assert seasonal_prediction({},0,1) is None


def test_episode_seeds_are_reproducible_and_nonoverlapping():
    a=episodes_for(1206,11)
    assert a==episodes_for(1206,11)
    assert a!=episodes_for(1206,29)
    assert len(a)==4 and sum(e['length'] for e in a)==96
    assert all(y['start_index']-x['end_index']>48 for x,y in zip(a,a[1:]))


def test_equivalent_utc_offsets_have_same_detector_features():
    packet={'energy_kwh':20.0,'measurement_timestamp_utc':'2018-05-02T08:00:00+00:00'}
    local={**packet,'measurement_timestamp_utc':'2018-05-02T12:00:00+04:00'}
    assert np.array_equal(features([packet]),features([local]))
    labeled={**packet,'scenario':'signed_spike','malicious':True,'message_id':'anything'}
    assert np.array_equal(features([packet]),features([labeled]))


def test_clean_counterfactual_exposes_preexisting_anomalies():
    metrics=[{'scenario':'signed_bias','seed':11,'mode':'rules_if'}]
    rows=[{'scenario':'clean','seed':11,'mode':'rules_if','test_index':0,'malicious':False,'status':'quarantined'},
          {'scenario':'clean','seed':11,'mode':'rules_if','test_index':1,'malicious':False,'status':'accepted'},
          {'scenario':'signed_bias','seed':11,'mode':'rules_if','test_index':0,'malicious':True,'status':'quarantined'},
          {'scenario':'signed_bias','seed':11,'mode':'rules_if','test_index':1,'malicious':True,'status':'quarantined'}]
    add_clean_counterfactual(metrics,rows)
    assert metrics[0]['baseline_clean_alerts_on_attack_slots']==1
    assert metrics[0]['new_alerts_vs_clean_baseline']==1
    assert metrics[0]['new_alert_fraction']==.5


def test_planning_regret_oracle_is_same_surrogate():
    truth=[10.0]*24
    oracle=min(plan_cost(n,truth)[1] for n in range(4))
    assert oracle==6
    assert plan_cost(3,truth)==(0.0,6.0)
    assert plan_cost(0,truth)[1]>oracle


def test_saved_experiments_have_honest_coverage_and_confusion_totals():
    path=ROOT/'results'/'summary.json'
    if not path.exists():
        pytest.skip('Run scripts/run_experiments.py to create evidence first')
    result=json.loads(path.read_text(encoding='utf-8'))
    for row in result['security']:
        assert sum(row[k] for k in ['tp','fn','fp','tn'])==row['samples']
        if row['scenario']=='replay':
            assert row['malicious_duplicate_suppressed']==96
            assert row['recall']==0
        if row['scenario']=='clean' and row['mode']=='rules_only':
            assert row['false_positive_rate']==0
    for row in result['forecast']:
        assert row['common_forecasts']<=row['forecasts']<=row['candidates']
        assert row['coverage']==pytest.approx(row['forecasts']/row['candidates'])
    clean_gate=next(r for r in result['forecast'] if r['scenario']=='clean' and r['mode']=='rules_if_gate' and r['horizon_hours']==24)
    assert 0<clean_gate['coverage']<=1
    for row in result['planning']:
        if row['mean_regret_units'] is not None:
            assert row['mean_regret_units']>=-1e-10
    assert any(r['fn']>0 for r in result['security'] if r['scenario'] in ['signed_bias','signed_drift'] and r['mode']=='rules_if')
