"""In-memory regression for the five organization default charging policies.

No PostgreSQL or historical database is changed by these tests.
"""
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.platform import config_store as C, tariffs as T
from app.platform.models import PlatBase, PlatTariff
from app.platform.workspaces import ORDER, WORKSPACES

TOU = [(0,480,.3784,'00:00-08:00'),(480,660,.9014,'08:00-11:00'),
       (660,780,.3784,'11:00-13:00'),(780,1140,.9014,'13:00-19:00'),
       (1140,1260,1.2064,'19:00-21:00'),(1260,1320,.9014,'21:00-22:00'),
       (1320,1440,.3784,'22:00-23:59')]

class DefaultTariffTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        PlatBase.metadata.create_all(self.engine)
        @contextmanager
        def tx():
            with Session(self.engine) as db:
                yield db
                db.commit()
        self.tx = patch.object(C.store, 'platform', side_effect=tx)
        self.ref = patch.object(C, 'tou_reference', side_effect=lambda ws: TOU if WORKSPACES[ws]['kind']=='SESSIONS' else None)
        self.tx.start(); self.ref.start()
    def tearDown(self):
        self.ref.stop(); self.tx.stop(); self.engine.dispose()

    def test_default_for_all_five_is_active_and_correct(self):
        expected={'KU':'FREE','OTHERCOMPANY':'FREE','MALL':'IMPORTED_TOU',
                  'BUS_STATION':'IMPORTED_TOU','GOV_AGENCY':'IMPORTED_TOU'}
        for ws in ORDER:
            C.ensure_default_tariff(ws)
            active=C.list_tariffs(ws)['active']
            self.assertEqual(active['mode'],expected[ws],ws)
            self.assertEqual(active['currency'],WORKSPACES[ws]['currency'])
            if active['mode']=='IMPORTED_TOU':
                self.assertEqual(len(active['definition']['periods']),7)
                self.assertAlmostEqual(T.price_at(active,__import__('datetime').datetime(2021,1,1,20)),1.2064)
                self.assertIn('SCENARIO',C.list_tariffs(ws)['note'])
            else:
                self.assertEqual(T.session_charge(active,__import__('datetime').datetime(2021,1,1),__import__('datetime').datetime(2021,1,2),10)[0],0)
            C.ensure_default_tariff(ws)
            self.assertEqual(len(C.list_tariffs(ws)['versions']),1)

    def test_operator_tariff_is_not_replaced(self):
        C.ensure_default_tariff('MALL')
        saved=C.create_tariff('MALL',{'mode':'FIXED','name':'Custom','definition':{'price_per_kwh':1.75}},'operator')
        C.activate_tariff('MALL',saved['id'],'operator')
        C.ensure_default_tariff('MALL')
        self.assertEqual(C.list_tariffs('MALL')['active']['id'],saved['id'])

    def test_import_not_ready_is_retried(self):
        with patch.object(C,'tou_reference',return_value=None):
            C.ensure_default_tariff('BUS_STATION')
            with Session(self.engine) as db:
                self.assertEqual(db.query(PlatTariff).count(),0)
        C.ensure_default_tariff('BUS_STATION')
        self.assertEqual(C.list_tariffs('BUS_STATION')['active']['mode'],'IMPORTED_TOU')

if __name__ == '__main__': unittest.main()
