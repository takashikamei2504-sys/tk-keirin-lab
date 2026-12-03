import unittest
from datetime import timedelta
from test_shadow import ShadowTest
from shadow import predict,digest
from settle import settle

class SettlementTest(unittest.TestCase):
    def setUp(self):
        fixture=ShadowTest()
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
    def test_wrong_rider(self):
        self.result["roster"]=dict(self.result["roster"],**{"1":"wrong"})
        with self.assertRaisesRegex(ValueError,"result_identity"):
            settle(self.plan,self.result,self.receipt)
if __name__=="__main__":
    unittest.main()
