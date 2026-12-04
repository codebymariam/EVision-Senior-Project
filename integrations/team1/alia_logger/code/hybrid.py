"""Audited hybrid EV benchmark. No Alia-data results are claimed by this code.

Isolation Forest is fitted once on the early training period. Its decisions are
used ONLY for model inputs, never to replace the reference used for scoring.
"""
import argparse
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from threadpoolctl import threadpool_limits
import task5_forecast as core


def read_data(path, timezone, convention, capacity_kw=None):
    """Accept one hourly series; preserve every source value in the audit.

    Capacity is optional VERIFIED aggregate capacity for this exact series.
    kW * one hour is the hourly kWh upper bound. No capacity is inferred.
    """
    frame = pd.read_csv(path)
    if not {'timestamp_hour', 'energy_kwh'} <= set(frame):
        raise ValueError('Need timestamp_hour and energy_kwh. Map source columns explicitly first.')
    for col in ('site_id', 'station_id', 'source'):
        if col in frame and (frame[col].isna().any() or frame[col].nunique() != 1):
            raise ValueError(f'{col} must identify one complete, explicitly aggregated series.')
    # Parse each timestamp before constructing the index: offset-aware mixed DST
    # offsets are normal, but a mixture of naive and aware timestamps is ambiguous.
    stamps = [pd.Timestamp(x) for x in frame.timestamp_hour]
    if any(pd.isna(t) for t in stamps):
        raise ValueError('Missing timestamp: cannot align this record safely.')
    aware = [t.tzinfo is not None for t in stamps]
    if any(aware) and not all(aware):
        raise ValueError('Do not mix timezone-aware and naive timestamps.')
    idx = (pd.DatetimeIndex(pd.to_datetime(stamps, utc=True)).tz_convert(timezone)
           if all(aware) else pd.DatetimeIndex(stamps).tz_localize(
               timezone, ambiguous='raise', nonexistent='raise'))
    if len(idx) < 2 or any((idx.minute != 0) | (idx.second != 0) | (idx.microsecond != 0) | (idx.nanosecond != 0)):
        raise ValueError('Need at least two full-hour timestamps.')
    if convention == 'start':
        idx += core.HOUR
    if idx.has_duplicates:
        raise ValueError('Duplicate timestamps: resolve provenance; do not silently sum or delete.')
    if capacity_kw is not None and (not np.isfinite(capacity_kw) or capacity_kw <= 0):
        raise ValueError('Verified capacity must be finite and positive.')
    numeric = pd.to_numeric(frame.energy_kwh, errors='coerce').to_numpy(float)
    reason = np.full(len(frame), '', dtype=object)
    reason[np.isnan(numeric)] = 'missing_or_nonnumeric'
    reason[np.isinf(numeric)] = 'nonfinite_energy'
    reason[numeric < 0] = 'negative_delivered_energy'
    if capacity_kw is not None:
        reason[numeric > capacity_kw] = 'above_verified_hourly_capacity'
    audit = pd.DataFrame({'source_csv_row':np.arange(len(frame))+2,
                          'original_value':frame.energy_kwh.to_numpy(),
                          'numeric_value':numeric, 'rule_reason':reason}, index=idx).sort_index()
    grid = pd.date_range(idx.min(), idx.max(), freq='h')
    audit = audit.reindex(grid)
    audit.loc[audit.source_csv_row.isna(), 'rule_reason'] = 'missing_timestamp_row'
    valid = audit.rule_reason.eq('')
    reference = audit.numeric_value.where(valid).rename('energy_kwh')
    audit['reference_kwh'] = reference
    audit['suggestion'] = audit.rule_reason.map({
        '':'', 'missing_or_nonnumeric':'Check export, units and sensor record.',
        'nonfinite_energy':'Check calculation overflow or sensor/export error.',
        'negative_delivered_energy':'Check meter reset, sign convention or bidirectional charging; this target is nonnegative delivered energy.',
        'above_verified_hourly_capacity':'Check units, aggregation scope and verified capacity.',
        'missing_timestamp_row':'Check logger uptime; missing is not zero.'})
    return reference, audit


def detector_features(s):
    """Current completed reading and strictly earlier context; no backward fill."""
    prior = s.shift(1)
    out = pd.DataFrame(index=s.index)
    out['current'] = s
    out['lag1'] = prior
    out['lag24'] = s.shift(24)
    out['lag168'] = s.shift(168)
    out['prior_median24'] = prior.rolling(24, min_periods=24).median()
    out['change1'] = s - prior
    out['change24'] = s - s.shift(24)
    out['hour_sin'] = np.sin(2*np.pi*(s.index-core.HOUR).hour/24)
    out['hour_cos'] = np.cos(2*np.pi*(s.index-core.HOUR).hour/24)
    out['weekend'] = ((s.index-core.HOUR).dayofweek >= 5).astype(int)
    return out


def fit_detector(reference, cutoff, rate):
    if not 0 < rate <= .5:
        raise ValueError('Anomaly fraction must lie in (0, 0.5].')
    X = detector_features(reference)
    eligible = np.isfinite(X).all(axis=1)
    train = eligible & (X.index < cutoff)
    if train.sum() < 168:
        raise ValueError('Too few early training rows for Isolation Forest.')
    model = IsolationForest(n_estimators=200, contamination=rate, random_state=42, n_jobs=2)
    model.fit(X.loc[train])
    score = pd.Series(np.nan, index=X.index)
    score.loc[eligible] = model.decision_function(X.loc[eligible])
    flags = score.lt(0)
    return flags, score, {'training_rows':int(train.sum()),
        'last_detector_fit_timestamp':str(X.index[train].max()),
        'exclusive_fit_cutoff':str(cutoff), 'contamination':rate,
        'threshold_offset':float(model.offset_),
        'unscored_rows':int((~eligible).sum()),
        'note':'Training-period flags are in-sample; held-out flags use a frozen early-trained detector.'}


def apply_policy(reference, flags, replace):
    """Experimental replacement is a causal estimate, never an accepted correction.

    The median is computed from original valid prior readings (including prior
    plausible anomalies). It never uses the flagged reading or a future value.
    """
    values = reference.copy()
    estimate = reference.shift(1).rolling(24, min_periods=6).median()
    changed = flags & estimate.notna() & replace
    values.loc[changed] = estimate.loc[changed]
    # At most three consecutive missing/invalid hours can be estimated from past
    # inputs. Longer gaps remain missing; never fill evaluation targets.
    filled = values.ffill(limit=3)
    return filled, changed, (values.isna() & filled.notna())


def run(args):
    out = Path(args.output)
    if out.exists() and any(out.iterdir()):
        raise ValueError('Output directory must be new or empty; preserve earlier runs.')
    out.mkdir(parents=True, exist_ok=True)
    if args.demo:
        path = out/'SYNTHETIC_input.csv'
        core.demo_data(path)
        timezone, convention, kind = 'UTC', 'end', 'SYNTHETIC_SOFTWARE_CHECK'
    else:
        if not args.input or not args.timezone or not args.timestamp_convention or not args.data_kind:
            raise ValueError('Real run needs input, verified timezone, start/end convention and explicit data-kind.')
        path = Path(args.input)
        timezone, convention, kind = args.timezone, args.timestamp_convention, args.data_kind
    reference, rules = read_data(path, timezone, convention, args.capacity_kw)
    block = args.block_days*24
    last_origin = reference.index[-1]-24*core.HOUR
    test_start = last_origin-(block-1)*core.HOUR
    val_start = test_start-2*block*core.HOUR
    # The detector cannot use validation, calibration or test values for fitting.
    cutoff = val_start-24*core.HOUR
    policies = [('rules_only',None,False),('hybrid_flag_only',.01,False),
                ('hybrid_replace_1pct',.01,True),('hybrid_replace_5pct',.05,True)]
    all_metrics = []
    detector_audits = {}
    original_loader = core.load_hourly
    original_demo = core.demo_data
    paired = None
    for name,rate,replace in policies:
        flags = pd.Series(False,index=reference.index)
        scores = pd.Series(np.nan,index=reference.index)
        if rate is not None:
            flags,scores,detector_audits[name] = fit_detector(reference,cutoff,rate)
        inputs,changed,gapfilled = apply_policy(reference, flags, replace)
        audit = rules.copy()
        audit['anomaly_score'] = scores
        audit['suspected_anomaly'] = flags
        audit['experimental_replacement'] = changed
        audit['past_gap_estimate'] = gapfilled
        audit['model_input_kwh'] = inputs
        audit.loc[flags,'suggestion'] = 'Unusual historical pattern: check event/EV growth, meter and units; not proof of error.'
        folder = out/name; folder.mkdir()
        audit.to_csv(folder/'data_quality_audit.csv',index_label='hour_end')
        meta={'input_rows':len(rules),'grid_hours':len(reference),'timezone':timezone,
              'input_timestamp_convention':convention,'internal_timestamp_convention':'interval_end',
              'units':'kWh per completed hour','policy':name,
              'invalid_or_missing_reference_hours':int(reference.isna().sum()),
              'suspected_anomalies':int(flags.sum()),'experimental_replacements':int(changed.sum()),
              'warning':'Reference unchanged across policies; anomaly flags are not confirmed errors.'}
        # Adapter injects distinct reference and input series into the reviewed
        # benchmark, without changing its models, split rules or scoring labels.
        core.load_hourly = lambda *unused: (reference.copy(),inputs.copy(),meta.copy())
        # Demo generator is deterministic; benchmark labels all synthetic outputs.
        run_args = SimpleNamespace(input=str(path),output=str(folder),timezone=timezone,
            timestamp_convention=convention,backend='sklearn',block_days=args.block_days,
            demo=args.demo,smoke=args.smoke,data_kind=kind)
        try:
            core.run(run_args)
        finally:
            core.load_hourly = original_loader
            core.demo_data = original_demo
        preds = pd.read_csv(folder/'test_predictions.csv')
        keys = preds[['origin','target_hour_end','horizon','actual_kWh']]
        if paired is None: paired = keys
        else: pd.testing.assert_frame_equal(paired,keys)
        metrics = pd.read_csv(folder/'test_metrics.csv');metrics.insert(0,'policy',name)
        all_metrics.append(metrics)
    combined = pd.concat(all_metrics,ignore_index=True)
    combined.to_csv(out/'all_policy_metrics.csv',index=False)
    (out/'hybrid_audit.json').write_text(json.dumps({'data_kind':kind,
        'input_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
        'detectors':detector_audits,'paired_test_rows':len(paired),
        'all_policies_share_test_labels':True,
        'status':'Software validation only' if args.demo else 'Experimental evaluation',
        'selection_warning':'Policies fixed in advance. Do not choose the best test policy and claim an unbiased final result.',
        'limitations':['No verified anomaly labels: no real error-detection accuracy claim.',
        'Flag-only and rules-only forecasts should be identical; detection alone does not change forecasts.',
        'Plausible flagged target readings remain in training, calibration and scoring.',
        'Replacement is sensitivity analysis, not automatic deletion or verified correction.',
        'Missing/invalid target values excluded; inspect scored fraction and audit.',
        'Conformal coverage is empirical, not guaranteed for dependent drifting data.',
        'Historical benchmark only; no live stream or online adaptation implemented.']},indent=2))
    print('Finished:',out,flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input');p.add_argument('--timezone')
    p.add_argument('--timestamp-convention',choices=['start','end'])
    p.add_argument('--data-kind',choices=['MEASURED_HOURLY','TEAM_SCENARIO','SESSION_RECONSTRUCTION'],default=None)
    p.add_argument('--capacity-kw',type=float,help='Only verified aggregate input-series capacity.')
    p.add_argument('--output',required=True);p.add_argument('--block-days',type=int,default=14)
    p.add_argument('--demo',action='store_true');p.add_argument('--smoke',action='store_true')
    args=p.parse_args()
    if args.block_days<2:p.error('block-days must be >=2')
    with threadpool_limits(limits=2):run(args)
if __name__=='__main__':main()
