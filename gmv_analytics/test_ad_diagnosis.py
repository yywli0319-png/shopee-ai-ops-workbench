import unittest

from ad_diagnosis import effect, metrics, reference, signals


class AdDiagnosisTests(unittest.TestCase):
    def setUp(self):
        self.normal=dict(impr=1000,click=100,cart=20,orders=10,spend=50000,gmv=250000)
        self.plan={'hours':[dict(self.normal,hour=f'{hour:02d}:00') for hour in range(24)]}
        self.history={f'2026-11-{d}':self.plan['hours'] for d in range(17,24)}
        self.raw=dict(time='2026-11-24 19:10:57',action='Rapid Boost',detail='Off -> On')
        self.event=dict(self.raw,cid='10',pid='20')

    def test_shortfall_uses_current_clicks_and_comparable_days(self):
        baseline=metrics([self.normal])
        current=metrics([{**self.normal,'orders':3}])
        self.assertEqual(signals(current,[baseline]*2),[])
        issue=signals(current,[baseline]*7)[0]
        self.assertEqual(issue['metric'],'cvr')
        self.assertAlmostEqual(issue['gap'],7)

    def test_missing_cart_and_weighted_rate(self):
        partial=metrics([self.normal,{**self.normal,'cart':None}])
        self.assertIsNone(partial['atc'])
        sample=metrics([{**self.normal,'click':10,'cart':0}])
        self.assertAlmostEqual(reference([metrics([self.normal]),sample])['atc'],20/110)

    def test_event_identity_and_neighboring_changes(self):
        f=effect(self.event,self.plan,self.history,[self.raw])
        self.assertEqual((f['start'],f['split'],f['end'],f['days']),(16,19,23,7))
        other=dict(self.raw,time='2026-11-24 19:40:00')
        mixed=effect(self.event,self.plan,self.history,[self.raw,other])
        self.assertEqual(mixed['status'],'待确认')
        self.assertNotIn('after',mixed)

    def test_excludes_changed_reference_windows(self):
        other_day=dict(self.raw,time='2026-11-20 18:40:00')
        f=effect(self.event,self.plan,self.history,[self.raw,other_day])
        self.assertEqual(f['days'],6)


if __name__=='__main__':unittest.main()
