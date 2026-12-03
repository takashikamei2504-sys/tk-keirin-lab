import unittest
from datetime import datetime,timedelta,timezone
from itertools import permutations
from shadow import predict

class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,4,1,0,tzinfo=timezone.utc)
        self.rid="202612047401"
        self.roster={str(i):str(10000+i) for i in range(1,8)}
        self.proto=["p","m","e"]
        self.s={"race_id":self.rid,"identity_sha256":"identity","roster":self.roster,
                "protocol_id":"p","model_sha256":"m","engine_sha256":"e",
                "frozen":True,"pre_race":True,"field_size":7,
                "generated_at":(self.now-timedelta(hours=1)).isoformat(),
                "original_generated_at":(self.now-timedelta(hours=2)).isoformat(),
                "sales_close_at":(self.now+timedelta(minutes=13)).isoformat(),
                "methods":{"A_original":[{"cars":[1,2,3],"allocation_score":.12},{"cars":[2,1,3],"allocation_score":.04}]}}
        self.q={"schema":"tk-mrt-trifecta-quote/v1","state":"live","market":"trifecta","pool":"all",
                "race_id":self.rid,"roster":self.roster,"identity_sha256":"identity",
                "captured_at":(self.now-timedelta(minutes=1)).isoformat(),
                "published_at":(self.now-timedelta(minutes=2)).isoformat(),
                "sales_close_at":self.s["sales_close_at"],
                "odds":{"-".join(t):150 for t in permutations(self.roster,3)}}
        self.history=[{"race_id":str(i),"date":f"2026120{1+i%3}","protocol":self.proto,
                       "result_observed_at":"2026-12-03T12:00:00+00:00","field_size":7,
                       "result_source":"daily","tickets":[{"score":.12,"hit":int(i%4==0)},{"score":.04,"hit":int(i%5==0)}]} for i in range(120)]

    def test_probability_sum(self):
        p=predict(self.s,self.q,self.history,self.now)
        self.assertTrue(p["paper_only"])
        self.assertFalse(p["automatic_promotion"])
        for key in ("market","value_fusion","two_stage_fusion"):
            self.assertAlmostEqual(sum(x[key] for x in p["candidates"])+p["outside"][key],1)
        self.assertEqual(p["training_races"],120)

    def test_late_generation_rejected(self):
        with self.assertRaisesRegex(ValueError,"outside_capture_window"):
            predict(self.s,self.q,self.history,self.now+timedelta(minutes=4))

    def test_incomplete_market_rejected(self):
        del self.q["odds"]["1-2-3"]
        with self.assertRaisesRegex(ValueError,"quote_incomplete"):
            predict(self.s,self.q,self.history,self.now)

    def test_future_result_rejected(self):
        for r in self.history:
            r["result_observed_at"]="2026-12-04T00:00:00+00:00"
        with self.assertRaisesRegex(ValueError,"insufficient_training"):
            predict(self.s,self.q,self.history,self.now)

    def test_extended_capture_window(self):
        earlier=self.now-timedelta(minutes=4)
        self.q["captured_at"]=(earlier-timedelta(minutes=1)).isoformat()
        self.q["published_at"]=(earlier-timedelta(minutes=2)).isoformat()
        p=predict(self.s,self.q,self.history,earlier)
        self.assertEqual(p["capture_protocol"],"micro-value-capture-v2")
        self.assertEqual(p["quote_published_at"],self.q["published_at"])

    def test_too_early_rejected(self):
        with self.assertRaisesRegex(ValueError,"outside_capture_window"):
            predict(self.s,self.q,self.history,self.now-timedelta(minutes=8))

    def test_quote_stale_at_cutoff_rejected(self):
        self.q["published_at"]=(self.now-timedelta(minutes=18)).isoformat()
        with self.assertRaisesRegex(ValueError,"quote_stale_at_cutoff"):
            predict(self.s,self.q,self.history,self.now)

    def test_identity_rejected(self):
        self.q["identity_sha256"]="changed"
        with self.assertRaisesRegex(ValueError,"quote_identity"):
            predict(self.s,self.q,self.history,self.now)

if __name__=="__main__":
    unittest.main()
