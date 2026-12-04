from datetime import datetime
from copy import deepcopy
from types import SimpleNamespace
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from app.platform import time_machine as TM, time_machine_service as svc, store
from app.platform.providers import Period
from app.platform.api import build_router


def periods():
    return [Period(TM.step(datetime(2020,1,1),'MONTH',i),TM.step(datetime(2020,1,1),'MONTH',i+1),100.+i,None,TM.step(datetime(2020,1,1),'MONTH',i+1)) for i in range(48)]


@pytest.fixture
def client(monkeypatch):
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    store.use_engine('PLATFORM',engine)
    monkeypatch.setattr(svc,'series',lambda ws,source='recorded': (periods(),'MONTH',source+':'+ws))
    app=FastAPI()
    app.include_router(build_router(lambda token:{'organization':token,'email':'test@example.test'}))
    yield TestClient(app)
    store.reset_engines()


def test_authentication_and_cutoff_validation(client):
    assert client.get('/api/v1/platform/forecast/time-machine').status_code==401
    assert client.get('/api/v1/platform/forecast/time-machine',headers={'Authorization':'Bearer UNKNOWN'}).status_code==403
    assert client.get('/api/v1/platform/forecast/time-machine?cutoff=2021-01-03',headers={'Authorization':'Bearer KU'}).status_code==422


def test_journal_isolation_immutable_forecasts_and_scores(client):
    ku={'Authorization':'Bearer KU'}
    mall={'Authorization':'Bearer MALL'}
    response=client.post('/api/v1/platform/forecast/journal',json={'source':'recorded','cutoff':'2022-01-01T00:00:00'},headers=ku)
    assert response.status_code==200, response.text
    rows=response.json()['rows']
    assert rows and all(r['status']=='Scored' for r in rows)
    assert client.get('/api/v1/platform/forecast/journal',headers=mall).json()['rows']==[]
    assert client.get('/api/v1/platform/forecast/journal',headers=ku).json()['rows']==rows
    # Revealing never changes the chosen model or the issued estimates.
    hidden=client.get('/api/v1/platform/forecast/time-machine?cutoff=2022-01-01T00:00:00',headers=ku).json()
    shown=client.get('/api/v1/platform/forecast/time-machine?cutoff=2022-01-01T00:00:00&reveal=true',headers=ku).json()
    assert hidden['selected_model']==shown['selected_model']
    assert all(p['actual'] is None for p in hidden['points'])
    assert all(p['actual'] is not None for p in shown['points'])


def test_pending_forecasts_receive_outcomes_without_refitting(client,monkeypatch):
    per=periods()
    state={'visible':per[:24]}
    monkeypatch.setattr(svc,'series',lambda ws,source='recorded':(state['visible'],'MONTH','same-scope'))
    ku={'Authorization':'Bearer KU'}
    path='/api/v1/platform/forecast/journal'
    before=client.post(path,json={},headers=ku).json()['rows']
    assert before and all(r['actual'] is None for r in before)
    state['visible']=per
    after=client.get(path,headers=ku).json()['rows']
    assert all(r['actual'] is not None for r in after)
    assert [r['expected'] for r in before]==[r['expected'] for r in after]


def test_journal_does_not_mix_campuses_or_mappings(client,monkeypatch):
    ku={'Authorization':'Bearer KU'}
    path='/api/v1/platform/forecast/journal'
    client.post(path,json={'cutoff':'2022-01-01T00:00:00'},headers=ku)
    monkeypatch.setattr(svc,'series',lambda ws,source='recorded':(periods(),'MONTH','different-campus-or-mapping'))
    assert all(r['actual'] is None for r in client.get(path,headers=ku).json()['rows'])


def test_current_forecasts_are_deduplicated(client):
    headers={'Authorization':'Bearer KU'}
    path='/api/v1/platform/forecast/journal'
    one=client.post(path,json={},headers=headers).json()['rows']
    two=client.post(path,json={},headers=headers).json()['rows']
    assert one==two
    assert all(r['kind']=='Current forecast snapshot' for r in two)


def test_selected_model_reaches_recorded_forecast_api(client,monkeypatch):
    from app.platform import services as S, forecast_selection as selected
    from app.platform.models import PlatBase
    from types import SimpleNamespace
    per=periods()
    origin=per[36].start
    PlatBase.metadata.create_all(store.engine('PLATFORM'))
    pv=SimpleNamespace(kind='MONTHLY_METER',period='MONTH',campus='MAIN',periods=lambda:per)
    monkeypatch.setattr(S,'pv_for',lambda ws:pv)
    monkeypatch.setattr(S,'as_of',lambda ws,mode:(origin,'Historical'))
    monkeypatch.setattr(S,'_ku_model_lab_summary',lambda campus:{'available':False})
    response=client.get('/api/v1/platform/forecast?mode=historical',headers={'Authorization':'Bearer KU'})
    assert response.status_code==200,response.text
    body=response.json()
    comparison=selected.selection(per,origin,'MONTH')
    assert body['model']==comparison['selected_model']
    assert body['forecasts'][0]['p50']==round(comparison['points'][0]['predictions'][comparison['selected_model']],3)
    assert all(m['origins']>0 for m in body['evaluation']['metrics'])


def test_worker_scores_without_a_client_and_retains_scores_offline(client,monkeypatch):
    from app.platform.forecast_worker import score_workspace
    from app.platform.models import PlatForecastScore
    from sqlalchemy import select
    ku={'Authorization':'Bearer KU'}
    per=periods()
    state={'per':per[:24]}
    monkeypatch.setattr(svc,'series',lambda ws,source='recorded',**kw:(state['per'],'MONTH','source-stream'))
    issued=client.post('/api/v1/platform/forecast/journal',json={},headers=ku).json()['rows']
    assert all(r['actual'] is None for r in issued)
    state['per']=per
    # Worker entry point, with no journal API read.
    scored=score_workspace('KU')
    assert scored>0
    with store.platform() as db:
        persisted=db.execute(select(PlatForecastScore)).scalars().all()
        assert len(persisted)==scored
    def offline(*args,**kwargs):
        raise LookupError('Temporarily offline')
    monkeypatch.setattr(svc,'series',offline)
    rows=client.get('/api/v1/platform/forecast/journal',headers=ku).json()['rows']
    assert all(r['actual'] is not None and r['scored_at'] for r in rows)
    assert [r['expected'] for r in issued]==[r['expected'] for r in rows]


def test_worker_lease_and_scopes(client,monkeypatch):
    from app.platform import forecast_worker as worker
    from app.platform import workspaces
    monkeypatch.setattr(workspaces,'ORDER',['KU'])
    monkeypatch.setattr(svc,'series',lambda ws,source='recorded',campus_override=None:(periods(),'MONTH',source+':'+(campus_override or 'MAIN')))
    result=worker.tick()
    assert result['KU']['state']=='running'
    assert set(result['KU']['streams'])=={'recorded:MAIN','recorded:SAN','smappee:MAIN','smappee:SAN'}
    assert worker.status('KU')['checked_at']
    at=worker.now()
    assert worker.lease(at)
    assert not worker.lease(at)


def test_verified_context_is_workspace_scoped_and_time_gated(client):
    ku={'Authorization':'Bearer KU'}
    mall={'Authorization':'Bearer MALL'}
    event={'source':'recorded','kind':'OUTAGE','title':'Meter circuit interruption','details':'Recorded interruption, not an inferred explanation.',
           'source_ref':'Maintenance record 42','starts_at':'2022-01-01T00:00:00','ends_at':'2022-02-01T00:00:00',
           'known_at':'2022-02-02T00:00:00','verified':True}
    response=client.post('/api/v1/platform/forecast/evidence',json=event,headers=ku)
    assert response.status_code==200,response.text
    assert client.get('/api/v1/platform/forecast/evidence',headers=mall).json()['rows']==[]
    # No after-cutoff information is added to the replay decision.
    hidden=client.get('/api/v1/platform/forecast/time-machine?cutoff=2022-01-01T00:00:00',headers=ku).json()
    assert not hidden['decision']['evidence_known_at_cutoff']
    assert hidden['worst_miss'] is None
    from app.platform.forecast_evidence import enrich
    revealed={**hidden,'revealed':True,'worst_miss':{'target':'2022-01-01T00:00:00'}}
    enrich('KU','recorded:KU',revealed)
    assert revealed['worst_miss']['context'][0]['known_at_cutoff'] is False
    assert revealed['worst_miss']['context'][0]['source_ref']=='Maintenance record 42'
    event['source_ref']=''
    assert client.post('/api/v1/platform/forecast/evidence',json=event,headers=ku).status_code==422


def test_incomplete_terminal_day_does_not_change_default_model(monkeypatch):
    from types import SimpleNamespace
    from app.platform import providers, services as S
    from app.platform.time_machine_service import series
    from datetime import timedelta
    per=[Period(datetime(2024,1,1),datetime(2024,1,2),10.,1,datetime(2024,1,2)),
         Period(datetime(2024,1,2),datetime(2024,1,3),1.,1,datetime(2024,1,3))]
    provider=SimpleNamespace(last=datetime(2024,1,2,12),period='DAY',periods=lambda:per)
    monkeypatch.setattr(S,'pv_for',lambda ws:provider)
    result,unit,scope=svc.series('MALL')
    assert result==per[:1]
