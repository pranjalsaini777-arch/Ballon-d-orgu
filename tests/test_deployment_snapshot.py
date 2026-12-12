import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fpl_ai.elite import attach_elite_signals, save_deployment_snapshot


class DeploymentSnapshot(unittest.TestCase):
    def test_clean_deployment_uses_aggregate_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / 'ownership.json'
            bundle = {'collected_at': datetime.now(timezone.utc).isoformat(), 'events': [13, 14],
                      'managers': [{'entry': 42}], 'histories': {'private_to_cache': []},
                      'snapshots': {'13': {'managers': 100, 'counts': {}},
                                    '14': {'managers': 100, 'counts': {'1': 75}}}}
            with patch('fpl_ai.elite.PATH', Path(directory) / 'missing.json'), patch('fpl_ai.elite.SNAPSHOT_PATH', snapshot):
                save_deployment_snapshot(bundle)
                players = [{'id': 1}, {'id': 2}]
                status = attach_elite_signals(players)
            self.assertTrue(status['available'])
            self.assertEqual(status['gameweek'], 14)
            self.assertEqual(players[0]['elite_ownership'], 75)
            self.assertEqual(players[1]['elite_ownership'], 0)
            exported = json.loads(snapshot.read_text(encoding='utf-8'))
            self.assertNotIn('managers', exported)
            self.assertNotIn('histories', exported)
            self.assertEqual(exported['events'], [14])

    def test_missing_local_and_shipped_data_does_not_crash(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('fpl_ai.elite.PATH', Path(directory) / 'missing.json'), patch('fpl_ai.elite.SNAPSHOT_PATH', Path(directory) / 'also-missing.json'):
                self.assertFalse(attach_elite_signals([{'id': 1}])['available'])
