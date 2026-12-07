import datetime as dt,json,tempfile,unittest,os
from pathlib import Path
from unittest.mock import patch
from scripts.mrt_runtime_health import inspect,fallback_needed,report,STAGES,should_run
class RuntimeHealthTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.now=dt.datetime(2026,11,25,0,0,tzinfo=dt.timezone.utc)
        self.base=self.root/"data/mrt_research";self.folder=self.root/"data/mrt/2026-11-25"
        self.rid="202611252601";self.hash="a"*64
        self.put(self.folder/"index.json",{"checked_at":self.now.isoformat(),"races":[{"race_id":self.rid,"file":"r.json","sales_close_at":"2026-11-25T10:00:00+09:00"}]})
        self.put(self.folder/"r.json",{})
        self.put(self.base/"mirror_fusion/active_model.json",{"model_sha256":self.hash})
        self.put(self.base/"micro_forward/freeze_status.json",{"date":"2026-11-25","at":self.now.isoformat()})
        self.put(self.base/"mirror_fusion/freeze_status.json",{"date":"2026-11-25","updated_at":self.now.isoformat()})
    def put(self,p,x):
        p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x))
    def test_missing_then_ready(self):
        self.assertEqual(inspect(self.root,self.now)["micro_open_missing"],1)
        self.assertTrue(fallback_needed(self.root,self.now))
        self.put(self.base/"micro_forward/snapshots"/(self.rid+".json"),{})
        self.put(self.base/"mirror_fusion"/self.hash/(self.rid+".json"),{})
        with patch.dict(os.environ,{"MRT_"+k.upper():"success" for k in STAGES}):
            h=report(self.root,self.now)
        self.assertEqual(h["status"],"ok")
        self.assertFalse(fallback_needed(self.root,self.now+dt.timedelta(minutes=30)))
        self.assertTrue(fallback_needed(self.root,self.now+dt.timedelta(minutes=46)))
    def test_partial_failure_has_cooldown(self):
        with patch.dict(os.environ,{"MRT_"+k.upper():"success" for k in STAGES}):
            h=report(self.root,self.now)
        self.assertEqual(h["status"],"degraded")
        self.assertFalse(fallback_needed(self.root,self.now+dt.timedelta(minutes=5)))
        self.assertTrue(fallback_needed(self.root,self.now+dt.timedelta(minutes=16)))
    def test_external_watchdog_freshness_gate(self):
        self.put(self.base/"micro_forward/snapshots"/(self.rid+".json"),{})
        self.put(self.base/"mirror_fusion"/self.hash/(self.rid+".json"),{})
        with patch.dict(os.environ,{"MRT_"+k.upper():"success" for k in STAGES}):
            report(self.root,self.now)
        fresh=self.now+dt.timedelta(minutes=20)
        stale=self.now+dt.timedelta(minutes=46)
        self.assertFalse(should_run("push",True,self.root,fresh))
        self.assertTrue(should_run("push",True,self.root,stale))
        self.assertFalse(should_run("workflow_run",False,self.root,fresh))
        self.assertTrue(should_run("workflow_run",False,self.root,stale))
        self.assertTrue(should_run("push",False,self.root,fresh))
        self.assertTrue(should_run("workflow_dispatch",False,self.root,fresh))
    def test_pending_lineup_waits_without_failure_and_retries_until_close(self):
        self.put(self.folder/"index.json",{"checked_at":self.now.isoformat(),"races":[
            {"race_id":self.rid,"status":"unavailable","retryable":True,"availability_reason":"lineup_pending","reason":"Lineup not yet published","sales_close_at":"2026-11-25T20:00:00+09:00"},
            {"race_id":"202611252602","status":"unavailable","reason":"Unsupported race class"}]})
        with patch.dict(os.environ,{"MRT_"+k.upper():"success" for k in STAGES}):
            h=report(self.root,self.now)
        self.assertEqual(h["entry_open_pending"],1)
        self.assertEqual(h["entry_open_pending_ids"],[self.rid])
        self.assertEqual(h["status"],"waiting_lineup")
        self.assertEqual(h["lineup_waiting"],1)
        self.assertEqual(h["unsupported_count"],1)
        self.assertFalse(fallback_needed(self.root,self.now+dt.timedelta(minutes=5)))
        self.assertTrue(fallback_needed(self.root,self.now+dt.timedelta(minutes=16)))
        near=self.now+dt.timedelta(hours=10,minutes=30)
        self.assertEqual(inspect(self.root,near)["lineup_urgent"],1)
        with patch.dict(os.environ,{"MRT_"+k.upper():"success" for k in STAGES}):
            self.assertEqual(report(self.root,near)["status"],"degraded")
        self.assertEqual(inspect(self.root,self.now+dt.timedelta(hours=12))["entry_open_pending"],0)
        self.assertEqual(inspect(self.root,self.now+dt.timedelta(hours=12))["lineup_urgent"],1)
    def test_real_entry_errors_are_not_normal_waiting(self):
        close="2026-11-25T20:00:00+09:00"
        self.put(self.folder/"index.json",{"races":[
            {"race_id":self.rid,"status":"unavailable","retryable":True,"availability_reason":"lineup_pending","reason":"Lineup not yet published; fallback unavailable: offline","sales_close_at":close},
            {"race_id":"202611252602","status":"unavailable","reason":"Invalid rider roster"},
            {"race_id":"202611252603","status":"unavailable","reason":"Unsupported race class"}]})
        with patch.dict(os.environ,{"MRT_"+k.upper():"success" for k in STAGES}):
            h=report(self.root,self.now)
        self.assertEqual(h["lineup_waiting"],0)
        self.assertEqual(h["entry_failure_count"],2)
        self.assertEqual(h["unsupported_count"],1)
        self.assertEqual(h["status"],"degraded")
    def test_confirmed_short_field_is_excluded_but_unverified_is_failure(self):
        row={"race_id":self.rid,"status":"unavailable","availability_reason":"unsupported_field_size","field_size":6,"field_confirmation_source":"public_day_feed","field_confirmation_at":self.now.isoformat(),"reason":"Unsupported field size: 6"}
        self.put(self.folder/"index.json",{"races":[row]})
        with patch.dict(os.environ,{"MRT_"+k.upper():"success" for k in STAGES}):
            h=report(self.root,self.now)
            self.assertEqual(h["unsupported_count"],1)
            self.assertEqual(h["status"],"ok")
            row.pop("field_confirmation_at")
            self.put(self.folder/"index.json",{"races":[row]})
            self.assertEqual(report(self.root,self.now)["status"],"degraded")
    def test_identity_mismatch_is_degraded_even_with_saved_micro(self):
        self.put(self.folder/"index.json",{"races":[{"race_id":self.rid,"status":"unavailable","reason":"Entry identity mismatch"}]})
        self.put(self.base/"micro_forward/snapshots"/(self.rid+".json"),{"sales_close_at":"2026-11-25T10:00:00+09:00","identity_sha256":"old"})
        with patch.dict(os.environ,{"MRT_"+k.upper():"success" for k in STAGES}):
            h=report(self.root,self.now)
        self.assertEqual(h["entry_integrity_issues"],1)
        self.assertEqual(h["entry_integrity_details"],[{"race_id":self.rid,"reason":"entry_identity_unverified"}])
        self.assertEqual(h["status"],"degraded")
        self.assertTrue(fallback_needed(self.root,self.now+dt.timedelta(minutes=16)))
        self.assertEqual(inspect(self.root,self.now+dt.timedelta(hours=2))["entry_integrity_issues"],0)
    def test_changed_identity_detected_without_rewriting_frozen_prediction(self):
        self.put(self.folder/"index.json",{"races":[{"race_id":self.rid,"file":"r.json","identity_sha256":"new","sales_close_at":"2026-11-25T10:00:00+09:00"}]})
        p=self.base/"micro_forward/snapshots"/(self.rid+".json")
        self.put(p,{"identity_sha256":"old"})
        self.assertEqual(inspect(self.root,self.now)["entry_integrity_details"],[{"race_id":self.rid,"reason":"frozen_identity_changed"}])
        self.assertEqual(json.loads(p.read_text())["identity_sha256"],"old")
    def test_closed_not_missing(self):
        h=inspect(self.root,self.now+dt.timedelta(hours=2))
        self.assertEqual(h["mrt_open"],0)
        self.assertEqual(h["fusion_open_missing"],0)
if __name__=="__main__":unittest.main()
