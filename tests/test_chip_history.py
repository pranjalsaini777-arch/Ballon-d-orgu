import unittest
from unittest.mock import patch

from fpl_ai.data import BASE, FPLDataError
from fpl_ai.team import load_team


class ChipHistoryImport(unittest.TestCase):
    def setUp(self):
        self.feed = {"gameweek": {"id": 15}, "players": [
            {"id": i, "name": f"Player {i}", "price_tenths": 50, "price": 5}
            for i in range(1, 17)]}
        self.history = {"current": [{"event": 13}, {"event": 14}], "chips": []}
        self.transfers = []
        self.picks = {14: self.selection("freehit", replacement=True), 13: self.selection()}

    def selection(self, chip=None, replacement=False):
        return {"active_chip": chip, "entry_history": {"bank": 40 if replacement else 20},
                "picks": [{"element": 16 if replacement and i == 1 else i,
                           "position": i, "is_captain": i == 2,
                           "is_vice_captain": i == 3} for i in range(1, 16)]}

    def fetch(self, url):
        if url == f"{BASE}/entry/42/":
            return {"name": "Saved team", "started_event": 1}
        if url.endswith('/history/'):
            return self.history
        if url.endswith('/transfers/'):
            return self.transfers
        for gw, picks in self.picks.items():
            if url.endswith(f'/event/{gw}/picks/'):
                return picks
        raise FPLDataError('Not public')

    def load(self):
        with patch('fpl_ai.team._get_json', side_effect=self.fetch):
            return load_team(42, self.feed)

    def test_picks_detect_last_free_hit_and_restore_permanent_squad(self):
        self.transfers = [{"event": 14, "element_out": 1, "element_in": 16,
                           "element_in_cost": 55, "element_out_cost": 50}]
        team = self.load()
        self.assertEqual(team['last_gameweek_chip'], 'free_hit')
        self.assertIsNone(team['active_chip'])
        self.assertFalse(team['chips']['free_hit'])
        self.assertEqual(team['restored_from_free_hit'], 14)
        self.assertEqual(team['source_event'], 13)
        self.assertEqual({p['id'] for p in team['players']}, set(range(1, 16)))
        self.assertEqual(team['bank_tenths'], 20)
        self.assertEqual(team['chip_history'][0]['label'], 'Free Hit')

    def test_history_detects_chip_even_when_picks_omit_it(self):
        self.history['chips'] = [{'name': 'freehit', 'event': 14}]
        self.picks[14]['active_chip'] = None
        self.assertEqual(self.load()['last_gameweek_chip'], 'free_hit')

    def test_other_previous_chips_do_not_restore_old_squad(self):
        for api_name, expected in [('wildcard', 'wildcard'), ('bboost', 'bench_boost'), ('3xc', 'triple_captain')]:
            with self.subTest(chip=api_name):
                self.picks[14] = self.selection(api_name, replacement=True)
                team = self.load()
                self.assertEqual(team['last_gameweek_chip'], expected)
                self.assertEqual(team['source_event'], 14)
                self.assertIsNone(team['restored_from_free_hit'])
                self.assertFalse(team['chips'][expected])

    def test_current_free_hit_is_preserved_as_active(self):
        self.picks[15] = self.selection('freehit', replacement=True)
        team = self.load()
        self.assertEqual(team['active_chip'], 'free_hit')
        self.assertEqual(team['source_event'], 15)
        self.assertIn(16, [p['id'] for p in team['players']])

    def test_missing_pre_free_hit_picks_fail_without_using_temporary_squad(self):
        del self.picks[13]
        with self.assertRaisesRegex(FPLDataError, 'permanent squad'):
            self.load()

if __name__ == '__main__':
    unittest.main()
