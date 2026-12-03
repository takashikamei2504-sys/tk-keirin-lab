import hashlib
import io
import json
import unittest
import zipfile
from datetime import timedelta
import test_shadow
from shadow import digest,predict
from publication import verify_archive,REPO_ID,BRANCH

class PublicationTest(unittest.TestCase):
    def setUp(self):
        fixture=test_shadow.ShadowTest()
        fixture.setUp()
        self.plan=predict(fixture.s,fixture.q,fixture.history,fixture.now)
        self.plan["payload_sha256"]=digest(self.plan)
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,"w") as z:
            z.writestr(fixture.rid+".json",json.dumps(self.plan))
        self.archive=buffer.getvalue()
        self.metadata={"id":123,"name":"micro-value-shadow-456","expired":False,
                       "digest":"sha256:"+hashlib.sha256(self.archive).hexdigest(),
                       "created_at":(fixture.now+timedelta(seconds=10)).isoformat(),
                       "workflow_run":{"id":456,"repository_id":REPO_ID,"head_repository_id":REPO_ID,"head_branch":BRANCH,"head_sha":"abc"}}
    def test_valid(self):
        self.assertEqual(verify_archive(self.metadata,self.archive,self.plan,{"abc"})["artifact_id"],123)
    def test_tampered_zip(self):
        with self.assertRaisesRegex(ValueError,"artifact_digest"):
            verify_archive(self.metadata,self.archive+b"x",self.plan,{"abc"})
    def test_untrusted_commit(self):
        with self.assertRaisesRegex(ValueError,"untrusted_workflow"):
            verify_archive(self.metadata,self.archive,self.plan,{"def"})
    def test_late_publication(self):
        self.metadata["created_at"]="2026-12-04T10:00:00+00:00"
        with self.assertRaisesRegex(ValueError,"late_publication"):
            verify_archive(self.metadata,self.archive,self.plan,{"abc"})
    def test_mismatched_plan(self):
        self.plan["training_races"]+=1
        del self.plan["payload_sha256"]
        self.plan["payload_sha256"]=digest(self.plan)
        with self.assertRaisesRegex(ValueError,"artifact_plan_mismatch"):
            verify_archive(self.metadata,self.archive,self.plan,{"abc"})

if __name__=="__main__":
    unittest.main()
