"""Independently recompute metrics and inspect chronological boundaries."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
root=Path(sys.argv[1])
count=0
for folder in sorted((root/'benchmark').iterdir()):
    if not folder.is_dir(): continue
    f=pd.read_csv(folder/'test_predictions.csv');m=pd.read_csv(folder/'test_metrics.csv')
    for h,g in f.groupby('horizon'):
        y=g.actual_kWh.to_numpy();p=g.P50_kWh.to_numpy()
        denom=np.abs(y)+np.abs(p)
        smape=200*np.divide(np.abs(y-p),denom,out=np.zeros_like(y),where=denom!=0).mean()
        expected={'MAE_kWh':np.abs(y-p).mean(),'RMSE_kWh':np.sqrt(((y-p)**2).mean()),
                  'sMAPE_percent':smape,'calibrated_coverage':((y>=g.lower80_kWh)&(y<=g.upper80_kWh)).mean(),
                  'calibrated_width_kWh':(g.upper80_kWh-g.lower80_kWh).mean()}
        row=m[(m.horizon==h)&(m.model=='SDP2_direct_sklearn')].iloc[0]
        for key,val in expected.items(): assert np.isclose(row[key],val,rtol=1e-10,atol=1e-10),(key,val,row[key])
        assert (g.lower80_kWh<=g.upper80_kWh).all()
        count+=1
    cal=pd.read_csv(folder/'calibration_audit.csv')
    assert (pd.to_datetime(cal.last_fit_target,utc=True)<pd.to_datetime(cal.first_calibration_origin,utc=True)).all()
    assert (pd.to_datetime(cal.last_calibration_target,utc=True)<pd.to_datetime(cal.first_test_origin,utc=True)).all()
    latest=pd.read_csv(folder/'latest_forecasts.csv')
    assert (pd.to_datetime(latest.last_calibration_target,utc=True)<=pd.to_datetime(latest.origin,utc=True)).all()
    assert latest.data_kind.str.startswith('SYNTHETIC').all()
    # Regenerate inherited plots with explicit synthetic reference labels.
    fig,axes=plt.subplots(3,1,figsize=(11,8),constrained_layout=True)
    for ax,(h,g) in zip(axes,f.groupby('horizon')):
        g=g.tail(72);x=np.arange(len(g))
        ax.plot(x,g.actual_kWh,label='Simulated reference',color='#273850')
        ax.plot(x,g.P50_kWh,label='Hybrid P50',color='#007f7b')
        ax.fill_between(x,g.lower80_kWh,g.upper80_kWh,alpha=.2,color='#007f7b',label='80% interval')
        ax.set_title(f'{h}-hour ahead: individual hourly energy');ax.set_ylabel('kWh');ax.legend(fontsize=8)
    axes[-1].set_xlabel('Last 72 test origins')
    fig.suptitle('SYNTHETIC LOGGER - reduced software test, NOT KU accuracy')
    fig.savefig(folder/'comparison.png',dpi=120);plt.close(fig)
(root/'independent_verification.json').write_text(json.dumps({'status':'PASS','policy_horizon_groups':count,
    'checks':'MAE, RMSE, sMAPE, interval coverage/width, interval order, calibration timing, latest-target availability, synthetic labels'},indent=2))
print('Independent verification passed:',count,'policy/horizon groups')
