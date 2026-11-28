import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from test_micro_forward import fixture,model
from mrt import micro_competitive as c
from mrt import micro_forward as mf

ROOT=Path(__file__).resolve().parents[2]

def inputs():
    p=json.loads(json.dumps(fixture()).replace('20261124','20261129').replace('2026-11-24','2026-11-29'))
    return p,dt.datetime.fromisoformat('2026-11-29T09:00:00+09:00')

class CompetitiveTest(unittest.TestCase):
    def test_small_pair_is_in_pool_even_outside_primary(self):
        p,_=inputs();a=[{'cars':[1,2,3],'yen':4000},{'cars':[2,1,3],'yen':3000},{'cars':[3,1,2],'yen':2900},{'cars':[5,2,4],'yen':100}]
        pool=c.candidates(p['input'],model(),a)
        self.assertIn((5,2,3),{tuple(t['cars']) for t in pool if t['origin']=='third'})
        self.assertFalse({tuple(t['cars']) for t in a}&{tuple(t['cars']) for t in pool})

    def test_shared_rank_no_reserved_quota_and_pair_cap(self):
        p,_=inputs();a=p['automatic']['tickets'];pool=[]
        for i,(t,v) in enumerate([([5,2,3],.9),([5,2,4],.8),([5,2,6],.7),([5,2,7],.6),([4,3,1],.5)]):
            pool.append({'cars':t,'selection_score':v,'origin':'third' if i<4 else 'pair','yen':100})
        f,s=c.select(a,pool);self.assertEqual(len(s),4);self.assertEqual(s[0]['cars'],[5,2,3]);self.assertNotIn([5,2,7],[t['cars'] for t in s]);self.assertEqual(sum(t['yen'] for t in f),10000)
        # One kind can take the entire 15-point allowance, without 7/8 reservations.
        pool=[{'cars':list(t),'selection_score':.5,'origin':'third','yen':100} for t in __import__('itertools').permutations(range(1,8),3)]
        _,s=c.select(a,pool);self.assertEqual(len(s),15);self.assertEqual({t['origin'] for t in s},{'third'})

    def test_empty_or_zero_pool_keeps_original_amounts(self):
        p,_=inputs();a=p['automatic']['tickets'];f,s=c.select(a,[{'cars':[7,6,5],'selection_score':0}]);self.assertEqual(f,a);self.assertEqual(s,[])

    def test_baseline_unchanged_preclose_and_source_identity(self):
        p,at=inputs();before=copy.deepcopy(p);m=model();b=mf.freeze_one(p,m,at=at,clock=lambda:at)
        s=c.freeze_one(p,m,ROOT,at=at,clock=lambda:at+dt.timedelta(seconds=1))
        self.assertEqual(p,before)
        for k in ('A_original','D_hybrid'):self.assertEqual(s['methods'][k],b['methods'][k])
        self.assertEqual(s['source_sha256'],c.digest(p));self.assertFalse(s['automatic_promotion'])
        with self.assertRaisesRegex(ValueError,'finished after close'):c.freeze_one(p,m,ROOT,at=at,clock=lambda:at+dt.timedelta(hours=1))
        p=fixture()
        with self.assertRaisesRegex(ValueError,'pre-registration'):c.freeze_one(p,m,ROOT,at=dt.datetime.fromisoformat('2026-11-24T09:00:00+09:00'))

    def test_forward_evaluation_same_races_and_tampering(self):
        p,at=inputs();s=c.freeze_one(p,model(),ROOT,at=at,clock=lambda:at)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest=root/c.FOLDER/'snapshots';dest.mkdir(parents=True);f=dest/(p['race_id']+'.json');f.write_text(json.dumps(s))
            folder=root/'data/mrt/2026-11-29';folder.mkdir(parents=True);(folder/(p['race_id']+'-test.json')).write_text(json.dumps(p))
            r={'race_id':p['race_id'],'status':'final','roster':s['roster'],'payouts':{'1-2-3':1000}}
            (folder/'results.json').write_text(json.dumps({'results':[r]}))
            out=c.evaluate(root);self.assertEqual(len(out['cohorts']),1);group=next(iter(out['cohorts'].values()));self.assertEqual(group['races'],1);self.assertEqual(group['evaluated_days'],1);self.assertFalse(group['eligible_for_human_review'])
            c.write_report(root,out);self.assertTrue((root/c.FOLDER/'REPORT.md').exists())
            s['methods']['F_competitive'][0]['yen']+=100;f.write_text(json.dumps(s));self.assertEqual(c.evaluate(root)['cohorts'],{})

if __name__=='__main__':unittest.main()
