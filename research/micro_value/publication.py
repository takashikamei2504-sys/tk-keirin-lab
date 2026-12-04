"""Convert authenticated GitHub Actions artifact evidence into a receipt.

The caller must retrieve metadata from GitHub's authenticated API and
download the corresponding archive directly. Never trust local metadata
supplied by a prediction producer. No network or production writes here.
"""
import hashlib
import io
import json
import re
import zipfile
from audit import timestamp
from shadow import digest,VERSION

BRANCH="research/micro-value-calibration"
ALLOWED_BRANCHES=(BRANCH,"research/micro-value-shadow-v1","research/micro-value-shadow-v2")
REPO_ID=1440780076

def verify_archive(metadata,archive,plan,allowed_commits):
    if not allowed_commits:
        raise ValueError("missing_commit_allowlist")
    run=metadata["workflow_run"]
    if (run["repository_id"]!=REPO_ID or run["head_repository_id"]!=REPO_ID or
        run["head_branch"] not in ALLOWED_BRANCHES or run["head_sha"] not in allowed_commits):
        raise ValueError("untrusted_workflow")
    if metadata["expired"] is not False or metadata["name"]!="micro-value-shadow-"+str(run["id"]):
        raise ValueError("artifact_identity")
    if len(archive)>20_000_000 or metadata["digest"]!="sha256:"+hashlib.sha256(archive).hexdigest():
        raise ValueError("artifact_digest")
    rid=plan["race_id"]
    if not re.fullmatch(r"\d{12}",rid) or plan.get("schema")!=VERSION:
        raise ValueError("invalid_plan")
    body={k:v for k,v in plan.items() if k!="payload_sha256"}
    if plan.get("payload_sha256")!=digest(body):
        raise ValueError("plan_digest_mismatch")
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        files=[x for x in z.infolist() if x.filename==rid+".json"]
        if len(files)!=1 or files[0].file_size>1_000_000:
            raise ValueError("artifact_plan_missing_or_duplicate")
        archived=json.loads(z.read(files[0]))
    if archived!=plan:
        raise ValueError("artifact_plan_mismatch")
    published=timestamp(metadata["created_at"])
    if not timestamp(plan["generated_at"])<=published<=timestamp(plan["decision_cutoff"]):
        raise ValueError("late_publication")
    return {"race_id":rid,"payload_sha256":plan["payload_sha256"],
            "published_at":published.isoformat(),"artifact_id":metadata["id"],
            "artifact_digest":metadata["digest"],"workflow_run_id":run["id"],
            "head_sha":run["head_sha"],"source":"authenticated_github_artifact"}
