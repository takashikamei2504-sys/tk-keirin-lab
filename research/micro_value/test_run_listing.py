import unittest
from datetime import datetime, timezone
from run_listing import complete_run_pages

class RunListingTest(unittest.TestCase):
    def test_jst_start_and_daily_pagination(self):
        calls = []
        def fetch(path, paginate):
            self.assertTrue(paginate)
            calls.append(path.split("created=")[1])
            return [{"total_count": 2, "workflow_runs": [{"id": len(calls)*10}]},
                    {"total_count": 2, "workflow_runs": [{"id": len(calls)*10+1}]}]
        pages = complete_run_pages("actions/runs?status=success", fetch, "20261204",
                                   datetime(2026, 12, 5, 0, tzinfo=timezone.utc))
        self.assertEqual(calls, ["2026-12-03", "2026-12-04", "2026-12-05"])
        self.assertEqual(len(pages), 6)

    def test_truncation_fails_closed(self):
        for total in (2, 1000, 1001):
            with self.subTest(total=total), self.assertRaisesRegex(ValueError, "history_listing_incomplete"):
                complete_run_pages("actions/runs?status=success",
                    lambda *a, **k: [{"total_count": total, "workflow_runs": [{"id": 1}]}],
                    "20261204", datetime(2026, 12, 3, 18, tzinfo=timezone.utc))

    def test_empty_day_is_valid(self):
        self.assertEqual(len(complete_run_pages("actions/runs?status=success",
            lambda *a, **k: [{"total_count": 0, "workflow_runs": []}],
            "20261204", datetime(2026, 12, 3, 18, tzinfo=timezone.utc))), 1)
