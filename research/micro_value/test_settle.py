import unittest
from datetime import timedelta
import test_shadow
from shadow import predict,digest
from settle import settle

class SettlementTest(unittest.TestCase):
    def setUp(self):
        fixture=test_shadow.ShadowTest()
        fixture.setUp()
        self.plan=predict(fixture.s,fixture.q,fixture.history,fixture.now)
        self.plan["payload_sha256"]=digest(self.plan)
        self.result={"race_id":fixture.rid,"roster":fixture.roster,"status":"final",
                     "checked_at":(fixture.now+timedelta(minutes=30)).isoformat(),
                     "payouts":{"1-2-3":1000},"ranks":{"1":1,"2":2,"3":3}}
        self.receipt={"race_id":fixture.rid,"payload_sha256":self.plan["payload_sha256"],
                      "published_at":(fixture.now+timedelta(seconds=30)).isoformat()}
    def test_valid_settlement(self):
        r=settle(self.plan,self.result,self.receipt)
        self.assertFalse(r["outside_hit"])
        self.assertGreater(r["metrics"]["value_fusion"]["log_loss"],0)
    def test_outside_outcome(self):
        self.result["payouts"]={"3-2-1":2000}
        self.result["ranks"]={"3":1,"2":2,"1":3}
        self.assertTrue(settle(self.plan,self.result,self.receipt)["outside_hit"])
    def test_no_receipt(self):
        with self.assertRaisesRegex(ValueError,"publication_unverified"):
            settle(self.plan,self.result)
    def test_late_receipt(self):
        self.receipt["published_at"]=self.result["checked_at"]
        with self.assertRaisesRegex(ValueError,"late_publication"):
            settle(self.plan,self.result,self.receipt)
    def test_tampering(self):
        self.plan["candidates"][0]["value_fusion"]=.99
        with self.assertRaisesRegex(ValueError,"plan_digest_mismatch"):
            settle(self.plan,self.result,self.receipt)
    def test_ambiguous(self):
        self.result["payouts"]["2-1-3"]=1000
        with self.assertRaisesRegex(ValueError,"ambiguous_result"):
            settle(self.plan,self.result,self.receipt)
    def test_paper_settlement(self):
        r=settle(self.plan,self.result,self.receipt)
        self.assertEqual(set(r["paper"]),{"value_fusion","two_stage_fusion"})
        for model,record in r["paper"].items():
            expected=[x for x in self.plan["candidates"] if x[model]*x["quoted_odds"]>=1.2]
            self.assertEqual(record["stake_yen"],100*len(expected))
            self.assertEqual(record["payout_yen"],1000 if any(x["cars"]=="1-2-3" for x in expected) else 0)
    def test_invalid_paper_quote(self):
        self.plan["candidates"][0]["quoted_odds"]=0
        del self.plan["payload_sha256"]
        self.plan["payload_sha256"]=digest(self.plan)
        self.receipt["payload_sha256"]=self.plan["payload_sha256"]
        with self.assertRaisesRegex(ValueError,"invalid_paper_quote"):
            settle(self.plan,self.result,self.receipt)
    def test_wrong_rider(self):
        self.result["roster"]=dict(self.result["roster"],**{"1":"wrong"})
        with self.assertRaisesRegex(ValueError,"result_identity"):
            settle(self.plan,self.result,self.receipt)
if __name__=="__main__":
    unittest.main()
