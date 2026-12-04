"""Isolated, database-free checks for the per-charger forecasting computations.

The full authenticated 5-workspace integration checks require a local PostgreSQL test
setup and are documented separately. These tests exercise the real forecasting engine
using controlled provider arrays and the real virtual-site reference generator.
"""
from __future__ import annotations
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
import numpy as np

from app.platform import forecasting as F
from app.platform import operations as OPS
from app.platform import services as S
from app.platform.providers import Period

class FakeSessions:
    kind = 'SESSIONS'
    period = 'DAY'
    post_ids = [21,22]
    def __init__(self):
        origin = datetime(2021, 6, 1)
        st, en, posts, energy = [], [], [], []
        for day in range(120):
            for charger, e in [(21, 10.0), (22, 25.0)]:
                start = origin + timedelta(days=day, hours=10)
                st.append(np.datetime64(start, 's'))
                en.append(np.datetime64(start + timedelta(hours=1), 's'))
                posts.append(charger)
                energy.append(e)
        self.start=np.array(st, dtype='datetime64[s]')
        self.end=np.array(en, dtype='datetime64[s]')
        self.post=np.array(posts, dtype=int)
        self.energy=np.array(energy, dtype=float)
        self.first=origin
        self.last=origin+timedelta(days=120)
    def periods(self):
        return [Period(self.first+timedelta(days=i), self.first+timedelta(days=i+1), 35.0, 2,
                       self.first+timedelta(days=i+1)) for i in range(120)]

class ChargerForecastUnitTests(unittest.TestCase):
    def setUp(self):
        self.pv=FakeSessions()

    def call(self, cid, measure='energy_kwh'):
        with patch.object(S, 'pv_for', lambda _ws: self.pv), patch.object(S, 'as_of',
             lambda _ws,_mode: (self.pv.last,'Test end')):
            # 'replay' avoids modifying production site-level stored forecasts.
            return S.forecast_view('MALL','replay',measure,cid)

    def test_independent_historical_energy_by_post(self):
        a=self.call('21'); b=self.call('22')
        self.assertTrue(a['available'] and b['available'])
        self.assertEqual(len(a['forecasts']),3)
        self.assertEqual(a['charger_id'],'21')
        self.assertAlmostEqual(a['forecasts'][0]['p50'],10.0)
        self.assertAlmostEqual(b['forecasts'][0]['p50'],25.0)
        self.assertEqual(a['history'][-1]['value'],10.0)
        self.assertTrue(a['input']['sha256'] != b['input']['sha256'])

    def test_sessions_target_uses_recorded_start_counts(self):
        a=self.call('21','sessions')
        self.assertEqual(a['forecasts'][0]['p50'],1.0)
        self.assertEqual(a['history'][-1]['value'],1.0)
        self.assertEqual(a['measure'],'sessions')

    def test_cross_post_access_blocked(self):
        with self.assertRaisesRegex(ValueError,'Unknown historical charging-post'):
            self.call('61')

    def test_monthly_ku_does_not_fabricate_recorded_post_energy(self):
        class Monthly:
            kind='MONTHLY_METER'
            period='MONTH'
            last=datetime(2025,12,1)
            def periods(self): return []
        with patch.object(S,'pv_for',lambda _:Monthly()),patch.object(S,'as_of',
              lambda _ws,_mode:(datetime(2025,12,1),'Monthly')):
            x=S.forecast_view('KU','replay','energy_kwh','KU-MAIN-1')
            self.assertFalse(x['available'])
            self.assertEqual(x['forecasts'],[])
            self.assertIn('no individual',x['reason'])

    def test_virtual_charger_quantiles_are_by_charger(self):
        chargers=[{'id':'A','rating_kw':11},{'id':'B','rating_kw':22}]
        # The same seeded simulated outcome is partitioned by actual charger assignment.
        prof=OPS.Profile('MALL','TEST',chargers,np.full((2,168),.12),'synthetic test',[],
                         draw=OPS._synthetic_draw(chargers))
        total=OPS._profile_quantiles(prof,weeks=3)
        self.assertEqual(total.shape,(168,3))
        self.assertEqual(set(prof.charger_quantiles),{'A','B'})
        self.assertEqual(prof.charger_quantiles['A'].shape,(168,3))
        self.assertTrue(np.all(total>=0))
        self.assertFalse(np.array_equal(prof.charger_quantiles['A'],prof.charger_quantiles['B']))
        self.assertTrue(np.all(prof.charger_quantiles['A'][:,0] <= prof.charger_quantiles['A'][:,2]))

if __name__=='__main__': unittest.main()
