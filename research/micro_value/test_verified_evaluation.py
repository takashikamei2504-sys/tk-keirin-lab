import hashlib
import io
import json
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import Counter
from datetime import timedelta
import test_shadow
from shadow import predict,digest
from verified_evaluation import authenticated_plans,evaluate,api,PRODUCER,BRANCH,REPO_ID
from unittest.mock import patch
import subprocess

SHA="a"*40

class VerifiedEvaluationTest(unittest.TestCase):
    def setUp(self):
        f=test_shadow.ShadowTest()
        f.setUp()
        self.plan=predict(f.s,f.q,f.history,f.now)
        self.plan["payload_sha256"]=digest(self.plan)
        self.run={"id":456,"head_sha":SHA,"head_branch":BRANCH,"path":PRODUCER,"conclusion":"success",
                  "repository":{"id":REPO_ID},"head_repository":{"id":REPO_ID}}
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr(f.rid+".json",json.dumps(self.plan))
        self.archive=b.getvalue()
        self.meta={"id":123,"name":"micro-value-shadow-456","expired":False,
                   "digest":"sha256:"+hashlib.sha256(self.archive).hexdigest(),
                   "created_at":(f.now+timedelta(seconds=10)).isoformat(),
                   "workflow_run":{"id":456,"repository_id":REPO_ID,"head_repository_id":REPO_ID,"head_branch":BRANCH,"head_sha":SHA}}
    def request(self,path,**kwargs):
        if path.startswith("actions/runs?"):
            return [{"workflow_runs":[self.run]}]
        if path=="actions/runs/456/artifacts?per_page=100":
            return [{"artifacts":[self.meta]}]
        if path=="actions/artifacts/123/zip":
            return self.archive
        raise AssertionError(path)
    def test_authenticated(self):
        plans,failures=authenticated_plans({SHA},self.request)
        self.assertEqual(len(plans),1)
        self.assertFalse(failures)
    def test_explicit_branch_filter(self):
        plans,_=authenticated_plans({SHA},self.request,branches=("research/micro-value-shadow-v2",))
        self.assertFalse(plans)
    def test_retry_transient_read(self):
        response=subprocess.CompletedProcess([],0,stdout=b'{"ok":true}',stderr=b'')
        err=subprocess.CalledProcessError(1,[],stderr=b'HTTP 503')
        with patch("verified_evaluation.subprocess.run",side_effect=[err,response]) as run,patch("verified_evaluation.time.sleep"):
            self.assertEqual(api("actions/runs?branch=fixture"),{"ok":True})
        self.assertEqual(run.call_count,2)
        self.assertIn("actions/workflows/micro-value-shadow-probe.yml/runs?",run.call_args.args[0][2])
    def test_no_retry_permanent_read(self):
        with patch("verified_evaluation.subprocess.run",side_effect=subprocess.CalledProcessError(1,[],stderr=b'HTTP 401')) as run,patch("verified_evaluation.time.sleep"):
            with self.assertRaises(subprocess.CalledProcessError):
                api("actions/runs?branch=fixture")
        self.assertEqual(run.call_count,1)
    def test_unknown_workflow(self):
        self.run["path"]=".github/workflows/untrusted.yml"
        plans,_=authenticated_plans({SHA},self.request)
        self.assertFalse(plans)
    def test_late_archive(self):
        self.meta["created_at"]="2026-12-04T10:00:00+00:00"
        plans,failures=authenticated_plans({SHA},self.request)
        self.assertFalse(plans)
        self.assertEqual(failures["late_publication"],1)
    def test_wrong_hash(self):
        self.archive+=b"x"
        plans,failures=authenticated_plans({SHA},self.request)
        self.assertFalse(plans)
        self.assertEqual(failures["artifact_digest"],1)
    def live_fixture(self):
        rid=self.plan["race_id"]
        return {"schema":"tk-mrt-results/v1","date":"2026-12-04","results":[
            {"race_id":rid,"roster":self.plan["roster"],"status":"final",
             "checked_at":"2026-12-04T01:30:00+00:00","payouts":{"1-2-3":1000},
             "ranks":{"1":1,"2":2,"3":3}}]}
    def test_live_result_fallback(self):
        plans,failures=authenticated_plans({SHA},self.request)
        with TemporaryDirectory() as tmp:
            r=evaluate(Path(tmp),plans,failures,lambda day:self.live_fixture())
        self.assertEqual(r["total"]["races"],1)
        self.assertEqual(r["result_sources"],{"railway":1})
    def test_live_wrong_date(self):
        plans,failures=authenticated_plans({SHA},self.request)
        payload=self.live_fixture()
        payload["date"]="2026-12-03"
        with TemporaryDirectory() as tmp:
            r=evaluate(Path(tmp),plans,failures,lambda day:payload)
        self.assertEqual(r["total"]["races"],0)
        self.assertEqual(r["exclusions"]["live_result_source_result_schema"],1)
    def test_github_final_preferred(self):
        plans,failures=authenticated_plans({SHA},self.request)
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"data/mrt/2026-12-04/results.json"
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps(self.live_fixture()))
            def unexpected(day):
                raise AssertionError("unexpected live request")
            r=evaluate(Path(tmp),plans,failures,unexpected)
        self.assertEqual(r["result_sources"],{"github":1})
    def test_canonical_result_fallback(self):
        plans,failures=authenticated_plans({SHA},self.request)
        with TemporaryDirectory() as tmp:
            r=evaluate(Path(tmp),plans,failures,lambda day:None,
                       lambda root,plan:self.live_fixture()["results"][0])
        self.assertEqual(r["total"]["races"],1)
        self.assertEqual(r["result_sources"],{"canonical":1})
    def test_canonical_pending_not_settled(self):
        plans,failures=authenticated_plans({SHA},self.request)
        with TemporaryDirectory() as tmp:
            r=evaluate(Path(tmp),plans,failures,lambda day:None,
                       lambda root,plan:{"status":"pending"})
        self.assertEqual(r["total"]["races"],0)
        self.assertEqual(r["exclusions"]["result_not_final"],1)
    def test_canonical_invalid_identity(self):
        plans,failures=authenticated_plans({SHA},self.request)
        result=self.live_fixture()["results"][0]
        result["race_id"]="202612040001"
        with TemporaryDirectory() as tmp:
            r=evaluate(Path(tmp),plans,failures,lambda day:None,lambda root,plan:result)
        self.assertEqual(r["total"]["races"],0)
        self.assertEqual(r["exclusions"]["result_identity"],1)
    def test_public_race_details(self):
        plans,failures=authenticated_plans({SHA},self.request)
        with TemporaryDirectory() as tmp:
            r=evaluate(Path(tmp),plans,failures,lambda day:self.live_fixture())
        detail=r["race_details"][0]
        self.assertEqual(detail["status"],"settled")
        self.assertEqual(detail["winning"],"1-2-3")
        self.assertEqual(detail["payout_yen"],1000)
        self.assertEqual(detail["paper"],r["rows"][0]["paper"])
        self.assertNotIn("roster",detail)
        self.assertNotIn("raw_score",detail["candidates"][0])
        self.assertEqual(len(detail["candidates"]),len(self.plan["candidates"]))
    def test_public_pending_does_not_guess_result(self):
        plans,failures=authenticated_plans({SHA},self.request)
        with TemporaryDirectory() as tmp:
            r=evaluate(Path(tmp),plans,failures)
        detail=r["race_details"][0]
        self.assertEqual(detail["status"],"pending")
        self.assertNotIn("winning",detail)
        self.assertNotIn("paper",detail)
    def test_empty_allowlist(self):
        with self.assertRaisesRegex(ValueError,"invalid_commit_allowlist"):
            authenticated_plans(set(),self.request)
if __name__=="__main__":
    unittest.main()
