import unittest
from datetime import datetime,timedelta,timezone
from check_schedule import should_dispatch

class ScheduleGateTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,4,0,0,tzinfo=timezone.utc)
    def report(self,start,end):
        return {"races":[{"window_start":(self.now+timedelta(minutes=start)).isoformat(),
                          "window_end":(self.now+timedelta(minutes=end)).isoformat()}]}
    def test_active(self):
        self.assertTrue(should_dispatch(self.report(-1,7),self.now))
    def test_startup_lead(self):
        self.assertTrue(should_dispatch(self.report(3,11.5),self.now))
    def test_too_early(self):
        self.assertFalse(should_dispatch(self.report(4,12.5),self.now))
    def test_elapsed(self):
        self.assertFalse(should_dispatch(self.report(-10,-1),self.now))
    def test_empty(self):
        self.assertFalse(should_dispatch({"races":[]},self.now))
if __name__=="__main__":
    unittest.main()
