"""Controlled offline telemetry experiments; never attacks an external service."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import platform
import secrets
import statistics
import time

import numpy as np

from .anomaly import FrozenIsolationForest, features
from .core import SecurityEngine, sign_packet

UTC = timezone.utc
SCENARIOS = ['clean','benign_retry','fake_device','unsigned_tamper','replay',
             'stale_timestamp','future_timestamp','source_timestamp_reverse',
             'signed_negative','signed_spike','signed_bias','signed_drift']
SEMANTIC = {'signed_spike','signed_bias','signed_drift'}
IMPACT_SCENARIOS = {'clean','signed_negative'} | SEMANTIC
HORIZONS = (1,6,24)


def read_data(path):
    with Path(path).open(encoding='utf-8',newline='') as f:
        rows=list(csv.DictReader(f))
    for row in rows:
        row['energy_kwh']=float(row['energy_kwh'])
        row['reconstructed_zero']=bool(int(row['reconstructed_zero']))
    timestamps=[datetime.fromisoformat(r['measurement_timestamp_utc']) for r in rows]
    if any(b-a!=timedelta(hours=1) for a,b in zip(timestamps,timestamps[1:])):
        raise ValueError('Packaged input must be a verified complete single-site hourly series')
    return rows


def split_data(rows):
    a,b=int(len(rows)*0.6),int(len(rows)*0.8)
    return rows[:a],rows[a:b],rows[b:]


def episodes_for(n,seed,length=24):
    """Four separated seeded episodes, same schedule across paired scenarios."""
    rng=np.random.default_rng(seed)
    candidates=list(range(48,n-length-24))
    rng.shuffle(candidates)
    starts=[]
    for start in candidates:
        if all(abs(start-other)>=length+48 for other in starts):
            starts.append(start)
        if len(starts)==4:
            break
    if len(starts)!=4:
        raise ValueError('Test series too short for the declared episode design')
    return [{'episode_id':i+1,'start_index':s,'end_index':s+length-1,'length':length}
            for i,s in enumerate(sorted(starts))]


def episode_at(index,episodes):
    return next((e for e in episodes if e['start_index']<=index<=e['end_index']),None)


def make_packet(row,sequence,now,run_id):
    return {'schema_version':'1.0','device_id':'demo-logger','stream_id':'acn-replay',
            'message_id':f'{run_id}-{sequence:06d}','sequence':int(sequence),
            'sent_at_utc':now.isoformat(),'measurement_timestamp_utc':row['measurement_timestamp_utc'],
            'site_id':'CALTECH_2','source_dataset':'ACN','interval_seconds':3600,
            'energy_kwh':float(row['energy_kwh'])}


def mutate_packet(packet,scenario,episode,index,rng,now):
    """Mutations do not know detector scores. Signature handling is in replay_run."""
    packet=dict(packet)
    if scenario=='fake_device': packet['device_id']='unregistered-logger'
    elif scenario=='unsigned_tamper': packet['energy_kwh']+=80.0
    elif scenario=='stale_timestamp': packet['sent_at_utc']=(now-timedelta(seconds=601)).isoformat()
    elif scenario=='future_timestamp': packet['sent_at_utc']=(now+timedelta(seconds=121)).isoformat()
    elif scenario=='source_timestamp_reverse':
        stamp=datetime.fromisoformat(packet['measurement_timestamp_utc'])
        packet['measurement_timestamp_utc']=(stamp-timedelta(hours=48)).isoformat()
    elif scenario=='signed_negative': packet['energy_kwh']=-5.0
    elif scenario=='signed_spike': packet['energy_kwh']+=float(rng.uniform(70,140))
    elif scenario=='signed_bias': packet['energy_kwh']=packet['energy_kwh']*1.15+1.0
    elif scenario=='signed_drift':
        fraction=(index-episode['start_index']+1)/episode['length']
        packet['energy_kwh']=packet['energy_kwh']*(1+0.45*fraction)+2.0*fraction
    return packet


def safe_div(a,b):
    return float(a/b) if b else None


def classification_metrics(events):
    # Classifier definition is independent of ground truth: quarantine is an alert.
    tp=sum(e['malicious'] and e['status']=='quarantined' for e in events)
    fn=sum(e['malicious'] and e['status']!='quarantined' for e in events)
    fp=sum(not e['malicious'] and e['status']=='quarantined' for e in events)
    tn=sum(not e['malicious'] and e['status']!='quarantined' for e in events)
    timing=[e['processing_ms'] for e in events]
    malicious=[e for e in events if e['malicious']]
    return {'samples':len(events),'tp':int(tp),'fn':int(fn),'fp':int(fp),'tn':int(tn),
            'precision':safe_div(tp,tp+fp),'recall':safe_div(tp,tp+fn),
            'f1':safe_div(2*tp,2*tp+fp+fn),'false_positive_rate':safe_div(fp,fp+tn),
            'accepted':sum(e['status']=='accepted' for e in events),
            'quarantined':sum(e['status']=='quarantined' for e in events),
            'duplicate_suppressed':sum(e['status']=='duplicate' for e in events),
            'malicious_duplicate_suppressed':sum(e['status']=='duplicate' for e in malicious),
            'malicious_not_inserted_fraction':safe_div(sum(e['status']!='accepted' for e in malicious),len(malicious)),
            'processing_ms_median':float(np.median(timing)),
            'processing_ms_p95':float(np.quantile(timing,.95))}


def replay_run(warmup,test,scenario,seed,mode,detector):
    secret,token=secrets.token_hex(32),secrets.token_urlsafe(32)
    devices={'demo-logger':{'secret':secret,'api_token':token,'site_id':'CALTECH_2',
              'source_dataset':'ACN','stream_id':'acn-replay','data_origin':'external_replay',
              'max_energy_kwh':500.0}}
    engine=SecurityEngine(':memory:',devices,detector=detector if mode=='rules_if' else None)
    rng=np.random.default_rng(seed)
    run_id=hashlib.sha256(f'{scenario}:{seed}'.encode()).hexdigest()[:20]
    epochs=episodes_for(len(test),seed) if scenario not in ['clean','benign_retry'] else []
    raw_history={}; accepted_history={}; gates={}; events=[]; delay=[]
    now0=datetime(2026,9,16,12,0,0,tzinfo=UTC)
    previous_wire=None; capture_by_episode={}; onset={}; detected={}
    all_rows=warmup+test
    for idx,row in enumerate(all_rows):
        j=idx-len(warmup); now=now0+timedelta(seconds=idx)
        original=make_packet(row,idx+1,now,run_id)
        original_signature=sign_packet(original,secret)
        ep=episode_at(j,epochs) if j>=0 else None
        malicious=ep is not None
        wire=mutate_packet(original,scenario,ep,j,rng,now) if malicious else original
        signature=original_signature if malicious and scenario=='unsigned_tamper' else sign_packet(wire,secret)
        if malicious and scenario=='replay':
            if ep['episode_id'] not in capture_by_episode:
                capture_by_episode[ep['episode_id']]=previous_wire
            wire,signature=capture_by_episode[ep['episode_id']]
        started=time.perf_counter()
        if ep and ep['episode_id'] not in onset:
            onset[ep['episode_id']]=(started,j)
        answer=engine.ingest(wire,signature,token,now=now)
        finished=time.perf_counter()
        if ep and answer['status']=='quarantined' and ep['episode_id'] not in detected:
            detected[ep['episode_id']]={'source_intervals':j-ep['start_index'],
                'accelerated_wall_ms':(finished-onset[ep['episode_id']][0])*1000,
                'simulated_transmission_ms':(j-ep['start_index'])*1000+answer['processing_ms']}
        raw_history[j]=float(wire['energy_kwh'])
        if answer['status']=='accepted': accepted_history[j]=float(wire['energy_kwh'])
        if j>=0:
            gate=engine.gate('CALTECH_2',expected_latest=row['measurement_timestamp_utc'],required_hours=24)
            gates[j]=gate['status']=='ALLOW'
            events.append({'scenario':scenario,'seed':seed,'mode':mode,'test_index':j,
                'source_timestamp_utc':row['measurement_timestamp_utc'],
                'wire_measurement_timestamp_utc':wire['measurement_timestamp_utc'],
                'episode_id':ep['episode_id'] if ep else None,'malicious':malicious,'benign_retry':False,
                'truth_energy_kwh':row['energy_kwh'],'wire_energy_kwh':wire['energy_kwh'],
                'status':answer['status'],'reason_codes':'|'.join(answer['reason_codes']),
                'trust_score':answer['trust_score'],'anomaly_score':answer.get('anomaly_score'),
                'processing_ms':(finished-started)*1000,'core_processing_ms':answer['processing_ms'],
                'gate':gate['status']})
            if scenario=='benign_retry' and j%12==0:
                retry_started=time.perf_counter()
                retry=engine.ingest(wire,signature,token,now=now+timedelta(milliseconds=50))
                retry_finished=time.perf_counter()
                events.append({**events[-1],'benign_retry':True,'status':retry['status'],
                    'reason_codes':'|'.join(retry['reason_codes']),'trust_score':retry['trust_score'],
                    'anomaly_score':retry.get('anomaly_score'),'processing_ms':(retry_finished-retry_started)*1000,
                    'core_processing_ms':retry['processing_ms']})
        previous_wire=(wire,signature)
    for ep in epochs:
        value=detected.get(ep['episode_id'])
        delay.append({'scenario':scenario,'seed':seed,'mode':mode,**ep,
            'attack_start_source_timestamp':test[ep['start_index']]['measurement_timestamp_utc'],
            'detected':value is not None,'detection_delay_source_intervals':value['source_intervals'] if value else None,
            'detection_delay_accelerated_wall_ms':value['accelerated_wall_ms'] if value else None,
            'detection_delay_simulated_transmission_ms':value['simulated_transmission_ms'] if value else None})
    accepted_count=len(engine.accepted())
    if accepted_count!=len(accepted_history):
        raise AssertionError('Accepted table count differs from accepted stream slots')
    metrics={'scenario':scenario,'seed':seed,'mode':mode,**classification_metrics(events),
             'attack_episodes':len(epochs),'detected_episodes':len(detected),
             'missed_episodes':len(epochs)-len(detected),
             'gate_allow_hours':sum(gates.values()),'gate_coverage':safe_div(sum(gates.values()),len(test))}
    engine.close()
    return {'metrics':metrics,'events':events,'delays':delay,'raw':raw_history,
            'accepted':accepted_history,'gates':gates,'episodes':epochs}


def seasonal_prediction(history,origin,horizon):
    """24-hour seasonal naive; missing seasonal value uses last prior accepted value."""
    reference=origin+horizon-24
    if reference in history:
        return history[reference]
    available=[i for i in history if i<=reference]
    return history[max(available)] if available else None


def regression_stats(rows):
    valid=[r for r in rows if r['prediction_kwh'] is not None]
    errors=[r['prediction_kwh']-r['truth_kwh'] for r in valid]
    return {'forecasts':len(valid),'candidates':len(rows),'coverage':safe_div(len(valid),len(rows)),
            'mae_kwh':float(np.mean(np.abs(errors))) if errors else None,
            'rmse_kwh':float(np.sqrt(np.mean(np.square(errors)))) if errors else None}


def plan_cost(chargers,truth,usable_kw=4.9):
    unserved=sum(max(float(y)-chargers*usable_kw,0.0) for y in truth)
    return unserved,2.0*chargers+unserved


def evaluate_impacts(warmup,test,scenario,seed,rules,protected):
    truth={i:float(r['energy_kwh']) for i,r in enumerate(warmup+test,start=-len(warmup))}
    histories={'clean_reference':truth,'no_defense':rules['raw'],'rules_only':rules['accepted'],
               'rules_if':protected['accepted'],'rules_if_gate':protected['accepted']}
    # Every origin has all future horizons available; no policy gets different truth.
    origins=range(len(test)-24)
    forecasts=[]; planning=[]
    for origin in origins:
        allowed={mode:mode!='rules_if_gate' or protected['gates'][origin] for mode in histories}
        predictions={mode:[seasonal_prediction(hist,origin,h) if allowed[mode] else None
                           for h in range(1,25)] for mode,hist in histories.items()}
        future=[truth[origin+h] for h in range(1,25)]
        max_oracle=math.ceil(max(future)/4.9)
        oracle_cost=min(plan_cost(n,future)[1] for n in range(max_oracle+1))
        clean_chargers=math.ceil(max(predictions['clean_reference'])/4.9)
        common=all(all(x is not None for x in p) for p in predictions.values())
        for mode in histories:
            for h in HORIZONS:
                prediction=predictions[mode][h-1]
                forecasts.append({'scenario':scenario,'seed':seed,'mode':mode,'origin_index':origin,
                    'origin_timestamp_utc':test[origin]['measurement_timestamp_utc'],'horizon_hours':h,
                    'target_timestamp_utc':test[origin+h]['measurement_timestamp_utc'],
                    'truth_kwh':truth[origin+h],'prediction_kwh':prediction,'common_target':common})
            pred=predictions[mode]
            count=math.ceil(max(max(pred),0.0)/4.9) if all(v is not None for v in pred) else None
            unserved,cost=plan_cost(count,future) if count is not None else (None,None)
            planning.append({'scenario':scenario,'seed':seed,'mode':mode,'origin_index':origin,
                'origin_timestamp_utc':test[origin]['measurement_timestamp_utc'],'common_target':common,
                'chargers':count,'clean_reference_chargers':clean_chargers,
                'recommendation_changed':count!=clean_chargers if count is not None else None,
                'unserved_kwh_24h':unserved,'cost_units':cost,'oracle_cost_units':oracle_cost,
                'regret_units':cost-oracle_cost if cost is not None else None})
    forecast_summary=[];planning_summary=[]
    for mode in histories:
        for h in HORIZONS:
            selection=[r for r in forecasts if r['mode']==mode and r['horizon_hours']==h]
            common=[r for r in selection if r['common_target']]
            stats=regression_stats(selection);common_stats=regression_stats(common)
            forecast_summary.append({'scenario':scenario,'seed':seed,'mode':mode,'horizon_hours':h,
                **stats,'common_forecasts':common_stats['forecasts'],
                'common_mae_kwh':common_stats['mae_kwh'],'common_rmse_kwh':common_stats['rmse_kwh']})
        selection=[r for r in planning if r['mode']==mode]
        valid=[r for r in selection if r['chargers'] is not None]
        common=[r for r in valid if r['common_target']]
        row={'scenario':scenario,'seed':seed,'mode':mode,'candidates':len(selection),
             'recommendations':len(valid),'coverage':safe_div(len(valid),len(selection)),
             'recommendation_changes':sum(r['recommendation_changed'] for r in valid),
             'change_fraction':safe_div(sum(r['recommendation_changed'] for r in valid),len(valid)),
             'common_recommendations':len(common),
             'common_recommendation_changes':sum(r['recommendation_changed'] for r in common)}
        for key in ['chargers','unserved_kwh_24h','cost_units','regret_units']:
            row['mean_'+key]=float(np.mean([r[key] for r in valid])) if valid else None
            row['common_mean_'+key]=float(np.mean([r[key] for r in common])) if common else None
        planning_summary.append(row)
    return forecasts,planning,forecast_summary,planning_summary


def write_csv(path,rows,compressed=False):
    if not rows: return
    open_func=gzip.open if compressed else open
    with open_func(path,'wt',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader();writer.writerows(rows)


def seed_summary(metrics):
    output=[]
    for scenario in sorted(SEMANTIC):
        for mode in ['rules_only','rules_if']:
            selection=[r for r in metrics if r['scenario']==scenario and r['mode']==mode]
            row={'scenario':scenario,'mode':mode,'seed_runs':len(selection)}
            for key in ['recall','false_positive_rate','f1','gate_coverage','processing_ms_p95','new_alert_fraction']:
                values=[r[key] for r in selection if r[key] is not None]
                row[key+'_mean']=statistics.mean(values) if values else None
                row[key+'_std']=statistics.stdev(values) if len(values)>1 else None
                row[key+'_min']=min(values) if values else None
                row[key+'_max']=max(values) if values else None
            output.append(row)
    return output


def add_clean_counterfactual(metrics,events):
    """Show which attack alerts would already occur on the paired clean series."""
    baseline={(r['mode'],r['test_index']):r['status'] for r in events if r['scenario']=='clean'}
    grouped={}
    for row in events:
        if row['malicious']:
            grouped.setdefault((row['scenario'],row['seed'],row['mode']),[]).append(row)
    for row in metrics:
        malicious=grouped.get((row['scenario'],row['seed'],row['mode']),[])
        row['baseline_clean_alerts_on_attack_slots']=sum(baseline[(e['mode'],e['test_index'])]=='quarantined' for e in malicious)
        row['new_alerts_vs_clean_baseline']=sum(e['status']=='quarantined' and baseline[(e['mode'],e['test_index'])]!='quarantined' for e in malicious)
        row['baseline_alerts_suppressed_on_attack_slots']=sum(e['status']!='quarantined' and baseline[(e['mode'],e['test_index'])]=='quarantined' for e in malicious)
        row['new_alert_fraction']=safe_div(row['new_alerts_vs_clean_baseline'],len(malicious))


def render_figures(summary, directory):
    """Static evidence plots use the saved metrics, with variation and coverage visible."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    colors={'rules_only':'#1b6b78','rules_if':'#d55e00'}
    fig,axes=plt.subplots(1,2,figsize=(11.5,4.4),layout='constrained')
    scenarios=['signed_spike','signed_bias','signed_drift']
    for i,mode in enumerate(['rules_only','rules_if']):
        selection=[next(r for r in summary['seed_summary'] if r['scenario']==s and r['mode']==mode) for s in scenarios]
        x=np.arange(3)+(i-.5)*.32
        axes[0].bar(x,[r['recall_mean']*100 for r in selection],width=.3,
                    yerr=[r['recall_std']*100 for r in selection],capsize=4,color=colors[mode],label=mode)
    axes[0].set_xticks(range(3),['Spike','15% bias +1','Slow drift'])
    axes[0].set(ylabel='Alert recall (%)',ylim=(0,105),title='Signed false data: mean ± SD, 3 seeds')
    axes[0].legend(frameon=False)
    clean=next(r for r in summary['security'] if r['scenario']=='clean' and r['mode']=='rules_if')
    forecast=next(r for r in summary['forecast'] if r['scenario']=='clean' and r['mode']=='rules_if_gate' and r['horizon_hours']==24)
    axes[1].bar(['Clean false alerts','Clean forecast coverage'],
                [clean['false_positive_rate']*100,forecast['coverage']*100],color=['#b23b48','#1b6b78'])
    axes[1].set(ylabel='Percent',ylim=(0,105),title='Legitimate outliers also reduce availability')
    for axis in axes: axis.spines[['top','right']].set_visible(False)
    fig.savefig(directory/'security_and_coverage.png',dpi=180);plt.close(fig)
    fig,axes=plt.subplots(1,3,figsize=(13,4),layout='constrained')
    modes=['clean_reference','no_defense','rules_only','rules_if','rules_if_gate']
    labels=['Clean','Attacked','Rules','Rules + IF','With gate']
    for axis,scenario in zip(axes,scenarios):
        means=[];coverage=[]
        for mode in modes:
            selection=[r for r in summary['forecast'] if r['scenario']==scenario and r['mode']==mode and r['horizon_hours']==24]
            means.append(np.mean([r['common_mae_kwh'] for r in selection]))
            coverage.append(np.mean([r['coverage'] for r in selection]))
        axis.bar(range(5),means,color=['#8c969d','#af4652','#1b6b78','#d55e00','#524d8a'])
        axis.set_xticks(range(5),labels,rotation=40,ha='right')
        axis.set(title=scenario.replace('signed_','').title(),ylabel='Common-target 24h point MAE (kWh)')
        for x,y,c in zip(range(5),means,coverage): axis.text(x,y+.15,f'{c:.0%}',ha='center',fontsize=8)
        axis.spines[['top','right']].set_visible(False)
    fig.suptitle('Same-target comparison, mean of 3 seeded schedules; labels show full-policy coverage')
    fig.savefig(directory/'forecast_impact.png',dpi=180);plt.close(fig)
    fig,axes=plt.subplots(1,3,figsize=(13,4),layout='constrained')
    for axis,scenario in zip(axes,scenarios):
        means=[];coverage=[]
        for mode in modes:
            selection=[r for r in summary['planning'] if r['scenario']==scenario and r['mode']==mode]
            means.append(np.mean([r['common_mean_regret_units'] for r in selection]))
            coverage.append(np.mean([r['coverage'] for r in selection]))
        axis.bar(range(5),means,color=['#8c969d','#af4652','#1b6b78','#d55e00','#524d8a'])
        axis.set_xticks(range(5),labels,rotation=40,ha='right')
        axis.set(title=scenario.replace('signed_','').title(),ylabel='Common-target mean regret (cost units)')
        for x,y,c in zip(range(5),means,coverage): axis.text(x,y+.15,f'{c:.0%}',ha='center',fontsize=8)
        axis.spines[['top','right']].set_visible(False)
    fig.suptitle('Illustrative capacity surrogate, 3 seeded schedules; labels show recommendation coverage')
    fig.savefig(directory/'planning_impact.png',dpi=180);plt.close(fig)


def write_digest(summary,path):
    clean=next(r for r in summary['security'] if r['scenario']=='clean' and r['mode']=='rules_if')
    gate=next(r for r in summary['forecast'] if r['scenario']=='clean' and r['mode']=='rules_if_gate' and r['horizon_hours']==24)
    lines=['# Measured experiment results','',f"Generated: {summary['generated_utc']}",'',
        '**Finding: the protocol checks passed their controlled cases, but this frozen statistical detector is an unsuccessful security baseline. Its missed signed attacks and legitimate false alerts require redesign before a field deployment.**','',
        f"The fixed IF threshold caused {clean['fp']} false alerts among {clean['samples']} untouched held-out packets ({clean['false_positive_rate']:.2%}). Calibration FPR was {summary['model']['calibration_observed_fpr']:.2%}. This substantial temporal change is retained, without retuning.",'',
        f"On clean inputs, the 24-hour gate produced {gate['forecasts']} forecasts out of {gate['candidates']} candidates ({gate['coverage']:.2%} coverage). Legitimate anomalies therefore caused abstention.",'',
        '## Signed attack results','',
        'Means and sample standard deviations across three seeded schedules on one site; not confidence intervals. New-alert fraction excludes alerts that the same policy would already raise on the clean counterfactual.','',
        '| Scenario | Policy | Recall mean ± SD | F1 mean | New-alert fraction |','|---|---|---:|---:|---:|']
    for r in summary['seed_summary']:
        lines.append(f"| {r['scenario']} | {r['mode']} | {r['recall_mean']:.2%} ± {r['recall_std']:.2%} | {r['f1_mean']:.3f} | {r['new_alert_fraction_mean']:.2%} |")
    lines+=['','Standard recall, every confusion count, per-seed variation, missed episodes and duplicate suppression are saved in the CSV evidence. Exact malicious replay is duplicate-suppressed but remains a false negative for alert recall.','',
            '## Forecast impact','',
            '24-hour point MAE shown on common targets, averaged across three seeded schedules. Full-policy coverage is shown beside it; 1- and 6-hour results and full-policy MAE/RMSE are in forecast_metrics.csv.','',
            '| Scenario | Policy | Common MAE (kWh) | Full coverage |','|---|---|---:|---:|']
    for scenario in ['signed_spike','signed_bias','signed_drift']:
        for mode in ['clean_reference','no_defense','rules_only','rules_if','rules_if_gate']:
            selected=[r for r in summary['forecast'] if r['scenario']==scenario and r['mode']==mode and r['horizon_hours']==24]
            lines.append(f"| {scenario} | {mode} | {np.mean([r['common_mae_kwh'] for r in selected]):.3f} | {np.mean([r['coverage'] for r in selected]):.2%} |")
    lines+=['','The gated and ungated IF predictions match on common targets. Any difference in their full-policy error is a coverage/selection effect, not a better forecasting algorithm.','',
            '## Planning surrogate','',
            'Means per recommendation on common targets; 7 kW ×0.7 usable capacity per charger and arbitrary illustrative cost units. This is not the team optimizer or a purchasing recommendation.','',
            '| Scenario | Policy | Mean regret units | Mean unserved kWh/24h | Full coverage |','|---|---|---:|---:|---:|']
    for scenario in ['signed_spike','signed_bias','signed_drift']:
        for mode in ['clean_reference','no_defense','rules_only','rules_if','rules_if_gate']:
            selected=[r for r in summary['planning'] if r['scenario']==scenario and r['mode']==mode]
            lines.append(f"| {scenario} | {mode} | {np.mean([r['common_mean_regret_units'] for r in selected]):.3f} | {np.mean([r['common_mean_unserved_kwh_24h'] for r in selected]):.3f} | {np.mean([r['coverage'] for r in selected]):.2%} |")
    lines+=['','The positive bias/drift mutations slightly reduce mean surrogate regret in this run, although they worsen common-target forecast error. That reflects this baseline and chosen cost assumptions; an apparently cheaper recommendation does not establish measurement integrity. The unfavorable spike result and the accidental cost improvements are both retained.','',
            '## Processing time','',
        f"Clean rules-plus-IF median/p95 processing: {clean['processing_ms_median']:.3f}/{clean['processing_ms_p95']:.3f} ms per packet in this local run. These include uncached inference and in-memory transaction completion, exclude transport/network/disk, and depend on machine load.",'',
        'Consult docs/EXPERIMENTS.md for the exact causal baseline, time interpretation, attack definitions, abstention policy and limitations.']
    Path(path).write_text('\n'.join(lines)+'\n',encoding='utf-8')


def run_all(root,seeds=(11,29,47)):
    root=Path(root); results=root/'results'; results.mkdir(parents=True,exist_ok=True)
    data_path=root/'data'/'acn_hourly.csv'
    rows=read_data(data_path);train,calibration,test=split_data(rows)
    detector=FrozenIsolationForest.fit(train,calibration)
    detector.metadata.update({'test_start':test[0]['measurement_timestamp_utc'],
        'test_end':test[-1]['measurement_timestamp_utc'],'test_rows':len(test),
        'input_sha256':hashlib.sha256(data_path.read_bytes()).hexdigest()})
    detector.save(results/'model')
    scores=detector.model.score_samples(features(test))
    sensitivity=[{**r,'heldout_clean_fpr':float(np.mean(scores<r['threshold']))}
                 for r in detector.metadata['threshold_candidates']]
    write_csv(results/'threshold_sensitivity.csv',sensitivity)
    metrics=[];events=[];delays=[];forecast_summary=[];planning_summary=[]
    forecasts=[];planning=[];manifests=[]
    started=time.perf_counter()
    for scenario in SCENARIOS:
        for seed in seeds if scenario in SEMANTIC else seeds[:1]:
            print(f'Running {scenario}, seed {seed}',flush=True)
            runs={}
            for mode in ['rules_only','rules_if']:
                result=replay_run(calibration[-24:],test,scenario,seed,mode,detector)
                runs[mode]=result;metrics.append(result['metrics']);events.extend(result['events']);delays.extend(result['delays'])
            manifests.append({'scenario':scenario,'seed':seed,'episodes':runs['rules_only']['episodes']})
            if scenario in IMPACT_SCENARIOS:
                f,p,fs,ps=evaluate_impacts(calibration[-24:],test,scenario,seed,runs['rules_only'],runs['rules_if'])
                forecasts.extend(f);planning.extend(p);forecast_summary.extend(fs);planning_summary.extend(ps)
    add_clean_counterfactual(metrics,events)
    summary={'generated_utc':datetime.now(UTC).isoformat(),'elapsed_seconds':time.perf_counter()-started,
        'runtime':{'python':platform.python_version(),'platform':platform.platform(),'numpy':np.__version__},
        'data':{'rows':len(rows),'train':len(train),'calibration':len(calibration),'test':len(test),
                'source_sha256':hashlib.sha256(data_path.read_bytes()).hexdigest()},
        'configuration':{'seeds':list(seeds),'frozen_model_seed':17,'validation_tail':.01,
                         'episode_count':4,'episode_length_hours':24,'max_energy_kwh_rule':500.0,
                         'accelerated_transmission_seconds_per_source_hour':1,
                         'forecast_horizons':list(HORIZONS),'gate_required_hours':24,
                         'planning_charger_kw':7.0,'planning_usable_fraction':0.7,
                         'planning_cost_per_charger_24h':2.0,'planning_unserved_cost_per_kwh':1.0},
        'metric_policy':{'positive_class':'Malicious controlled injection; alert = quarantined for all labels.',
            'duplicates':'Duplicate suppression is separate from alert classification. Exact malicious replay has FN status if duplicate-suppressed; benign retry duplicates are TN. Both have no new accepted insertion.',
            'undefined_denominator':'null (not zero or one)',
            'timing':'Actual in-process SecurityEngine.ingest duration with uncached IF inference and in-memory SQLite. Excludes HTTP/TLS/network and disk persistence. Replays run accelerated without sleeping; source-hour, simulated transmission, and measured wall delays are separate.',
            'seed_variation':'Sample mean/std/min/max over three seeded schedules; not a confidence interval or independent-site validation.',
            'common_targets':'Per scenario+seed, same origin intersection across all five policies. Full-policy errors and coverage are also retained.'},
        'model':detector.metadata,'threshold_sensitivity':sensitivity,'security':metrics,
        'seed_summary':seed_summary(metrics),'forecast':forecast_summary,'planning':planning_summary}
    (results/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    (results/'attack_manifest.json').write_text(json.dumps(manifests,indent=2)+'\n',encoding='utf-8')
    for name,items in [('security_metrics',metrics),('security_seed_summary',summary['seed_summary']),
                       ('episode_detection_delays',delays),('forecast_metrics',forecast_summary),('planning_metrics',planning_summary)]:
        write_csv(results/(name+'.csv'),items)
    write_csv(results/'packet_events.csv.gz',events,True)
    write_csv(results/'forecast_predictions.csv.gz',forecasts,True)
    write_csv(results/'planning_decisions.csv.gz',planning,True)
    write_digest(summary,results/'RESULTS.md')
    render_figures(summary,results/'figures')
    print(json.dumps({'completed':True,'elapsed_seconds':summary['elapsed_seconds'],'packet_events':len(events)},indent=2),flush=True)
    return summary
