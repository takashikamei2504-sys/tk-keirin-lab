import unittest
from render_report import render

class RenderReportTest(unittest.TestCase):
    def fixture(self):
        return {"paper_only":True,"automatic_promotion":False,"authenticated_publications":0,
                "total":{"races":0,"metrics":{},"paper":{}},"by_date":{},"exclusions":{}}
    def test_empty_is_not_zero_return(self):
        page=render(self.fixture())
        self.assertIn("未集計",page)
        self.assertNotIn("0.00%",page)
        self.assertIn("viewport",page)
    def test_escape(self):
        d=self.fixture()
        d["exclusions"]={"<script>alert(1)</script>":1}
        self.assertNotIn("<script>",render(d))
        self.assertIn("&lt;script&gt;",render(d))
    def test_invalid_report(self):
        d=self.fixture()
        d["automatic_promotion"]=True
        with self.assertRaises(ValueError):
            render(d)
    def test_metrics(self):
        d=self.fixture()
        d["authenticated_publications"]=1
        d["total"]={"races":1,"metrics":{"market":{"log_loss":1.23456,"brier":.2}},
                    "paper":{"value_fusion":{"eligible_races":1,"roi_percent":0.0,"net_yen":-100}}}
        self.assertIn("1.23456",render(d))
        self.assertIn("0.00%",render(d))
if __name__=="__main__":
    unittest.main()
