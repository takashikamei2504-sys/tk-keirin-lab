import itertools
import unittest

import numpy as np
from cards import MARKETS
from refunds import extract
from study import payouts, detail, stat


class BoxStudyTests(unittest.TestCase):
    def test_all_rank_boxes_settle_like_six_individual_tickets(self):
        for n, market in itertools.product((7, 9), MARKETS):
            k = 3 if market == "3連単" else 2
            combos = list(itertools.permutations(range(1, n + 1), k))
            riders = [{"car": i} for i in range(1, n + 1)]
            rows = [
                {"riders": riders, "payouts": {market: (combo, 370)}}
                for combo in combos
            ]
            ranks, settled = payouts(rows, market)
            for j, (basis, rank) in enumerate(ranks):
                cars = [i + 1 for i in rank]
                tickets = set(
                    itertools.combinations(cars, 2)
                    if market == "2車複"
                    else itertools.permutations(cars, k)
                )
                self.assertEqual(len(tickets), 6)
                for i, combo in enumerate(combos):
                    pick = tuple(sorted(combo)) if market == "2車複" else combo
                    self.assertEqual(settled[i, j], 370 if pick in tickets else 0)

    def test_remove_payout_keeps_stake_and_correct_drawdown(self):
        pay = np.array([0, 0, 3000, 0, 0, 0])[:, None]
        self.assertEqual(stat(pay)[0], 0)
        result = detail(
            np.arange(6), 0, np.array([20240101] * 3 + [20240102] * 3), pay, 6
        )
        self.assertEqual(result["上位1%除外"], 0)
        self.assertEqual(result["収支"], -600)
        self.assertEqual(result["最大連敗"], 3)
        self.assertEqual(result["最大DD"], 1800)
        self.assertEqual(result["日末最大DD"], 1800)

    def test_quinella_refund_ignores_frame_and_wide(self):
        raw = """<p class="race"><a href="/racedetail/2420240101010001/">1R</a></p>
        <table class="refund_table"><tr><th>2<br>枠<br>連</th><td>複</td><td><dl><dt>1=4</dt><dd>800円</dd></dl></td>
        <th>2<br>車<br>連</th><td>複</td><td><dl><dt>1=7</dt><dd>1,230円<span>(3)</span></dd></dl></td></tr></table>"""
        self.assertEqual(extract(raw.encode()), {"2420240101010001": [[1, 7], 1230]})


if __name__ == "__main__":
    unittest.main()
