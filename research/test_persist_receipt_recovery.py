import unittest
from unittest.mock import Mock
from persist_receipt_recovery import persist_receipt


class Tests(unittest.TestCase):
    def setUp(self):
        self.path = 'events/1/result.json'
        self.payload = {'content': 'fixed', 'branch': 'main'}
        self.outcome = {'status': 'ACK', 'message_id': 1}
        self.request = Mock()
        self.read = Mock()
        self.sleep = Mock()

    def save(self):
        return persist_receipt(self.request, self.read, self.path,
                               self.payload, self.outcome, self.sleep)

    def test_confirmed(self):
        self.request.return_value = (201, {})
        self.read.return_value = self.outcome
        self.assertTrue(self.save())
        self.request.assert_called_once_with(self.path, self.payload)

    def test_timeout_after_commit(self):
        self.request.side_effect = TimeoutError()
        self.read.return_value = self.outcome
        self.assertTrue(self.save())
        self.request.assert_called_once()

    def test_timeout_before_commit(self):
        self.request.side_effect = [TimeoutError(), (201, {})]
        self.read.side_effect = [None, None, self.outcome]
        self.assertTrue(self.save())
        self.assertEqual(self.request.call_count, 2)
        self.assertEqual(self.request.call_args_list[0], self.request.call_args_list[1])

    def test_conflict_other_receipt(self):
        self.request.return_value = (409, None)
        self.read.return_value = {'status': 'ACK', 'message_id': 2}
        self.assertFalse(self.save())
        self.request.assert_called_once()

    def test_existing_same_receipt(self):
        self.request.return_value = (422, None)
        self.read.return_value = self.outcome
        self.assertTrue(self.save())
        self.request.assert_called_once()

    def test_read_unavailable(self):
        self.request.side_effect = TimeoutError()
        self.read.side_effect = RuntimeError()
        self.assertFalse(self.save())
        self.request.assert_called_once()

    def test_created_but_not_visible(self):
        self.request.return_value = (201, {})
        self.read.return_value = None
        self.assertFalse(self.save())
        self.request.assert_called_once()

    def test_delayed_visibility(self):
        self.request.return_value = (201, {})
        self.read.side_effect = [None, self.outcome]
        self.assertTrue(self.save())
        self.request.assert_called_once()

    def test_retry_budget(self):
        self.request.return_value = (409, None)
        self.read.return_value = None
        self.assertFalse(self.save())
        self.assertEqual(self.request.call_count, 3)

    def test_rejection(self):
        self.request.return_value = (403, None)
        self.assertFalse(self.save())
        self.read.assert_not_called()

    def test_update_prohibited(self):
        self.payload['sha'] = 'existing'
        with self.assertRaises(ValueError):
            self.save()
        self.request.assert_not_called()

    def test_reservation_prohibited(self):
        self.path = 'events/1/reservation.json'
        with self.assertRaises(ValueError):
            self.save()
        self.request.assert_not_called()


if __name__ == '__main__':
    unittest.main()
