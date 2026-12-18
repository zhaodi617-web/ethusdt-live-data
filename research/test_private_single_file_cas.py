import unittest
from unittest.mock import Mock
from private_single_file_cas import Contents, StorageError, blob, persist


class Tests(unittest.TestCase):
    def setUp(self):
        self.old = blob(b'old')
        self.data = b'new'
        self.new = blob(self.data)
        self.other = blob(b'other')
        self.api = Mock()
        self.sleep = Mock()

    def run_save(self):
        return persist(self.api, self.old, self.data, self.sleep)

    def test_success(self):
        self.api.read_sha.side_effect = [self.old, self.new]
        self.assertEqual(self.run_save(), 'SAVED')
        self.api.write.assert_called_once_with(self.old, self.data)

    def test_no_change(self):
        self.assertEqual(persist(self.api, self.old, b'old'), 'NO_LOCAL_CHANGE')
        self.api.read_sha.assert_not_called()
        self.api.write.assert_not_called()

    def test_already_saved(self):
        self.api.read_sha.return_value = self.new
        self.assertEqual(self.run_save(), 'READBACK_CONFIRMED')
        self.api.write.assert_not_called()

    def test_same_file_conflict(self):
        self.api.read_sha.return_value = self.other
        with self.assertRaises(ValueError): self.run_save()
        self.api.write.assert_not_called()

    def test_unrelated_branch_race(self):
        self.api.read_sha.side_effect = [self.old, self.old, self.old, self.new]
        self.api.write.side_effect = [StorageError(409), None]
        self.assertEqual(self.run_save(), 'SAVED')
        self.assertEqual(self.api.write.call_count, 2)

    def test_lost_response(self):
        self.api.read_sha.side_effect = [self.old, self.new]
        self.api.write.side_effect = StorageError(0)
        self.assertEqual(self.run_save(), 'READBACK_CONFIRMED')
        self.api.write.assert_called_once()

    def test_conflict_after_ambiguous_write(self):
        self.api.read_sha.side_effect = [self.old, self.other]
        self.api.write.side_effect = StorageError(503)
        with self.assertRaises(ValueError): self.run_save()
        self.api.write.assert_called_once()

    def test_success_without_readback(self):
        self.api.read_sha.return_value = self.old
        with self.assertRaises(ValueError): self.run_save()
        self.api.write.assert_called_once()

    def test_retry_budget(self):
        self.api.read_sha.return_value = self.old
        self.api.write.side_effect = StorageError(409)
        with self.assertRaises(StorageError): self.run_save()
        self.assertEqual(self.api.write.call_count, 4)
        self.assertEqual(self.sleep.call_count, 3)

    def test_permission_denied(self):
        self.api.read_sha.return_value = self.old
        self.api.write.side_effect = StorageError(403)
        with self.assertRaises(StorageError): self.run_save()
        self.api.write.assert_called_once()

    def test_read_failed(self):
        self.api.read_sha.side_effect = StorageError(503)
        with self.assertRaises(StorageError): self.run_save()
        self.api.write.assert_not_called()

    def test_scope(self):
        with self.assertRaises(ValueError): Contents('fake', 'other.json')
        with self.assertRaises(ValueError): Contents('', 'research/fast_verify_minutes_v1/bars.json')


if __name__ == '__main__':
    unittest.main()
