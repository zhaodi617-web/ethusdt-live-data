import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from oi_r_shared_verify import shared_cache, verification_bars
from fast_verify_minutes import M


class Tests(unittest.TestCase):
    def setUp(self):
        self.t = 10*M + 1
        self.target = self.t + 60*M
        self.end = 71*M
        self.e = {'t': self.t, 'target': self.target,
                  'prediction_delivery': {'status': 'ACK', 'ack_seen_ms': 11*M}}
        self.cache = {10*M: [103, 99, 100], 11*M: [104, 99, 101],
                      70*M: [108, 100, 105]}
        self.fetch = Mock(return_value={'independent': True})
        self.log = Mock()

    def select(self):
        return verification_bars(self.e, self.cache, self.fetch, self.end, self.log)

    def test_complete(self):
        self.assertEqual(self.select(), self.cache)
        self.fetch.assert_not_called()

    def test_missing_target(self):
        del self.cache[70*M]
        self.assertEqual(self.select(), {'independent': True})
        self.fetch.assert_called_once_with(self.end)

    def test_missing_visible(self):
        del self.cache[11*M]
        self.assertEqual(self.select(), {'independent': True})
        self.fetch.assert_called_once_with(self.end)

    def test_missing_reference(self):
        del self.cache[10*M]
        self.assertEqual(self.select(), {'independent': True})
        self.fetch.assert_called_once_with(self.end)

    def test_not_acknowledged(self):
        self.e['prediction_delivery'] = {'status': 'UNKNOWN_NO_RETRY'}
        del self.cache[11*M]
        self.assertEqual(self.select(), self.cache)
        self.fetch.assert_not_called()

    def test_no_remaining_window(self):
        self.e['prediction_delivery']['ack_seen_ms'] = 70*M
        del self.cache[11*M]
        self.assertEqual(self.select(), self.cache)
        self.fetch.assert_not_called()

    def test_exact_boundary(self):
        self.e['t'] = 11*M
        self.e['target'] = self.end
        self.assertEqual(self.select(), self.cache)

    def test_unconfirmed_target(self):
        with self.assertRaises(ValueError):
            verification_bars(self.e, self.cache, self.fetch, self.end-1, self.log)
        self.fetch.assert_not_called()

    def test_merge_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'research/advantage_portfolio_v1/minute_cache.json'
            q = Path(tmp)/'research/fast_verify_minutes_v1/bars.json'
            p.parent.mkdir(parents=True); q.parent.mkdir(parents=True)
            p.write_text('{"60000":[3,1,2]}')
            q.write_text('{"60000":[3,1,2],"120000":[4,1,3]}')
            self.assertEqual(len(shared_cache(tmp, self.log)), 2)
            q.write_text('{"60000":[3,1,2.5]}')
            self.assertEqual(shared_cache(tmp, self.log), {})

    def test_invalid_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            q = Path(tmp)/'research/fast_verify_minutes_v1/bars.json'
            q.parent.mkdir(parents=True); q.write_text('{"60000":[1,3,2]}')
            self.assertEqual(shared_cache(tmp, self.log), {})

    def test_empty_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(shared_cache(tmp, self.log), {})
        self.cache = {}
        self.assertEqual(self.select(), {'independent': True})


if __name__ == '__main__':
    unittest.main()
