import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import audit


def outcome(stake, payout):
    return dict(stake_yen=stake, payout_yen=payout, net_yen=payout-stake,
                hit=payout > 0, gami=0 < payout < stake)


def row(day, suffix, stake, payout):
    return dict(race_id=day.replace('-', '') + suffix, date=day,
                A_original=outcome(10000, payout), A_odds=outcome(stake, payout))


def fixture():
    rows = [row('2026-12-03', '3501', 5000, 4000),
            row('2026-12-03', '3502', 7000, 0),
            row('2026-12-04', '3501', 8999, 10000),
            row('2026-12-04', '3502', 9000, 20000)]
    return dict(schema=audit.SCHEMA, historical_replay_included=False,
                checked_at='2026-12-10T00:00:00Z', trials={'fixture': {'rows': rows}})


class AuditTest(unittest.TestCase):
    def test_totals_and_bands(self):
        a = audit.report(fixture())['trials']['fixture']['all']
        self.assertEqual(a['all']['A_odds']['stake'], 29999)
        self.assertEqual(a['all']['A_odds']['payout'], 34000)
        self.assertEqual(a['all']['A_odds']['gami'], 1)
        self.assertEqual(a['outside_mid_band_exploratory']['A_odds']['races'], 2)
        self.assertEqual([b['metrics']['A_odds']['races'] for b in a['bands']], [0, 1, 2, 1])

    def test_dates_and_research_flags(self):
        a = audit.report(fixture())
        self.assertFalse(a['automatic_promotion'])
        self.assertFalse(a['independent_holdout'])
        self.assertTrue(a['paper_only'])
        self.assertEqual(a['trials']['fixture']['early']['all']['A_original']['races'], 2)
        self.assertEqual(a['trials']['fixture']['later']['all']['A_original']['races'], 2)

    def test_highest_payout_exclusion(self):
        a = audit.report(fixture())['trials']['fixture']['all']['all']['A_odds']
        self.assertAlmostEqual(a['roi_excluding_largest_payout_race'], 14000/20999*100)

    def test_empty_or_zero_stake(self):
        self.assertIsNone(audit.stats([], 'A_odds')['roi'])
        self.assertIsNone(audit.stats([row('2026-12-03','3503',0,0)], 'A_odds')['roi'])

    def test_reject_invalid_source(self):
        for key,value in [('schema','wrong'),('historical_replay_included',True)]:
            a = fixture(); a[key] = value
            with self.assertRaises(ValueError): audit.report(a)

    def test_reject_duplicate_and_bad_date(self):
        for kind in ('duplicate','date'):
            a = fixture(); rows = a['trials']['fixture']['rows']
            if kind == 'duplicate': rows.append(copy.deepcopy(rows[0]))
            else: rows[0]['date'] = '2026-12-02'
            with self.assertRaises(ValueError): audit.report(a)

    def test_reject_inconsistent_settlement(self):
        for key,value in [('gami',False),('net_yen',0),('stake_yen',True),('hit',False)]:
            a = fixture(); a['trials']['fixture']['rows'][0]['A_odds'][key] = value
            with self.assertRaises(ValueError): audit.report(a)

    def test_cli_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp, out = Path(tmp)/'input.json', Path(tmp)/'output.json'
            inp.write_text(json.dumps(fixture()), encoding='utf-8')
            cmd = [sys.executable, str(Path(audit.__file__)), '--input', str(inp), '--out', str(out)]
            subprocess.run(cmd, check=True, capture_output=True)
            first = out.read_bytes()
            self.assertEqual(len(json.loads(first)['source_sha256']),64)
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode,0)
            self.assertEqual(out.read_bytes(),first)


if __name__ == '__main__':
    unittest.main()
