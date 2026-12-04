"""Regression tests for the source China TOU electricity-cost *estimate*.

No PostgreSQL instance is used: test data and settings are isolated in memory.
"""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from app.platform import config_store as C, operations as O, services as S, source_cost as SC, tariffs as T


TOU = [(0, 480, .3784, '00:00-08:00'), (480, 660, .9014, '08:00-11:00'),
       (660, 780, .3784, '11:00-13:00'), (780, 1140, .9014, '13:00-19:00'),
       (1140, 1260, 1.2064, '19:00-21:00'), (1260, 1320, .9014, '21:00-22:00'),
       (1320, 1440, .3784, '22:00-23:59')]


class SourceTariffCost(unittest.TestCase):
    def setUp(self):
        self.ref_patcher = patch.object(C, 'tou_reference', side_effect=lambda ws: TOU if ws in ('MALL','BUS_STATION','GOV_AGENCY') else None)
        self.ref_patcher.start()

    def tearDown(self):
        self.ref_patcher.stop()

    def test_seven_periods_match_source_and_2359_covers_midnight(self):
        t = SC.reference_tariff('MALL')
        self.assertEqual(len(t['definition']['periods']), 7)
        self.assertEqual(t['definition']['periods'][-1]['end'], '24:00')
        self.assertAlmostEqual(T.price_at(t, datetime(2021,12,1,20)), 1.2064)
        self.assertAlmostEqual(T.price_at(t, datetime(2021,12,1,23,59)), .3784)
        self.assertIsNone(SC.reference_tariff('KU'))
        self.assertFalse(SC.disclosure(t)['verified_procurement_cost'])

    def test_session_energy_is_priced_over_bands_not_start_only(self):
        t = SC.reference_tariff('MALL')
        self.assertAlmostEqual(SC.session_estimate(t, datetime(2021,12,1,7), datetime(2021,12,1,9), 10), 6.399)
        self.assertAlmostEqual(SC.session_estimate(t, datetime(2021,12,1,23), datetime(2021,12,2,1), 10), 3.784)
        self.assertEqual(SC.session_estimate(t, datetime(2021,12,1,0), datetime(2021,12,1,1), 0), 0)

    def test_accruing_charge_uses_the_rates_of_the_hours_already_charged(self):
        # A post that started at 12:26 (0.3784 band) and runs to 15:21 (mostly 0.9014): at 13:05 it has charged 34 min
        # at 0.3784 and 5 min at 0.9014. It used to accrue at the whole session's ~0.80 average from the first minute.
        t = SC.reference_tariff('MALL')
        ses = {'tariff_id': 1, 'recorded_payment': None, 'energy_kwh': 30.0,
               'start_at': datetime(2021, 12, 1, 12, 26), 'end_at': datetime(2021, 12, 1, 15, 21)}
        with patch.object(C, 'get_tariff', return_value=t):
            now = O._accrued('MALL', ses, datetime(2021, 12, 1, 13, 5), {})
            done = O._accrued('MALL', ses, datetime(2021, 12, 1, 15, 21), {})
            before = O._accrued('MALL', ses, datetime(2021, 12, 1, 12, 0), {})
        so_far = 30 * 39 / 175                                     # energy is spread evenly over the session
        self.assertAlmostEqual(now, round(so_far * (34 * .3784 + 5 * .9014) / 39, 2), places=2)
        self.assertLess(now / so_far, 0.5)                         # not the 0.80 average of the whole session
        self.assertAlmostEqual(done, round(T.session_charge(t, ses['start_at'], ses['end_at'], 30)[0], 2), places=2)
        self.assertEqual(before, 0.0)

    def test_historical_finance_auto_reference_and_operator_override(self):
        t = datetime(2021,12,31,23,59)
        pv = SimpleNamespace(kind='SESSIONS', start=np.array([np.datetime64('2021-12-01T07:00:00')]),
                             end=np.array([np.datetime64('2021-12-01T09:00:00')]), energy=np.array([10.]),
                             payment=np.array([8.]), elec_cost=np.array([5.]), service=np.array([3.]), amount=np.array([8.]))
        free = {'mode': 'FREE', 'currency': 'CNY', 'definition': {'price_per_kwh': 0.0}}
        def settings(cost=None):
            return {'values': {'procurement_cost_per_kwh':cost, 'procurement_cost_source':'test input' if cost is not None else None}}
        with (patch.object(S,'pv_for',return_value=pv), patch.object(S,'as_of',return_value=(t,'recorded')),
              patch.object(C,'get_settings',return_value=settings()),
              patch.object(C,'list_tariffs',return_value={'active':free,'imported_tou_available':True})):
            result = S.finance('MALL',window_days=365)
            self.assertEqual(result['procurement']['label'],'SOURCE TARIFF ESTIMATE')
            self.assertAlmostEqual(result['procurement']['cost'],6.40,places=2)
            self.assertEqual(result['recorded']['actual_payments'],8.0)
            self.assertEqual(result['recorded']['electricity_charges'],5.0)  # customer-billing source field != procurement
            self.assertEqual(result['scenario']['revenue'],0.0)
            self.assertAlmostEqual(result['scenario']['margin_vs_procurement_assumption'],-6.40)
        with (patch.object(S,'pv_for',return_value=pv), patch.object(S,'as_of',return_value=(t,'recorded')),
              patch.object(C,'get_settings',return_value=settings(.25)),
              patch.object(C,'list_tariffs',return_value={'active':free,'imported_tou_available':True})):
            result = S.finance('MALL',window_days=365)
            self.assertEqual(result['procurement']['label'],'OPERATOR ASSUMPTION')
            self.assertEqual(result['procurement']['cost'],2.5)
            self.assertEqual(result['recorded']['actual_payments'],8.0)

    def test_virtual_finance_costs_existing_sessions_even_without_stored_cost(self):
        t = datetime(2026,10,28,12)
        row={'id':123,'total_charge':10.0,'service_charge':0.0,'energy_kwh':10.0,
             'electricity_cost':None,'start_at':datetime(2026,10,28,7),'end_at':datetime(2026,10,28,9),
             'completed_at':datetime(2026,10,28,9),'charger_id':'21','tariff_id':None,
             'charge_basis':'RECORDED_PRICING'}
        prof=SimpleNamespace(charger_ids=['21'])
        meta={'currency':'CNY','pricing':'Recorded pricing','electricity_cost_configured':True,
              'electricity_cost_basis':'SOURCE TARIFF ESTIMATE'}
        with (patch.object(O,'advance',return_value={'clock':t,'generation':1}),
              patch.object(O,'profile',return_value=prof),patch.object(O,'meta',return_value=meta),
              patch.object(O,'_completed_between',return_value=[row]),
              patch.object(O,'_sessions',return_value=[]),
              patch.object(O,'session_public',return_value={}),
              patch.object(C,'get_settings',return_value={'values':{'procurement_cost_per_kwh':None}})):
            result=O.finance('MALL',period='day')
            self.assertAlmostEqual(result['summary']['electricity_cost'],6.40,places=2)
            self.assertAlmostEqual(result['summary']['net_operating_contribution'],3.60,places=2)
            by={b['period']:b for b in result['trend']}
            self.assertAlmostEqual(by['2026-10-28T09:00']['electricity_cost'],6.40,places=2)
            self.assertIn('NOT verified',result['electricity_cost_note'])
            # Every hour from midnight to the clock hour has a bucket: an hour without completed sessions is drawn as 0
            # instead of the cost line jumping over it.
            self.assertEqual([b['period'][11:] for b in result['trend']],[f'{h:02d}:00' for h in range(13)])
            self.assertEqual((by['2026-10-28T08:00']['revenue'],by['2026-10-28T08:00']['electricity_cost']),(0,0))

    def test_virtual_finance_trend_starts_no_earlier_than_the_site(self):
        t = datetime(2026,10,28,12)
        prof=SimpleNamespace(charger_ids=['21'])
        meta={'currency':'CNY','pricing':'Recorded pricing','electricity_cost_configured':True,
              'electricity_cost_basis':'SOURCE TARIFF ESTIMATE'}
        with (patch.object(O,'advance',return_value={'clock':t,'generation':1,'started_clock':datetime(2026,10,28,6,30)}),
              patch.object(O,'profile',return_value=prof),patch.object(O,'meta',return_value=meta),
              patch.object(O,'_completed_between',return_value=[]),
              patch.object(O,'_sessions',return_value=[]),
              patch.object(O,'session_public',return_value={}),
              patch.object(C,'get_settings',return_value={'values':{'procurement_cost_per_kwh':None}})):
            day=O.finance('MALL',period='day')
            self.assertEqual([b['period'][11:] for b in day['trend']],[f'{h:02d}:00' for h in range(6,13)])
            week=O.finance('MALL',period='week')
            self.assertEqual([b['period'] for b in week['trend']],['2026-10-28'])

    def test_sessions_without_energy_are_not_counted_as_free_charging(self):
        t = datetime(2026,10,28,12)
        def row(i,charge,kwh):
            return {'id':i,'total_charge':charge,'service_charge':0.0,'energy_kwh':kwh,'electricity_cost':None,
                    'start_at':datetime(2026,10,28,7),'end_at':datetime(2026,10,28,8),'completed_at':datetime(2026,10,28,8),
                    'charger_id':'21','tariff_id':None,'charge_basis':'RECORDED_PRICING'}
        rows=[row(1,5.0,10.0),row(2,0.0,0.0),row(3,0.0,4.0)]       # paid, a fault with no energy, free energy
        prof=SimpleNamespace(charger_ids=['21'])
        meta={'currency':'CNY','pricing':'Recorded pricing','electricity_cost_configured':False,
              'electricity_cost_basis':'SOURCE TARIFF ESTIMATE'}
        with (patch.object(O,'advance',return_value={'clock':t,'generation':1}),
              patch.object(O,'profile',return_value=prof),patch.object(O,'meta',return_value=meta),
              patch.object(O,'_completed_between',return_value=rows),
              patch.object(O,'_sessions',return_value=[]),
              patch.object(O,'session_public',return_value={}),
              patch.object(C,'get_settings',return_value={'values':{'procurement_cost_per_kwh':None}})):
            fp=O.finance('MALL',period='day')['free_vs_paid']
            self.assertEqual((fp['paid_sessions'],fp['free_sessions'],fp['no_energy_sessions']),(1,1,1))
            self.assertEqual(fp['free_energy_kwh'],4.0)


if __name__=='__main__':
    unittest.main()
