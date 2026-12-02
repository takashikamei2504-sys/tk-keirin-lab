"""Read-only live score parity, restart clock, failure isolation and identity."""
import copy,json,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from mrt import micro_forward as mf,micro_score as score,odds
from ops.micro_odds.evaluation import Evaluation,FORWARD
from test_micro_forward import fixture,model,AT,DONE
import test_pipeline as pipeline

class LiveEvaluationTest(unittest.TestCase):
    def inputs(self):
        p=fixture();s=mf.freeze_one(p,model(),AT,clock=lambda:DONE)
        r={'race_id':s['race_id'],'status':'final','roster':s['roster'],'payouts':{'1-2-3':1500}}
        return s,r
    def fetcher(self,s,r):
        def fetch(path):
            if path.endswith('view_index.json'):return {'schema':'tk-mrt-micro-view-index/v1','race_ids':[s['race_id']]}
            if '/snapshots/' in path:return copy.deepcopy(s)
            if path.endswith('results.json'):return {'schema':'tk-mrt-results/v1','date':'2026-11-24','results':[copy.deepcopy(r)]}
            raise AssertionError(path)
        return fetch
    def test_score_parity_with_registered_evaluator(self):
        s,r=self.inputs()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);odds.write(root/FORWARD/'snapshots'/(s['race_id']+'.json'),s)
            odds.write(root/'data/mrt/2026-11-24/results.json',{'results':[r]})
            a=mf.evaluate(root);b=score.evaluate(root)
            for q in (a,b):q.pop('created_at')
            self.assertEqual(a,b)
            self.assertEqual(score.POLICY,{k:mf.POLICY[k] for k in score.POLICY})
    def test_incremental_sync_and_successful_report(self):
        s,r=self.inputs();fetch=Mock(side_effect=self.fetcher(s,r))
        with tempfile.TemporaryDirectory() as tmp:
            app=Evaluation(tmp,fetch,fetch_html=lambda rid:self.fail('already verified'))
            self.assertEqual(app.cycle()['state'],'ok')
            self.assertEqual(odds.read(app.report_path)['evaluated_races'],1)
            self.assertFalse(odds.read(app.report_path)['automatic_promotion'])
            view=odds.read(app.view_path)
            self.assertEqual(view['report'],odds.read(app.report_path))
            self.assertEqual(view['days']['2026-11-24']['results'],[r])
            fetch.reset_mock();app.cycle()
            self.assertFalse(any('/snapshots/' in c.args[0] for c in fetch.call_args_list))
            self.assertTrue(odds.stamp(odds.read(app.status_path)['next_due_at'])>odds.stamp(odds.read(app.status_path)['last_success_at']))
    def test_failure_does_not_refresh_success_or_report(self):
        s,r=self.inputs()
        with tempfile.TemporaryDirectory() as tmp:
            app=Evaluation(tmp,self.fetcher(s,r));before=app.cycle()['last_success_at'];raw=app.report_path.read_bytes();view=app.view_path.read_bytes()
            app.fetch=lambda path:(_ for _ in ()).throw(OSError('offline'))
            result=app.cycle();self.assertEqual(result['state'],'error');self.assertEqual(result['last_success_at'],before);self.assertEqual(app.report_path.read_bytes(),raw);self.assertEqual(app.view_path.read_bytes(),view)
            self.assertLess((odds.stamp(result['next_due_at'])-odds.stamp(result['finished_at'])).total_seconds(),301)
    def test_catalog_and_snapshot_boundaries(self):
        s,r=self.inputs()
        with tempfile.TemporaryDirectory() as tmp:
            app=Evaluation(tmp,lambda p:{'schema':'tk-mrt-micro-view-index/v1','race_ids':['../../escape']})
            self.assertEqual(app.cycle()['state'],'error');self.assertFalse(app.report_path.exists())
            for key,value in [('race_id','202611242602'),('generated_at',s['sales_close_at'])]:
                bad=copy.deepcopy(s);bad[key]=value
                app.fetch=lambda p:bad
                with self.assertRaises(ValueError):app.snapshot(s['race_id'])
    def test_wrong_rider_and_nonfinal_never_become_losses(self):
        s,r=self.inputs();bad=copy.deepcopy(r);bad['roster']['1']='99999'
        with tempfile.TemporaryDirectory() as tmp:
            app=Evaluation(tmp,self.fetcher(s,bad));self.assertEqual(app.cycle()['state'],'error');self.assertFalse(app.report_path.exists())
    def test_direct_results_verified_with_same_parser(self):
        s,r=self.inputs();r['status']='pending'
        html=pipeline.PipelineContracts().result().replace('202611234201',s['race_id']).replace('発走 16:05','発走 10:05')
        for c in range(1,8):html=html.replace('id='+str(100+c)+'"','id='+s['roster'][str(c)]+'"')
        for h,expected in [(html,1),(html.replace('id=15001','id=99999'),0),(html.replace('7着','欠'),0)]:
            with tempfile.TemporaryDirectory() as tmp,patch('ops.micro_odds.evaluation.time.sleep'):
                app=Evaluation(tmp,self.fetcher(s,r),lambda rid:h)
                self.assertEqual(app.cycle()['state'],'ok')
                self.assertEqual(odds.read(app.report_path)['evaluated_races'],expected)
                if not expected:self.assertEqual(odds.read(app.report_path)['protocols'],{})
    def test_dq_settles_and_refund_reason_preserved(self):
        s,r=self.inputs();r['status']='pending'
        html=pipeline.PipelineContracts().result().replace('202611234201',s['race_id']).replace('発走 16:05','発走 10:05')
        for c in range(1,8):html=html.replace('id='+str(100+c)+'"','id='+s['roster'][str(c)]+'"')
        with tempfile.TemporaryDirectory() as tmp,patch('ops.micro_odds.evaluation.time.sleep'):
            app=Evaluation(tmp,self.fetcher(s,r),lambda rid:html.replace('7着','失'));app.cycle()
            self.assertEqual(odds.read(app.report_path)['evaluated_races'],1)
        with tempfile.TemporaryDirectory() as tmp,patch('ops.micro_odds.evaluation.time.sleep'):
            app=Evaluation(tmp,self.fetcher(s,r),lambda rid:html.replace('7着','欠'));app.cycle();rep=odds.read(app.report_path)
            e=rep['excluded'][0];self.assertEqual((rep['evaluated_races'],e['status'],e['reason_code']),(0,'excluded','refund_race_not_accounted'));self.assertIn('車番7欠場',e['reason']);self.assertTrue(e['checked_at'])
        with tempfile.TemporaryDirectory() as tmp,patch('ops.micro_odds.evaluation.time.sleep'):
            app=Evaluation(tmp,self.fetcher(s,r),lambda rid:html.replace('7着','落'));app.cycle();e=odds.read(app.report_path)['excluded'][0]
            self.assertTrue(e['reason'].startswith('Unknown finish status'));self.assertTrue(e['checked_at'])
    def test_restart_and_half_hour_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=Evaluation(tmp,lambda p:None);app.cycle=Mock(return_value={'state':'ok'});app.stop=Mock();app.stop.is_set.side_effect=[False,False,True];app.stop.wait.return_value=False
            with patch('ops.micro_odds.evaluation.time.monotonic',side_effect=[0,1,1,1800,1801,1801]):app.loop()
            self.assertEqual(app.cycle.call_count,2)
            self.assertTrue(all(1798<=c.args[0]<=1800 for c in app.stop.wait.call_args_list))
    def test_lock_does_not_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=Evaluation(tmp,lambda p:None);app.lock.acquire()
            self.assertIsNone(app.cycle());app.lock.release()
