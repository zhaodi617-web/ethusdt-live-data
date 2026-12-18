import contextlib
import io
import json
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock, patch
from oi_r_request_resilience import request_json, RequestFailure


def err(code, header=None):
    return urllib.error.HTTPError('https://example.test/SECRET', code, 'SECRET',
                                  {} if header is None else {'Retry-After':header}, None)


class Tests(unittest.TestCase):
    def setUp(self):
        self.open = patch('urllib.request.urlopen').start()
        self.addCleanup(patch.stopall)
        self.sleep = Mock()
        self.log = io.StringIO()

    def call(self, method='GET', missing=False):
        req = urllib.request.Request('https://example.test/SECRET', method=method,
                                     headers={'Authorization':'Bearer SECRET'})
        with contextlib.redirect_stdout(self.log):
            return request_json(req, kind='ledger', missing=missing, sleep=self.sleep)

    def good(self):
        return io.BytesIO(b'{"sha":"ok"}')

    def test_get_429(self):
        self.open.side_effect = [err(429,'2'), self.good()]
        self.assertEqual(self.call(), {'sha':'ok'})
        self.sleep.assert_called_once_with(2)
        self.assertIn('429', self.log.getvalue())
        self.assertNotIn('SECRET', self.log.getvalue())

    def test_get_503(self):
        self.open.side_effect = [err(503), self.good()]
        self.call()
        self.assertEqual(self.open.call_count, 2)

    def test_transport(self):
        self.open.side_effect = [TimeoutError('SECRET'), self.good()]
        self.call()
        self.assertEqual(self.open.call_count, 2)
        self.assertNotIn('SECRET', self.log.getvalue())

    def test_exhaustion(self):
        self.open.side_effect = [err(500), err(500)]
        with self.assertRaises(RequestFailure): self.call()
        self.assertEqual(self.open.call_count, 2)

    def test_put_no_retry(self):
        self.open.side_effect = err(503)
        with self.assertRaises(RequestFailure): self.call('PUT')
        self.assertEqual(self.open.call_count, 1)
        self.sleep.assert_not_called()

    def test_post_no_retry(self):
        self.open.side_effect = TimeoutError('SECRET')
        with self.assertRaises(RequestFailure): self.call('POST')
        self.assertEqual(self.open.call_count, 1)

    def test_403(self):
        self.open.side_effect = err(403)
        with self.assertRaises(RequestFailure) as ctx: self.call()
        self.assertEqual(ctx.exception.status, 403)
        self.assertEqual(self.open.call_count, 1)

    def test_long_retry_after(self):
        self.open.side_effect = err(429,'120')
        with self.assertRaises(RequestFailure): self.call()
        self.sleep.assert_not_called()

    def test_unknown_retry_after(self):
        self.open.side_effect = err(429,'not-a-number')
        with self.assertRaises(RequestFailure): self.call()
        self.sleep.assert_not_called()

    def test_missing_allowed_get(self):
        self.open.side_effect = err(404)
        self.assertIsNone(self.call(missing=True))

    def test_missing_not_allowed(self):
        self.open.side_effect = err(404)
        with self.assertRaises(RequestFailure): self.call()

    def test_invalid_json(self):
        self.open.return_value = io.BytesIO(b'bad SECRET')
        with self.assertRaises(RequestFailure): self.call()
        self.assertEqual(self.open.call_count, 1)
        self.assertNotIn('SECRET', self.log.getvalue())

    def test_invalid_shape(self):
        self.open.return_value = io.BytesIO(b'[]')
        with self.assertRaises(RequestFailure): self.call()
        self.assertEqual(self.open.call_count, 1)


if __name__ == '__main__':
    unittest.main()
