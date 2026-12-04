"""SDP II Task 5: chronological, direct multi-horizon quantile benchmark.
An explicit --demo run uses synthetic data and is NOT research evidence.
"""
import argparse
import hashlib
import json
import math
import time
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_pinball_loss
import sklearn
from threadpoolctl import threadpool_limits
from sdp1_helpers import models as ORIGINAL_MODELS, LAGS, ROLL_WINDOWS, STD_WINDOWS

HORIZONS = (1, 6, 24)
QUANTILES = (0.1, 0.5, 0.9)
HOUR = pd.Timedelta(hours=1)


def load_hourly(path, timezone, convention):
    df = pd.read_csv(path)
    if not {'timestamp_hour', 'energy_kwh'} <= set(df):
        raise ValueError('Required columns: timestamp_hour, energy_kwh (hourly energy, not kW).')
    for c in ['site_id', 'station_id', 'source']:
        if c in df and df[c].nunique() > 1:
            raise ValueError(f'Multiple {c} values: prepare ONE explicitly defined series first.')
    idx = pd.DatetimeIndex(pd.to_datetime(df.timestamp_hour, errors='raise'))
    if idx.tz is None:
        idx = idx.tz_localize(timezone, ambiguous='raise', nonexistent='raise')
    idx = idx.tz_convert(timezone)
    if any((idx.minute != 0) | (idx.second != 0) | (idx.microsecond != 0)):
        raise ValueError('Timestamps must be aligned to full hours.')
    if convention == 'start':
        idx = idx + HOUR  # Internal timestamp is when the complete hour becomes observable.
    if idx.has_duplicates:
        raise ValueError('Duplicate instants: do not sum duplicates without verifying their meaning.')
    y = pd.to_numeric(df.energy_kwh, errors='raise').to_numpy(dtype=float)
    if np.isinf(y).any() or (y[np.isfinite(y)] < 0).any():
        raise ValueError('Energy must be nonnegative and finite, or missing.')
    raw = pd.Series(y, index=idx, name='energy_kwh').sort_index()
    if len(raw) < 2:
        raise ValueError('Insufficient data.')
    raw = raw.reindex(pd.date_range(raw.index.min(), raw.index.max(), freq='h'))
    # Only short gaps in PAST inputs are filled; missing targets are never filled/scored.
    filled = raw.ffill(limit=3)
    audit = {'input_rows': len(df), 'grid_hours': len(raw),
             'missing_hours': int(raw.isna().sum()), 'past_values_forward_filled': int((raw.isna() & filled.notna()).sum()),
             'timezone': timezone, 'input_timestamp_convention': convention,
             'internal_timestamp_convention': 'interval_end', 'units': 'kWh per completed hour',
             'warning': 'Hourly input only; upstream session allocation and meter completeness remain unverified.'}
    return raw, filled, audit


def features(history, origins, horizon):
    """All demand features are known at origin; calendar refers to target hour.
    For horizon 1, lag/rolling features match the supplied SDP I functions.
    """
    history = np.asarray(history)
    out = {f'lag_{lag}': history[:, -lag] for lag in LAGS}
    for w in ROLL_WINDOWS:
        h = history[:, -w:]
        out.update({f'roll_mean_{w}': h.mean(1), f'roll_min_{w}': h.min(1), f'roll_max_{w}': h.max(1)})
    for w in STD_WINDOWS:
        out[f'roll_std_{w}'] = history[:, -w:].std(1, ddof=1)
    out['diff_1'] = history[:, -1] - history[:, -2]
    out['diff_24'] = history[:, -1] - history[:, -24]
    target = origins + horizon * HOUR
    # Calendar describes the beginning of the forecast hour, after timestamp normalization.
    target = target - HOUR
    out.update(hour=target.hour, dayofweek=target.dayofweek, month=target.month,
               dayofyear=target.dayofyear, is_weekend=(target.dayofweek >= 5).astype(int))
    for label, vals, period in [('hour',target.hour,24),('dow',target.dayofweek,7),('doy',target.dayofyear,365)]:
        out[label+'_sin'] = np.sin(2*np.pi*vals/period)
        out[label+'_cos'] = np.cos(2*np.pi*vals/period)
    return pd.DataFrame(out, index=origins)


def prepare(raw, filled):
    if len(raw) < 168:
        raise ValueError('At least 168 hours are needed for weekly features.')
    history = np.lib.stride_tricks.sliding_window_view(filled.to_numpy(), 168).copy()
    origins = filled.index[167:]
    valid = np.isfinite(history).all(1) & raw.reindex(origins).notna().to_numpy()
    return origins[valid], history[valid]


def truth(raw, origins, h):
    return raw.reindex(origins + h * HOUR).to_numpy()


def error_metrics(y, pred):
    den = np.abs(y)+np.abs(pred)
    smape = np.divide(200*np.abs(y-pred), den, out=np.zeros_like(y), where=den>0)
    return {'MAE_kWh': float(np.abs(y-pred).mean()),
            'RMSE_kWh': float(np.sqrt(np.mean((y-pred)**2))), 'sMAPE_percent': float(smape.mean())}


def cqr_radius(y, q, alpha=0.2):
    scores = np.maximum(q[:,0]-y, y-q[:,2])
    k = math.ceil((len(scores)+1)*(1-alpha))
    if not len(scores) or k > len(scores):
        raise ValueError('Not enough observed calibration labels.')
    # Conservative widening-only CQR: never shrink the original interval.
    return float(max(0, np.sort(scores)[k-1]))


def make_quantile(backend, q, depth, iterations):
    if backend == 'xgboost':
        from xgboost import XGBRegressor
        return XGBRegressor(objective='reg:quantileerror', quantile_alpha=q,
                            tree_method='hist', n_estimators=iterations, max_depth=depth,
                            learning_rate=0.05, n_jobs=2, random_state=42)
    return HistGradientBoostingRegressor(loss='quantile', quantile=q, max_depth=depth,
             max_iter=iterations, learning_rate=0.05, early_stopping=False, random_state=42)


def fit_quantiles(backend, depth, iterations, X, y):
    return [make_quantile(backend,q,depth,iterations).fit(X,y) for q in QUANTILES]


def predict_quantiles(models, X):
    # Rearrangement handles quantile crossing; applied consistently before calibration.
    return np.sort(np.maximum(0, np.column_stack([m.predict(X) for m in models])), axis=1)


def baseline_predict(name, model, history, origins, max_h=24):
    h = history.copy()
    predictions = {}
    for step in range(1, max_h+1):
        if name == 'Naive_Last_Hour': p = h[:,-1]
        elif name == 'Seasonal_Naive_24h': p = h[:,-24]
        elif name == 'Rolling_Mean_24h': p = h[:,-24:].mean(1)
        else: p = np.maximum(0, model.predict(features(h,origins+(step-1)*HOUR,1)))
        predictions[step] = p.copy()
        h = np.column_stack([h[:,1:],p])
    return predictions


def demo_data(path):
    rng = np.random.default_rng(42)
    idx = pd.date_range('2025-01-01', periods=24*100, freq='h', tz='UTC')
    y = np.maximum(0, 15+12*np.sin(2*np.pi*(idx.hour.to_numpy()-7)/24)
                      + 7*(idx.dayofweek.to_numpy()<5)+rng.normal(0,3,len(idx)))
    y[1200:] *= 1.15
    pd.DataFrame({'timestamp_hour':idx, 'energy_kwh':y}).to_csv(path,index=False)


def run(args):
    out = Path(args.output); out.mkdir(parents=True,exist_ok=True)
    if args.demo:
        path = out/'SYNTHETIC_input.csv'; demo_data(path)
    else:
        if not args.input or not args.timezone or not args.timestamp_convention:
            raise ValueError('Real run requires --input, --timezone, and --timestamp-convention start|end.')
        path = Path(args.input)
    timezone = args.timezone or 'UTC'
    convention = args.timestamp_convention or 'end'
    raw, filled, audit = load_hourly(path,timezone,convention)
    origins, history = prepare(raw,filled)
    block = args.block_days*24
    last_origin = raw.index[-1] - 24*HOUR
    test_start = last_origin - (block-1)*HOUR
    cal_start = test_start-block*HOUR
    val_start = cal_start-block*HOUR
    cuts = {'validation_start':val_start,'calibration_start':cal_start,'test_start':test_start,'last_test_origin':last_origin}
    if (origins < val_start-24*HOUR).sum() < 168:
        raise ValueError('Too little training history after held-out blocks and 168-hour warm-up; supply more data.')
    backend = args.backend
    if backend == 'xgboost':
        import xgboost
        if int(xgboost.__version__.split('.')[0]) < 2:
            raise ValueError('Quantile objective requires XGBoost >=2.0.')
    audit.update(dataset_kind='SYNTHETIC_SOFTWARE_CHECK' if args.demo else args.data_kind,
                 sha256=hashlib.sha256(path.read_bytes()).hexdigest(), backend=backend,
                 sklearn_version=sklearn.__version__, numpy_version=np.__version__, pandas_version=pd.__version__,
                 split_boundaries={k:str(v) for k,v in cuts.items()},
                 smoke_mode=args.smoke, xgboost_version=__import__('xgboost').__version__ if backend=='xgboost' else None)
    print('DATA:',audit['dataset_kind'],'BACKEND:',backend,flush=True)
    # Exact SDP I model family/search definitions, with corrected causal preprocessing.
    base_names = ['Naive_Last_Hour','Seasonal_Naive_24h','Rolling_Mean_24h']
    candidates = dict(ORIGINAL_MODELS)
    if args.smoke:
        candidates = {k:v for k,v in candidates.items() if k in ['Ridge_a1','HGB_lr005_d6']}
    X1 = features(history,origins,1); y1 = truth(raw,origins,1)
    tr = (origins+HOUR < val_start) & np.isfinite(y1)
    va = (origins>=val_start) & (origins+HOUR<cal_start) & np.isfinite(y1)
    fit = (origins+HOUR<cal_start) & np.isfinite(y1)
    selection = []
    fitted_candidates = {}
    for name in base_names+list(candidates):
        est = None
        if name in candidates:
            est = clone(candidates[name])
            params = est.get_params()
            changes = {k:2 for k in params if k.endswith('n_jobs')}
            if args.smoke and 'model__max_iter' in params: changes['model__max_iter']=30
            est.set_params(**changes).fit(X1.loc[tr],y1[tr])
            fitted_candidates[name] = est
        p = baseline_predict(name,est,history[va],origins[va],1)[1]
        selection.append({'family':'SDP1_causal_reproduction','model':name,'horizon':1,**error_metrics(y1[va],p)})
    winner = min(selection,key=lambda r:(r['RMSE_kWh'],r['MAE_kWh']))['model']
    baseline = clone(fitted_candidates[winner]).fit(X1.loc[fit],y1[fit]) if winner in fitted_candidates else None
    # Shared origins and observed labels for a paired 1/6/24h comparison.
    test_mask = (origins>=test_start) & (origins<=last_origin)
    for h in HORIZONS: test_mask &= np.isfinite(truth(raw,origins,h))
    to = origins[test_mask]; th = history[test_mask]
    if len(to)<24: raise ValueError('Fewer than 24 complete common test origins.')
    base_preds = {name:baseline_predict(name,None,th,to) for name in base_names}
    base_preds['Seasonal_Naive_168h'] = {h:th[:,h-169] for h in HORIZONS}
    base_preds['SDP1_selected_recursive'] = baseline_predict(winner,baseline,th,to)
    records=[]; metrics=[]; latest=[]; calibration=[]
    iterations=30 if args.smoke else 200
    for horizon in HORIZONS:
        print('Fitting direct horizon',horizon,flush=True)
        X=features(history,origins,horizon); y=truth(raw,origins,horizon)
        train=(origins+horizon*HOUR<val_start)&np.isfinite(y)
        val=(origins>=val_start)&(origins+horizon*HOUR<cal_start)&np.isfinite(y)
        fit_mask=(origins+horizon*HOUR<cal_start)&np.isfinite(y)
        cal=(origins>=cal_start)&(origins+horizon*HOUR<test_start)&np.isfinite(y)
        for label,mask in [('train',train),('validation',val),('calibration',cal)]:
            if mask.sum()<24: raise ValueError(f'Insufficient {label} observations for {horizon}h.')
        options=[]
        for depth in ([3] if args.smoke else [3,6]):
            qs=fit_quantiles(backend,depth,iterations,X.loc[train],y[train])
            qv=predict_quantiles(qs,X.loc[val])
            loss=float(np.mean([mean_pinball_loss(y[val],qv[:,i],alpha=q) for i,q in enumerate(QUANTILES)]))
            options.append((loss,depth))
            selection.append({'family':'SDP2_direct_quantile','model':f'{backend}_depth{depth}',
                              'horizon':horizon,'mean_pinball_loss':loss})
        depth=min(options)[1]
        qs=fit_quantiles(backend,depth,iterations,X.loc[fit_mask],y[fit_mask])
        qc=predict_quantiles(qs,X.loc[cal]); radius=cqr_radius(y[cal],qc)
        qt=predict_quantiles(qs,X.loc[test_mask]); yt=y[test_mask]
        lo=np.maximum(0,qt[:,0]-radius); hi=qt[:,2]+radius
        calibration.append({'horizon':horizon,'radius_kWh':radius,'n_calibration':int(cal.sum()),
                            'last_fit_target':str((origins[fit_mask]+horizon*HOUR).max()),
                            'first_calibration_origin':str(origins[cal].min()),
                            'last_calibration_target':str((origins[cal]+horizon*HOUR).max()),
                            'first_test_origin':str(to.min())})
        for name,preds in base_preds.items():
            metrics.append({'model':name,'horizon':horizon,'n':len(yt),**error_metrics(yt,preds[horizon])})
        stats={'model':f'SDP2_direct_{backend}','horizon':horizon,'n':len(yt),**error_metrics(yt,qt[:,1]),
               'raw_coverage':float(((yt>=qt[:,0])&(yt<=qt[:,2])).mean()),
               'calibrated_coverage':float(((yt>=lo)&(yt<=hi)).mean()),
               'raw_width_kWh':float((qt[:,2]-qt[:,0]).mean()),
               'calibrated_width_kWh':float((hi-lo).mean()),
               'coverage_error':float(abs(((yt>=lo)&(yt<=hi)).mean()-0.8))}
        for j,q in enumerate(QUANTILES):
            stats[f'pinball_P{int(q*100)}']=float(mean_pinball_loss(yt,qt[:,j],alpha=q))
            stats[f'empirical_fraction_below_P{int(q*100)}']=float((yt<=qt[:,j]).mean())
        base_rmse=error_metrics(yt,base_preds['SDP1_selected_recursive'][horizon])['RMSE_kWh']
        stats['RMSE_improvement_vs_SDP1_percent']=100*(base_rmse-stats['RMSE_kWh'])/base_rmse if base_rmse else None
        metrics.append(stats)
        frame=pd.DataFrame({'origin':to,'target_hour_end':to+horizon*HOUR,'horizon':horizon,
                            'actual_kWh':yt,'P10_kWh':qt[:,0],'P50_kWh':qt[:,1],'P90_kWh':qt[:,2],
                            'lower80_kWh':lo,'upper80_kWh':hi})
        for name,preds in base_preds.items(): frame[name]=preds[horizon]
        records.append(frame)
        # Separate production fit: held-out test above stays unchanged. Recent observed
        # hours now form a fresh calibration block for the latest historical origin.
        prod_cut=raw.index[-1]-block*HOUR
        pf=(origins+horizon*HOUR<prod_cut)&np.isfinite(y)
        pc=(origins>=prod_cut)&(origins+horizon*HOUR<=raw.index[-1])&np.isfinite(y)
        pq=fit_quantiles(backend,depth,iterations,X.loc[pf],y[pf])
        pr=cqr_radius(y[pc],predict_quantiles(pq,X.loc[pc]))
        if origins[-1] != raw.index[-1]:
            raise ValueError('Latest hour/history is incomplete; refusing a stale latest forecast.')
        pred=predict_quantiles(pq,X.iloc[[-1]])[0]
        latest.append({'origin':str(origins[-1]),'target_hour_end':str(origins[-1]+horizon*HOUR),
                       'horizon':horizon,'P10_kWh':float(pred[0]),'P50_kWh':float(pred[1]),'P90_kWh':float(pred[2]),
                       'lower80_kWh':float(max(0,pred[0]-pr)),'upper80_kWh':float(pred[2]+pr),
                       'backend':backend,'data_kind':audit['dataset_kind'],
                       'calibration':'chronological widening-only CQR; empirical coverage must be checked',
                       'last_fit_target':str((origins[pf]+horizon*HOUR).max()),
                       'last_calibration_target':str((origins[pc]+horizon*HOUR).max())})
    audit.update(selected_sdp1_model=winner, common_test_origins=len(to),
                 note='SDP1 causal reproduction, not byte-for-byte historical results; original script preserved separately.')
    pd.DataFrame(selection).to_csv(out/'validation_selection.csv',index=False)
    pd.DataFrame(metrics).to_csv(out/'test_metrics.csv',index=False)
    pd.DataFrame(calibration).to_csv(out/'calibration_audit.csv',index=False)
    forecasts=pd.concat(records,ignore_index=True)
    forecasts.to_csv(out/'test_predictions.csv',index=False)
    pd.DataFrame(latest).to_csv(out/'latest_forecasts.csv',index=False)
    (out/'latest_forecasts.json').write_text(json.dumps(latest,indent=2))
    (out/'run_audit.json').write_text(json.dumps(audit,indent=2))
    fig,axes=plt.subplots(3,1,figsize=(12,10),constrained_layout=True)
    for ax,h in zip(axes,HORIZONS):
        f=forecasts[forecasts.horizon==h].tail(96)
        ax.plot(f.target_hour_end,f.actual_kWh,label=('Reconstructed reference' if args.data_kind=='SESSION_RECONSTRUCTION' else ('Simulated reference' if str(args.data_kind).startswith('SYNTHETIC') else 'Observed')),color='#172B4D',lw=1)
        ax.plot(f.target_hour_end,f.P50_kWh,label='SDP II P50',color='#007F7B',lw=1)
        ax.plot(f.target_hour_end,f.SDP1_selected_recursive,label='SDP I causal reproduction',color='#B96819',lw=1,alpha=.8)
        ax.fill_between(f.target_hour_end,f.lower80_kWh,f.upper80_kWh,color='#007F7B',alpha=.15,label='Calibrated 80% interval')
        ax.set_title(f'{h}-hour ahead | hourly energy, not cumulative {h}-hour demand')
        ax.set_ylabel('kWh');ax.legend(fontsize=8,loc='upper left');ax.tick_params(axis='x',labelsize=8)
    fig.suptitle(('SYNTHETIC SOFTWARE CHECK — NOT ACN RESULTS\n' if args.demo or str(args.data_kind).startswith('SYNTHETIC') else '')+('SESSION RECONSTRUCTION — RETROSPECTIVE ONLY\n' if not args.demo and args.data_kind=='SESSION_RECONSTRUCTION' else '')+'Task 5: rolling-origin comparison')
    fig.savefig(out/'comparison.png',dpi=150);plt.close(fig)
    print(pd.DataFrame(metrics)[['model','horizon','MAE_kWh','RMSE_kWh','sMAPE_percent']].to_string(index=False),flush=True)
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-kind',choices=['USER_SUPPLIED_HOURLY_DATA','SESSION_RECONSTRUCTION'],default='USER_SUPPLIED_HOURLY_DATA')
    parser.add_argument('--input');parser.add_argument('--output',default='task5_results')
    parser.add_argument('--timezone',help='Verified source timezone, e.g. America/Los_Angeles; do not guess.')
    parser.add_argument('--timestamp-convention',choices=['start','end'])
    parser.add_argument('--backend',choices=['xgboost','sklearn'],default='xgboost')
    parser.add_argument('--block-days',type=int,default=14)
    parser.add_argument('--demo',action='store_true');parser.add_argument('--smoke',action='store_true')
    parser.add_argument('--watch-seconds',type=int,default=0,help='Rerun/refit when the completed-hour CSV changes; batch updating, not incremental learning.')
    args=parser.parse_args()
    if args.block_days<2: parser.error('--block-days must be at least 2')
    if args.watch_seconds and (args.watch_seconds<5 or args.demo): parser.error('Watch requires real input and >=5 seconds.')
    try:
        with threadpool_limits(limits=2):
            run(args)
            if args.watch_seconds:
                previous=hashlib.sha256(Path(args.input).read_bytes()).hexdigest()
                while True:
                    time.sleep(args.watch_seconds)
                    current=hashlib.sha256(Path(args.input).read_bytes()).hexdigest()
                    if current!=previous:
                        run(args);previous=current
    except (ValueError,FileNotFoundError,ImportError) as exc:
        parser.exit(2,f'Cannot complete run: {exc}\n')

if __name__=='__main__': main()
