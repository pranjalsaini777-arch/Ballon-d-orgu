import unittest
from unittest.mock import MagicMock, patch

from fpl_ai.data import FPLUnavailableError, _get_json


class FPLUpdateWindow(unittest.TestCase):
    def test_deadline_update_has_specific_retryable_error(self):
        response = MagicMock(status_code=503, text='"The game is being updated."')
        with patch('fpl_ai.data.requests.Session') as session:
            session.return_value.__enter__.return_value.get.return_value = response
            with self.assertRaisesRegex(FPLUnavailableError, 'FPL is updating the game'):
                _get_json('https://fantasy.premierleague.com/api/entry/1/')
