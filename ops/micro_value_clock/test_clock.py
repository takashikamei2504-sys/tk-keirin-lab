import unittest
from datetime import datetime,timedelta,timezone
from clock import window,due,dispatch,PROBE,RELEASE,SHA,API,EVALUATOR,EVAL,readiness,probe_auth,verified_saved,classify,fresh
class ClockTest(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,4,1,0,tzinfo=timezone.utc)
        self.rid="202612047401"
        self.snapshot={"race_id":self.rid,"frozen":True,"pre_race":True,"sales_close_at":(self.at+timedelta(minutes=20)).isoformat()}
        self.windows={self.rid:window(self.rid,self.snapshot)}
    def test_window(self):
        self.assertEqual(self.windows[self.rid],(self.at,self.at+timedelta(minutes=8,seconds=30)))
    def test_lead_and_expired(self):
        self.assertEqual(due(self.windows,self.at-timedelta(minutes=2),{}),[])
        self.assertEqual(due(self.windows,self.at-timedelta(seconds=30),{}),[self.rid])
        self.assertEqual(due(self.windows,self.at+timedelta(minutes=9),{}),[])
    def test_retry_bounds(self):
        self.assertEqual(due(self.windows,self.at,{self.rid:(1,self.at-timedelta(minutes=2))}),[])
        self.assertEqual(due(self.windows,self.at,{self.rid:(1,self.at-timedelta(minutes=3))}),[self.rid])
        self.assertEqual(due(self.windows,self.at,{self.rid:(2,self.at-timedelta(minutes=3))}),[])
    def test_pin_change_fails_closed(self):
        with self.assertRaisesRegex(ValueError,"release_pin_changed"):
            dispatch(PROBE,RELEASE,"fake",lambda *a:{"object":{"sha":"invalid"}})
    def test_busy_does_not_dispatch(self):
        def fetch(url,*args):
            if "git/ref" in url:return {"object":{"sha":SHA}}
            if "runs?" in url:return {"workflow_runs":[{"status":"queued"}]}
            self.fail("unexpected dispatch")
        self.assertFalse(dispatch(PROBE,RELEASE,"fake",fetch))
    def test_only_fixed_workflow_dispatch(self):
        calls=[]
        def fetch(url,*args):
            calls.append((url,args))
            if "git/ref" in url:return {"object":{"sha":SHA}}
            if "runs?" in url:return {"workflow_runs":[]}
        self.assertTrue(dispatch(PROBE,RELEASE,"fake",fetch))
        self.assertEqual(calls[-1],(API+"actions/workflows/"+PROBE+"/dispatches",("fake",{"ref":RELEASE})))
    def test_readiness_needs_real_dispatch(self):
        state={"enabled":True,"evaluation_accepted":False,"last_tick":self.at.isoformat()}
        self.assertFalse(readiness(state,self.at))
        state["evaluation_accepted"]=True
        self.assertTrue(readiness(state,self.at))
        self.assertFalse(readiness(state,self.at+timedelta(seconds=180)))
        state["enabled"]=False
        self.assertFalse(readiness(state,self.at))
    def test_auth_checks_identity_not_public_repo(self):
        def fake(url,*args):
            if url.endswith("/user"):return {"id":1}
            if url.endswith(EVALUATOR):return {"state":"active"}
            self.fail("unexpected request")
        self.assertTrue(probe_auth("fake",fake))
        with self.assertRaisesRegex(ValueError,"identity_unverified"):
            probe_auth("fake",lambda *a:{})
    def test_verified_saved_only_manifest(self):
        day="20261204"
        def fake(url,*args):
            if url.endswith("micro-value-summary.json"):
                return {"schema":"micro-value-public-v1","paper_only":True,"race_days":{day:{"revision":"a"*40,"count":1}}}
            return {"schema":"micro-value-races-v1","date":day,"paper_only":True,"races":[{"race_id":self.rid}]}
        self.assertEqual(verified_saved(day,fake),{self.rid})
        self.assertFalse(fresh(self.at.isoformat(),self.at-timedelta(seconds=1),180))
    def test_invalid_snapshot(self):
        self.snapshot["frozen"]=False
        with self.assertRaisesRegex(ValueError,"snapshot_identity"):window(self.rid,self.snapshot)
if __name__=="__main__":unittest.main()
