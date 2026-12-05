import json,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from coverage_report import build,evidence_for_day,run_evidence,SHA

class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.folder=self.root/"data/mrt_research/micro_forward/snapshots"
        self.folder.mkdir(parents=True)
        self.at=datetime(2026,12,4,1,0,tzinfo=timezone.utc)
        self.ids=["20261204740"+str(i) for i in range(1,7)]
        (self.folder.parent/"view_index.json").write_text(json.dumps({"schema":"tk-mrt-micro-view-index/v1","race_ids":self.ids}))
        for i,minutes in enumerate([5,13,30,4,4]):
            d={"race_id":self.ids[i],"frozen":True,"pre_race":True,"protocol_id":"p","model_sha256":"m","engine_sha256":"e","sales_close_at":(self.at+timedelta(minutes=minutes)).isoformat()}
            (self.folder/(self.ids[i]+".json")).write_text(json.dumps(d))
        self.plans={self.ids[0]:({"paper_protocol":"micro-value-paper-v1","candidates":[{"quoted_odds":10,"value_fusion":.01,"two_stage_fusion":.2}]},{})}
        self.details=[{"race_id":self.ids[0],"status":"settled"}]
    def test_daily_pagination(self):
        def request(path,paginate=False):
            self.assertTrue(paginate)
            return [{"total_count":2,"workflow_runs":[{"id":1,"head_sha":SHA}]},{"total_count":2,"workflow_runs":[{"id":2,"head_sha":SHA}]}]
        self.assertEqual([r["id"] for r in run_evidence(request,"20261204")],[1,2])
    def test_states(self):
        result=build(self.root,self.plans,self.details,self.at,[])
        self.assertEqual(result["known_races"],6)
        self.assertEqual(result["counts"],{"saved":1,"window_open":1,"upcoming":1,"expired_no_generation_step":2,"snapshot_missing":1})
        self.assertEqual(result["closed_windows"],3)
        self.assertAlmostEqual(result["verified_save_rate"],100/3)
        self.assertEqual(result["paper_no_selection"],{"value_fusion":1,"two_stage_fusion":0})
        self.assertEqual(result["settled_per_saved"],100)
    def test_evidence_missing_is_not_no_run(self):
        r=build(self.root,self.plans,self.details,self.at,None)
        self.assertEqual(r["counts"]["expired_run_evidence_unavailable"],2)
        self.assertFalse(r["run_evidence_available"])
    def test_overlap_is_not_proof(self):
        step={"run_id":123,"started_at":(self.at-timedelta(minutes=15)).isoformat(),"completed_at":(self.at-timedelta(minutes=10)).isoformat()}
        r=build(self.root,self.plans,self.details,self.at,[step])
        self.assertEqual(r["counts"]["expired_attempt_unverified"],2)
        self.assertEqual(r["generation_lower_bound"],1)
    def test_publication_buffer_is_not_expired(self):
        r=build(self.root,self.plans,self.details,self.at+timedelta(minutes=2),[])
        self.assertEqual(r["counts"]["publication_buffer"],1)
    def test_missing_catalog(self):
        (self.folder.parent/"view_index.json").unlink()
        r=build(self.root,self.plans,self.details,self.at,[])
        self.assertEqual(r["scope"],"catalog_unavailable_local_only")
        self.assertEqual(r["known_races"],5)
if __name__=="__main__":unittest.main()
