import unittest
from cross_audit import same_race_trim, summarize, day_ci
def result(s,p):
    return {"stake_yen":s,"payout_yen":p,"net_yen":p-s,"hit":p>0,"gami":0<p<s}
def row(i,a,b):
    return {"race_id":f"2026120{i+1}3501","date":f"2026-12-0{i+1}","A_original":result(100,a),"A_odds":result(100,b)}
class CrossTest(unittest.TestCase):
    def test_common_peak(self):
        rows=[row(0,600,0),row(1,0,500),row(2,200,100)]
        self.assertEqual([r["race_id"] for r in same_race_trim(rows,1)], [rows[1]["race_id"],rows[2]["race_id"]])
        s=summarize(rows,6)
        self.assertEqual(s["coverage_percent"],50)
        self.assertAlmostEqual(s["same_race_trim"]["1"]["A_original"],100)
        self.assertAlmostEqual(s["same_race_trim"]["1"]["A_odds"],300)
        self.assertIsNone(s["same_race_trim"]["3"]["A_original"])
    def test_split(self):
        s=summarize([row(0,100,200),row(3,200,100)],2)
        self.assertEqual(s["early"]["n"],1)
        self.assertEqual(s["later"]["n"],1)
        self.assertEqual(s["later"]["A_odds"],100)
        self.assertTrue(s["small_sample"])
    def test_bootstrap(self):
        rows=[row(i,100,120) for i in range(5)]
        self.assertIsNone(day_ci(rows[:4]))
        self.assertEqual(day_ci(rows)["paired_delta_pp"],[20,20])
        self.assertEqual(day_ci(rows),day_ci(rows))
if __name__=="__main__":unittest.main()
