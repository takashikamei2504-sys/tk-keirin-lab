import copy
import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location("abyss_collapse_audit", Path(__file__).resolve().parents[2] / "scripts/abyss_collapse_audit.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)

def fixture():
    rid="202612142803"
    cars=list(range(1,8))
    players={str(c): {"rider_id":str(10000+c),"score":90-c,"B":10 if c==1 else 5,
                       "wins":5,"seconds":5,"thirds":5,"out":5} for c in cars}
    p={"race_id":rid,"identity_sha256":"fixture","pre_race":True,
       "entry_observed_at":"2026-12-14T09:00:00+09:00","generated_at":"2026-12-14T09:01:00+09:00",
       "sales_close_at":"2026-12-14T09:10:00+09:00","start_at":"2026-12-14T09:15:00+09:00",
       "input":{"race_id":rid,"date":rid[:8],"roster":cars,"lines":[[1,2,3],[4,5],[6,7]],
                "entry":{"players":players,"race_class":"A"}}}
    r={"race_id":rid,"status":"final","roster":{str(c):str(10000+c) for c in cars},
       "payouts":{"4-6-7":30000},"back":[1],"statuses":{}}
    return p,r,{"race_id":rid,"identity_sha256":"fixture"}

class CollapseAudit(unittest.TestCase):
    def test_valid_join(self):
        row=M.join(*fixture())
        self.assertEqual(row["field"],7)
        self.assertEqual(row["outcomes"]["B_out"],1)
        self.assertEqual(row["outcomes"]["B_proxy_top_correct"],1)
        self.assertEqual(row["outcomes"]["top_score_line_no_podium"],1)
        self.assertEqual(row["outcomes"]["different_line_12"],1)
        self.assertEqual(row["outcomes"]["three_distinct_lines"],0)
        self.assertEqual(row["outcomes"]["payout_ge_30000"],1)
        self.assertEqual(M.summarize([row])["rates"]["B_out"],1)
    def test_late_rejected(self):
        p,r,m=fixture()
        p["generated_at"]=p["sales_close_at"]
        with self.assertRaisesRegex(ValueError,"pre-close"): M.join(p,r,m)
    def test_roster_rejected(self):
        p,r,m=fixture()
        r["roster"]["1"]="wrong"
        with self.assertRaisesRegex(ValueError,"roster"): M.join(p,r,m)
    def test_invalid_lines_rejected(self):
        p,r,m=fixture()
        p["input"]["lines"]=[[1,2],[2,3,4,5,6,7]]
        with self.assertRaisesRegex(ValueError,"line partition"): M.join(p,r,m)
    def test_identity_rejected(self):
        p,r,m=fixture()
        m["identity_sha256"]="wrong"
        with self.assertRaisesRegex(ValueError,"manifest"): M.join(p,r,m)
    def test_missing_B_rejected(self):
        p,r,m=fixture()
        r["back"]=[]
        with self.assertRaisesRegex(ValueError,"B missing"): M.join(p,r,m)
    def test_invalid_result_rejected(self):
        p,r,m=fixture()
        r["payouts"]["4-7-6"]=10000
        with self.assertRaisesRegex(ValueError,"nonstandard"): M.join(p,r,m)
    def test_empty(self):
        self.assertIsNone(M.summarize([])["rates"]["B_out"])

    def test_compound_partition(self):
        row=M.join(*fixture())
        result=M.compound([row])
        self.assertEqual(sum(v["n"] for v in result["cells"].values()),1)
        self.assertEqual(sum(v["n"] for v in result["by_count"].values()),1)
        self.assertAlmostEqual(result["all"]["uniform_line_out_expected_rate"],4/35,places=6)
        self.assertEqual(result["all"]["counts"]["top_score_line_no_podium"],1)

    def test_compound_empty(self):
        r=M.compound([])
        self.assertEqual(len(r["cells"]),8)
        self.assertIsNone(r["all"]["uniform_line_out_expected_rate"])
        self.assertIsNone(r["all"]["line_out_observed_expected_ratio"])

    def test_forecast_fixed_split_and_no_test_label_leakage(self):
        row=M.join(*fixture())
        train=[copy.deepcopy(row) for _ in range(100)]
        test=[copy.deepcopy(row) for _ in range(30)]
        for i,r in enumerate(train):
            r["outcomes"]["payout_ge_10000"]=i%2
            r["outcomes"]["payout_ge_30000"]=i%3==0
        a=M.forecast_diagnostics(train,test)
        for r in test:
            r["outcomes"]["payout_ge_10000"]=0
            r["outcomes"]["payout_ge_30000"]=0
        b=M.forecast_diagnostics(train,test)
        for target in a:
            self.assertEqual(a[target]["status"],"exploratory")
            for model in a[target]["scores"]:
                self.assertEqual(a[target]["scores"][model]["mean_probability"],b[target]["scores"][model]["mean_probability"])
        self.assertEqual(M.forecast_diagnostics([],[])["payout_ge_10000"]["status"],"insufficient_sample")

if __name__ == "__main__":
    unittest.main()
