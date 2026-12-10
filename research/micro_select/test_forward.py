import unittest
from datetime import datetime,timedelta,timezone
from itertools import permutations
import copy
import forward as f

class ForwardTest(unittest.TestCase):
    def fixture(self):
        at=datetime(2026,12,11,3,0,tzinfo=timezone.utc);close=(at+timedelta(minutes=15)).isoformat()
        ts=[{"cars":[1,2,3],"yen":1000,"allocation_score":.2}]
        roster={str(i):str(100+i) for i in range(1,8)}
        base={"race_id":"202612113501","identity_sha256":"test","sales_close_at":close}
        s={**base,"schema":"tk-mrt-micro-forward/v1","roster":roster,"field_size":7,"race_class":"A","frozen":True,"pre_race":True,"original_generated_at":(at-timedelta(minutes=30)).isoformat(),"generated_at":(at-timedelta(minutes=25)).isoformat(),"model_sha256":"m","engine_sha256":"e","protocol_id":"p","methods":{"A_original":ts}}
        q={**base,"schema":"tk-mrt-trifecta-quote/v1","state":"live","market":"trifecta","pool":"all","roster":roster,"captured_at":(at-timedelta(minutes=2)).isoformat(),"published_at":(at-timedelta(minutes=3)).isoformat(),"odds":{"-".join(x):100 for x in permutations(roster,3)}}
        p={**base,"schema":"tk-mrt-odds-plan/v1","safety":{"paper_only":True},"policy":{"original_method":"A_original"},"quote_sha256":f.digest(q),"micro_generated_at":s["generated_at"],"micro_protocol_id":"p","comparison_protocol_id":"c","generated_at":(at-timedelta(minutes=1)).isoformat(),"tickets":ts,"stake_yen":1000,"original_stake_yen":1000}
        lines=[[1,2,3],[4,5],[6,7]]
        src={**base,"pre_race":True,"generated_at":s["original_generated_at"],"model_sha256":"m","engine_sha256":"e","lines":lines,"input":{"lines":lines,"roster":roster},"automatic":{"tickets":ts}}
        return s,q,p,src,at,"revision"
    def test_capture_settle(self):
        args=self.fixture();r=f.make_record(*args)
        self.assertTrue(r["methods"]["select_odds"]);self.assertFalse(r["methods"]["shape_odds"])
        f.verify_record(r,{"created_at":args[4].isoformat()},"revision")
        result={"status":"final","race_id":r["race_id"],"roster":r["roster"],"checked_at":(args[4]+timedelta(hours=1)).isoformat(),"ranks":{"1":1,"2":2,"3":3},"payouts":{"1-2-3":200}}
        row=f.settle(r,result)
        self.assertEqual(row["original"]["payout_yen"],2000)
        self.assertEqual(row["shape_odds"]["stake_yen"],0)
        self.assertEqual(f.summarize([row])["select_odds"]["roi"],200)
    def test_before_start_date(self):
        s,q,p,src,at,rev=self.fixture()
        s['race_id']='202612103501'
        with self.assertRaisesRegex(ValueError,'outside_registered_dates'):f.make_record(s,q,p,src,at-timedelta(days=1),rev)
    def test_late_capture(self):
        s,q,p,src,at,rev=self.fixture()
        with self.assertRaises(ValueError):f.make_record(s,q,p,src,at+timedelta(minutes=5),rev)
    def test_late_and_tampered_publication(self):
        args=self.fixture();r=f.make_record(*args)
        with self.assertRaises(ValueError):f.verify_record(r,{"created_at":(args[4]+timedelta(minutes=6)).isoformat()},"revision")
        r["features"]["line_count"]="99"
        with self.assertRaises(ValueError):f.verify_record(r,{"created_at":args[4].isoformat()},"revision")
    def test_quote_identity(self):
        s,q,p,src,at,rev=self.fixture();q["identity_sha256"]="wrong"
        with self.assertRaises(ValueError):f.make_record(s,q,p,src,at,rev)
if __name__=="__main__":unittest.main()
