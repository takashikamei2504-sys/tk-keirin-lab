import json, subprocess, tempfile, unittest
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from micro_select_view import EvidenceAPI, github_read, guard_existing, RELEASE, RUNS, REPO_ID, SCHEMA

NOW=datetime(2026,12,23,0,0,tzinfo=timezone.utc)
RUN={"id":10,"head_sha":RELEASE,"conclusion":"success","status":"completed","updated_at":(NOW-timedelta(hours=1)).isoformat(),"run_attempt":1,"repository":{"id":REPO_ID},"head_repository":{"id":REPO_ID}}
ZIP=b"immutable archive data"
META={"id":100,"name":"micro-select-paper-10","expired":False,"expires_at":(NOW+timedelta(days=90)).isoformat(),"digest":"sha256:"+sha256(ZIP).hexdigest(),"workflow_run":{"id":10,"head_sha":RELEASE}}
LIST="actions/runs/10/artifacts?per_page=100"
ARCHIVE="actions/artifacts/100/zip"
class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.calls=[];self.run=dict(RUN);self.meta=[dict(META)]
    def request(self,path,binary=False):
        self.calls.append(path)
        if path==RUNS:return [{"workflow_runs":[self.run]}]
        if path==LIST:return [{"total_count":len(self.meta),"artifacts":self.meta}]
        if path==ARCHIVE:return ZIP
        raise AssertionError(path)
    def run_view(self):
        a=EvidenceAPI(self.root,self.request,NOW)
        a(RUNS);a(LIST)
        if self.meta:a(ARCHIVE,True)
        return a
    def test_warm_cache_only_fetches_live_run_list(self):
        self.run_view();self.assertEqual(self.calls,[RUNS,LIST,ARCHIVE])
        self.calls=[];a=self.run_view()
        self.assertEqual(self.calls,[RUNS]);self.assertEqual(a.hits,2)
    def test_rerun_invalidates_list_but_can_reuse_archive(self):
        self.run_view();self.calls=[]
        self.run["run_attempt"]=2
        self.run_view();self.assertEqual(self.calls,[RUNS,LIST])
    def test_corrupt_archive_is_refetched(self):
        self.run_view();self.calls=[]
        next((self.root/"zips").glob("*.zip")).write_bytes(b"corrupt")
        self.run_view();self.assertEqual(self.calls,[RUNS,ARCHIVE])
    def test_empty_completed_listing_is_reused(self):
        self.meta=[];self.run_view();self.calls=[];self.run_view();self.assertEqual(self.calls,[RUNS])
    def test_recent_empty_listing_is_not_cached(self):
        self.meta=[];self.run["updated_at"]=NOW.isoformat();self.run_view();self.calls=[];self.run_view()
        self.assertEqual(self.calls,[RUNS,LIST])
    def test_incomplete_list_raises(self):
        def request(path,binary=False):
            if path==LIST:return [{"total_count":1,"artifacts":[]}]
            return self.request(path,binary)
        a=EvidenceAPI(self.root,request,NOW);a(RUNS)
        with self.assertRaises(RuntimeError):a(LIST)
    def test_transient_api_retry(self):
        err=subprocess.CalledProcessError(1,["gh"],stderr=b"HTTP 503")
        result=subprocess.CompletedProcess(["gh"],0,stdout=b"[]")
        with patch("micro_select_view.subprocess.run",side_effect=[err,result]) as call,patch("micro_select_view.time.sleep"):
            self.assertEqual(github_read(LIST),[]);self.assertEqual(call.call_count,2)
    def test_access_error_fails_without_retry_or_partial_output(self):
        err=subprocess.CalledProcessError(1,["gh"],stderr=b"HTTP 403 Resource not accessible")
        with patch("micro_select_view.subprocess.run",side_effect=err) as call,patch("micro_select_view.time.sleep"):
            with self.assertRaises(RuntimeError):github_read(LIST)
            self.assertEqual(call.call_count,1)
    def test_rate_limit_retry_exhaustion_fails_closed(self):
        err=subprocess.CalledProcessError(1,["gh"],stderr=b"HTTP 403 API rate limit exceeded")
        with patch("micro_select_view.subprocess.run",side_effect=err) as call,patch("micro_select_view.time.sleep"):
            with self.assertRaises(RuntimeError):github_read(LIST)
            self.assertEqual(call.call_count,3)
    def test_guard_prevents_lost_authenticated_ids_even_if_count_grows(self):
        old=self.root/"old";new=self.root/"new"
        def publish(root,ids):
            (root/"days").mkdir(parents=True,exist_ok=True)
            (root/"summary.json").write_text(json.dumps({"schema":SCHEMA,"release":RELEASE,"authenticated_publications":len(ids),"days":{"20261222":{}}}))
            (root/"days/20261222.json").write_text(json.dumps({"races":[{"race_id":x} for x in ids]}))
        publish(old,["202612222401"]);publish(new,["202612222402","202612222403"])
        with self.assertRaises(RuntimeError):guard_existing(new,old)
        publish(new,["202612222401","202612222403"]);guard_existing(new,old)
if __name__=="__main__":unittest.main()
