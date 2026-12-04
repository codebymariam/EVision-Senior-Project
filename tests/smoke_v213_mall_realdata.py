"""Standalone real China dataset smoke with temporary SQLite databases (run as a script)."""
from pathlib import Path
import tempfile, shutil, json
from sqlalchemy import create_engine
from app.platform import store, importer, providers, operations as O, services as S, config_store as C

root=Path(tempfile.mkdtemp(prefix='evision-v213-'))
try:
    for ws in ('MALL','PLATFORM'):
        store.use_engine(ws,create_engine(f'sqlite:///{root/ws}.sqlite',connect_args={'check_same_thread':False}))
    store.ensure_platform_schema()
    imp=importer.import_workspace('MALL')
    assert imp['stored_sessions']==56605,imp
    C.ensure_default_tariff('MALL')
    ts=C.list_tariffs('MALL')
    assert ts['active']['mode']=='IMPORTED_TOU', ts
    assert ts['active']['currency']=='CNY'
    assert len(ts['active']['definition']['periods'])==7
    print('TARIFF',ts['active']['mode'],ts['note'])
    insights=S.insights('MALL')
    assert len(insights['hourly_arrivals'])==24
    assert len(insights['duration_distribution'])==6
    assert len(insights['posts'])==8
    print('INSIGHTS',len(insights['daily_energy']),insights['posts'][0])
    detail=S.charger_detail('MALL','21')
    assert detail['available'] and len(detail['daily'])>0 and len(detail['recent_sessions'])>0
    assert detail['sessions']>0
    print('CHARGER',detail['charger_id'],detail['sessions'],'daily:',len(detail['daily']))
    try:
        S.charger_detail('MALL','53')
    except LookupError:
        print('TENANT_GUARD PASS')
    else:
        raise AssertionError('cross-post detail was not denied')
    h=S.forecast_view('MALL','historical')
    assert h['available']
    revisions=S.forecast_revision_history('MALL')
    assert all(x['context'] in ('CURRENT','REPLAY','SIMULATION') for x in revisions['rows'])
    print('FORECAST REVISIONS',len(revisions['rows']))
    assert S.infrastructure_scenario_history('MALL')['runs']==[]
    plan=S.infrastructure_scenario('MALL',{'seed':7,'days':1,'extra_posts':2,'demand_multiplier':1.0,
        'assumed_hardware_cost_per_post':5000,'assumed_installation_cost_per_post':3000,
        'assumed_annual_opex_per_post':400},'unit-test')
    assert plan['financial_assumptions']['incremental_upfront_cost']==16000
    assert plan['financial_assumptions']['incremental_annual_opex']==800
    assert len(S.infrastructure_scenario_history('MALL')['runs'])==2
    print('PLANNER',plan['financial_assumptions']['incremental_upfront_cost'])
    print('V213_SMOKE_OK')
finally:
    store.reset_engines(); providers.clear_cache(); O.clear_profiles()
    shutil.rmtree(root,ignore_errors=True)
