import unittest
from collections import Counter
from fpl_ai.optimizer import optimize_transfers


class TransferLimits(unittest.TestCase):
    def setUp(self):
        positions = ['GK'] * 2 + ['DEF'] * 5 + ['MID'] * 5 + ['FWD'] * 3
        self.squad = [dict(id=i + 1, name=f'Owned {i}', team=f'C{i // 3}', position=pos,
                           price=5, price_tenths=50, selling_price_tenths=50,
                           gameweek_points={'15': 1, '16': 1}) for i, pos in enumerate(positions)]
        self.pool = self.squad + [dict(id=100 + i, name=f'Candidate {i}', team=f'N{i}', position=pos,
                                     price=5, price_tenths=50, gameweek_points={'15': 10-i/10, '16': 10-i/10})
                                 for i, pos in enumerate(positions)]

    def plan(self, free, used=0, chip=None, hits=False):
        return optimize_transfers(self.squad, self.pool, 0, free, used, [15, 16], chip, allow_hits=hits)

    def test_main_respects_remaining_allowance(self):
        for free, used in [(0, 0), (1, 0), (3, 0), (5, 2), (1, 2)]:
            with self.subTest(free=free, used=used):
                plan = self.plan(free, used)
                self.assertEqual(len(plan['transfers']), max(0, free-used))
                self.assertEqual(plan['hit_cost'], 0)

    def test_paid_moves_follow_main_prefix_and_cost_four(self):
        main, expanded = self.plan(1), self.plan(1, hits=True)
        self.assertEqual(main['transfers'], expanded['transfers'][:1])
        self.assertTrue(expanded['transfers'][1:])
        self.assertTrue(all(m['hit_cost'] == 4 for m in expanded['transfers'][1:]))
        self.assertEqual(len({m['in']['id'] for m in expanded['transfers']}), len(expanded['transfers']))
        self.assertFalse({m['in']['id'] for m in expanded['transfers']} & {m['out']['id'] for m in expanded['transfers']})
        self.assertTrue(all(m['bank_after_tenths'] >= 0 for m in expanded['transfers']))
        final = expanded['lineups'][0]['starters'] + expanded['lineups'][0]['bench']
        self.assertEqual(Counter(p['position'] for p in final), Counter({'GK':2,'DEF':5,'MID':5,'FWD':3}))
        self.assertLessEqual(max(Counter(p['team'] for p in final).values()), 3)

    def test_wildcard_can_rebuild_without_hits(self):
        p = self.plan(0, chip='wildcard')
        self.assertGreater(len(p['transfers']), 1)
        self.assertEqual(p['hit_cost'], 0)

    def test_scoring_chips_survive_optimizer(self):
        regular = self.plan(0)
        triple = self.plan(0, chip='triple_captain')
        bench = self.plan(0, chip='bench_boost')
        self.assertEqual(triple['chip'], 'triple_captain')
        self.assertEqual(triple['expected_points_after'] - regular['expected_points_after'], 1)
        self.assertEqual(bench['expected_points_after'] - regular['expected_points_after'], 4)

if __name__ == '__main__':
    unittest.main()
