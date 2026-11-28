import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from datetime import timedelta
from mrt import odds,odds_comparison as compare
from test_odds import original,micro,page,URL,AT

class AComparisonTests(unittest.TestCase):
    def seed(self,root,at=None):
        p=original();s=micro(p)
        s.update({'schema':'tk-mrt-micro-forward/v1','date':'20261126','model_sha256':'fixed-model'})
        s['methods']['A_original']=copy.deepcopy(s['methods']['D_hybrid'])
        s['methods']['A_original'][0]['yen']+=100
        s['methods']['A_original'][-1]['yen']-=100
        at=at or AT+timedelta(minutes=43)
        markup=page().replace('11:59現在','12:42現在')
        q=odds.parse(markup,URL.removesuffix('?pageType=showResult')+odds.QUERY,p,at)
        a=odds.plan(q,s,at,method='A_original');d=odds.plan(q,s,at)
        odds.write(root/'data/mrt_research/micro_forward/snapshots'/(p['race_id']+'.json'),s)
        odds.write(root/'data/mrt/2026-11-26/results.json',{'results':[{'race_id':p['race_id'],'status':'final','roster':s['roster'],'payouts':{'1-2-3':1230}}]})
        odds.write(root/'data/mrt_odds/snapshots/2026-11-26'/p['race_id']/'quote.json',q)
        odds.write(root/'data/mrt_odds/plans/2026-11-26'/p['race_id']/'pair.json',d)
        odds.write(root/'data/mrt_odds/plans_A/2026-11-26'/p['race_id']/'A.json',a)
        return s,q,a,d

    def test_A_plan_uses_A_amounts_and_keeps_D_plan_unchanged(self):
        with TemporaryDirectory() as tmp:
            s,q,a,d=self.seed(Path(tmp))
            self.assertEqual(a['policy']['original_method'],'A_original')
            self.assertEqual(d['policy'],odds.POLICY)
            self.assertNotIn('comparison_protocol_id',d)
            amounts={tuple(t['cars']):t['yen'] for t in s['methods']['A_original']}
            self.assertTrue(all(amounts[tuple(t['cars'])]==t['yen'] for t in a['tickets']))
            self.assertEqual(d,odds.plan(q,s,odds.stamp(d['generated_at'])))
            self.assertFalse(a['safety']['automatic_promotion'])

    def test_registered_saved_A_and_D_share_fixed_decision_cohort(self):
        with TemporaryDirectory() as tmp,patch.dict(odds.A_EVALUATION,{'first_date':'2026-11-26'}):
            root=Path(tmp);s,q,a,d=self.seed(root)
            # A later saved record must not replace the plan available at the fixed 10m cut.
            later=odds.plan(q,s,AT+timedelta(minutes=46),method='A_original')
            odds.write(root/'data/mrt_odds/plans_A/2026-11-26'/s['race_id']/'later.json',later)
            odds.write(root/'data/mrt_odds/plans/2026-11-26'/s['race_id']/'later.json',odds.plan(q,s,AT+timedelta(minutes=46)))
            report=compare.evaluate(root);trial=next(iter(report['trials'].values()))
            self.assertEqual(trial['evaluated_races'],1)
            self.assertEqual(trial['distinct_evaluated_days'],1)
            self.assertEqual(trial['rows'][0]['A_plan_sha256'],odds.digest(a))
            self.assertFalse(trial['eligible_for_human_review'])
            self.assertFalse(report['historical_replay_included'])
            self.assertIn('after_fixed_decision_time',report['excluded_counts'])

    def test_retroactive_dates_cannot_enter_registered_trial(self):
        with TemporaryDirectory() as tmp:
            self.seed(Path(tmp));report=compare.evaluate(Path(tmp))
            self.assertEqual(report['trials'],{})
            self.assertEqual(report['excluded_counts']['before_registered_start'],1)

    def test_tampering_and_result_roster_mismatch_are_excluded(self):
        with TemporaryDirectory() as tmp,patch.dict(odds.A_EVALUATION,{'first_date':'2026-11-26'}):
            root=Path(tmp);s,q,a,d=self.seed(root)
            result=root/'data/mrt/2026-11-26/results.json';x=odds.read(result)
            x['results'][0]['roster']['1']='wrong';odds.write(result,x)
            self.assertEqual(compare.evaluate(root)['excluded_counts']['result_identity'],1)
            self.seed(root)
            a['stake_yen']+=100
            odds.write(root/'data/mrt_odds/plans_A/2026-11-26'/s['race_id']/'A.json',a)
            self.assertEqual(compare.evaluate(root)['excluded_counts']['A_plan_not_reproducible'],1)

    def test_collection_writes_independent_A_plan_with_same_quote_and_time(self):
        from test_odds import OddsTests
        with TemporaryDirectory() as tmp:
            root=Path(tmp);p=OddsTests().seed(root)
            microfile=root/'data/mrt_research/micro_forward/snapshots'/(p['race_id']+'.json')
            s=odds.read(microfile);s['methods']['A_original']=copy.deepcopy(s['methods']['D_hybrid']);odds.write(microfile,s)
            before=microfile.read_bytes()
            status=odds.run(root,clock=lambda:AT,get=lambda url:page(),discover=lambda:{p['race_id']:URL})
            self.assertEqual(status['counts']['comparison_A_plans_saved'],1)
            item=odds.read(root/'data/mrt_odds/latest'/(p['race_id']+'.json'))
            a=item['comparison_plans']['A_original'];d=item['plan']
            self.assertEqual(a['generated_at'],d['generated_at'])
            self.assertEqual(a['quote_sha256'],d['quote_sha256'])
            self.assertEqual(microfile.read_bytes(),before)
            self.assertEqual(len(list((root/'data/mrt_odds/plans_A').rglob('*.json'))),1)

    def test_shadow_failure_does_not_block_D_preservation(self):
        from test_odds import OddsTests
        with TemporaryDirectory() as tmp:
            root=Path(tmp);p=OddsTests().seed(root);real=odds.plan
            def fail_A(*args,**kwargs):
                if kwargs.get('method')=='A_original':raise OSError('A calculation unavailable')
                return real(*args,**kwargs)
            with patch.object(odds,'plan',side_effect=fail_A):
                status=odds.run(root,clock=lambda:AT,get=lambda url:page(),discover=lambda:{p['race_id']:URL})
            self.assertEqual(status['counts']['plans_saved'],1)
            self.assertEqual(status['counts']['comparison_A_failed'],1)
            item=odds.read(root/'data/mrt_odds/latest'/(p['race_id']+'.json'))
            self.assertIsNotNone(item['plan'])
            self.assertIsNone(item['comparison_plans']['A_original'])
            self.assertEqual(item['comparison_unavailable']['A_original'],'A calculation unavailable')

if __name__=='__main__':unittest.main()
