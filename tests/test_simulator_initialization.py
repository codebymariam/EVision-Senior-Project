from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app.research_models import SimSiteControlDB
from app.sim_site import control


def test_concurrent_signin_initialization_is_idempotent(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'site.sqlite3'),connect_args={'check_same_thread':False})
    SimSiteControlDB.__table__.create(engine)
    def load(_):
        with Session(engine) as db:
            return control(db).id
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids=list(pool.map(load,range(12)))
    assert len(set(ids))==1
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(SimSiteControlDB))==1
