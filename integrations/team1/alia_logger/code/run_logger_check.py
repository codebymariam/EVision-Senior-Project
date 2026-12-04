"""Reproducible SYNTHETIC software integration test, not KU accuracy validation.
Run: python code/run_logger_check.py --output new_results_directory
Uses Alia's unchanged generator functions with an explicit clock contract.
"""
import argparse
import csv
import importlib.util
import json
import math
import os
from pathlib import Path
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo
import pandas as pd
from threadpoolctl import threadpool_limits
import hybrid

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('alia_simulator', ROOT/'source/live_logger_simulator.py')
alia = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alia)
HOUR = timedelta(hours=1)

def generate(start, now, peak=9.5, profile_timezone='Asia/Dubai'):
    """Generate completed-hour records from a fixed starting interval end.

    Recomputes the deterministic drift from the SAME start on every invocation.
    End labels and seed calculations use aware times. Shape uses interval-start
    local time. This explicitly changes the original script's ambiguous clock.
    This is a batch/replay adapter, not a persistent concurrent live service.
    """
    if start.tzinfo is None or now.tzinfo is None:
        raise ValueError('Both clocks require explicit UTC offsets.')
    start = start.astimezone(timezone.utc)
    stop = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    if start != start.replace(minute=0,second=0,microsecond=0) or start > stop:
        raise ValueError('Start must be an hourly boundary no later than now.')
    if not math.isfinite(peak) or peak <= 0:
        raise ValueError('Peak scale must be finite and positive; it is not a capacity limit.')
    zone = ZoneInfo(profile_timezone)
    cursor, drift, records = start, 0.0, []
    while cursor <= stop:
        profile_hour = (cursor-HOUR).astimezone(zone)
        drift = alia.next_drift(drift, profile_hour)
        value = alia.generate_reading(profile_hour, drift, peak)
        records.append({'timestamp_hour':cursor.isoformat(), 'energy_kwh':round(value,2)})
        cursor += HOUR
    return records

def write_csv(path, rows):
    with Path(path).open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['timestamp_hour','energy_kwh'])
        writer.writeheader();writer.writerows(rows)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True)
    args=p.parse_args()
    out=Path(args.output).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError('Use a new/empty output folder to preserve prior evidence.')
    out.mkdir(parents=True,exist_ok=True)
    checks={}
    # Execute original healthy serial restart behavior under a controlled clock.
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return cls(2026,9,28,8,tzinfo=timezone.utc).astimezone(tz) if tz else cls(2026,9,28,8)
    with patch.object(alia,'datetime',Clock):
        csv_path=str(out/'original_48h.csv'); state_path=str(out/'original_state.json')
        assert alia.catch_up(csv_path,state_path)==48
        assert alia.catch_up(csv_path,state_path)==0
    checks['original_serial_restart_without_duplicates']=True
    # Demonstrate the original naive-clock seed problem, restoring host TZ.
    previous=os.environ.get('TZ')
    seeds={}
    try:
        for tz in ['UTC','Asia/Dubai']:
            os.environ['TZ']=tz; time.tzset()
            seeds[tz]=alia._hour_seed(datetime(2026,9,28,8))
    finally:
        if previous is None: os.environ.pop('TZ',None)
        else: os.environ['TZ']=previous
        time.tzset()
    assert seeds['UTC'] != seeds['Asia/Dubai']
    checks['original_naive_seed_host_timezone_difference_confirmed']=seeds
    start=datetime(2026,6,20,9,tzinfo=timezone.utc)
    now=datetime(2026,9,28,8,37,tzinfo=timezone.utc)
    first=generate(start,now)
    advanced=generate(start,now+2*HOUR)
    assert len(first)==2400 and len(advanced)==2402 and advanced[:2400]==first
    assert generate(start,now)==first
    assert datetime.fromisoformat(first[-1]['timestamp_hour']) <= now
    checks['fixed_start_replay_and_two_hour_extension_preserve_history']=True
    # Aware adapter output must remain identical when host timezone changes.
    try:
        os.environ['TZ']='Asia/Dubai'; time.tzset()
        assert generate(start,now)==first
    finally:
        if previous is None: os.environ.pop('TZ',None)
        else: os.environ['TZ']=previous
        time.tzset()
    checks['adapter_host_timezone_independence']=True
    for bad in [-1,float('nan'),float('inf')]:
        try: generate(start,now,bad)
        except ValueError: pass
        else: raise AssertionError('Invalid peak scale accepted')
    checks['invalid_peak_scales_rejected']=True
    feed=out/'SYNTHETIC_completed_hours.csv';write_csv(feed,advanced)
    ref,_=hybrid.read_data(feed,'Asia/Dubai','end')
    assert len(ref)==2402 and ref.notna().all() and (ref>=0).all()
    # Test rule-based rejection/quarantine on separate injected fixtures.
    dirty=[dict(r) for r in advanced];dirty[200]['energy_kwh']=-1
    badpath=out/'INJECTED_negative_test.csv';write_csv(badpath,dirty)
    badref,_=hybrid.read_data(badpath,'Asia/Dubai','end')
    assert pd.isna(badref.iloc[200])
    checks['injected_negative_excluded_from_reference']=True
    write_csv(out/'INJECTED_duplicate_test.csv',advanced+[advanced[-1]])
    try: hybrid.read_data(out/'INJECTED_duplicate_test.csv','Asia/Dubai','end')
    except ValueError: pass
    else: raise AssertionError('Duplicate accepted')
    checks['injected_duplicate_rejected']=True
    runargs=SimpleNamespace(input=str(feed),timezone='Asia/Dubai',timestamp_convention='end',
        data_kind='SYNTHETIC_LOGGER_SOFTWARE_CHECK',capacity_kw=None,output=str(out/'benchmark'),
        block_days=14,demo=False,smoke=True)
    with threadpool_limits(limits=2): hybrid.run(runargs)
    # Correct inherited generic run-status wording for this synthetic-only run.
    auditpath=out/'benchmark/hybrid_audit.json'; audit=json.loads(auditpath.read_text())
    audit['status']='Synthetic software integration test only; reduced smoke-mode model search'
    audit['limitations'].append('Alia synthetic profile; not independent observed demand or fault-labelled data.')
    auditpath.write_text(json.dumps(audit,indent=2))
    control=pd.read_csv(out/'benchmark/rules_only/test_predictions.csv')
    flag=pd.read_csv(out/'benchmark/hybrid_flag_only/test_predictions.csv')
    pd.testing.assert_frame_equal(control,flag)
    checks['flag_only_preserves_control_predictions']=True
    latest=pd.read_csv(out/'benchmark/hybrid_flag_only/latest_forecasts.csv')
    assert set(latest.horizon)=={1,6,24}
    assert (pd.to_datetime(latest.target_hour_end,utc=True)>pd.to_datetime(advanced[-1]['timestamp_hour'],utc=True)).all()
    checks['future_targets_for_all_three_horizons']=True
    contract={'data_kind':'SYNTHETIC_LOGGER_SOFTWARE_CHECK','contributor':'Alia: unchanged source generator',
        'adapter':'Explicit completed-hour contract and fixed-start replay; no source file edits',
        'timestamp_convention':'interval_end','timestamp_timezone':'UTC explicit offset',
        'profile_and_forecast_timezone':'Asia/Dubai; chosen simulation setting, not verified Norway clock',
        'units':'kWh per completed hour','starting_interval_end':start.isoformat(),
        'as_of':(now+2*HOUR).isoformat(),'initial_rows':2400,'final_rows':2402,
        'availability':'assumed instantaneous at interval end','initial_drift':0,
        'peak_scale_kwh':9.5,'peak_is_capacity':False,'model_mode':'smoke: 30 boosting iterations, reduced candidate set',
        'validation_calibration_test_days_each':14,
        'limits':['No real KU demand accuracy claim','No verified fault precision/recall',
                  'No continuous service, automatic retraining or dashboard connection',
                  'No Monitor/Invest decision validated by this test']}
    (out/'feed_contract.json').write_text(json.dumps(contract,indent=2))
    (out/'checks.json').write_text(json.dumps(checks,indent=2))
    print(json.dumps({'checks':len(checks),'hours':len(advanced),'status':'PASS'}))

if __name__=='__main__': main()
