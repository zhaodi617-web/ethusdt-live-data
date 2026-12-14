import io
import json
import os
import runpy
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch
from fetch_candles import read_with_retry

ROOT = Path(__file__).resolve().parent


def http_error(code, retry_after=None):
    headers = {} if retry_after is None else {'Retry-After': retry_after}
    return urllib.error.HTTPError('https://www.okx.com/', code, 'test', headers, None)


def response(data):
    return io.BytesIO(json.dumps(data).encode())


class RetryTests(unittest.TestCase):
    def setUp(self):
        self.u = patch('urllib.request.urlopen').start()
        self.sleep = patch('time.sleep').start()
        patch('random.uniform', return_value=0).start()
        self.addCleanup(patch.stopall)

    def test_429_then_success(self):
        self.u.side_effect = [http_error(429, '3'), response({'code': '0'})]
        self.assertEqual(read_with_retry('request', timeout=15), {'code': '0'})
        self.assertEqual(self.u.call_count, 2)
        self.u.assert_called_with('request', timeout=15)
        self.sleep.assert_called_once_with(3)

    def test_5xx_then_success(self):
        self.u.side_effect = [http_error(503), response({'code': '0'})]
        self.assertEqual(read_with_retry('request'), {'code': '0'})
        self.sleep.assert_called_once_with(1)

    def test_exhaustion(self):
        self.u.side_effect = [http_error(429) for _ in range(4)]
        with self.assertRaises(urllib.error.HTTPError):
            read_with_retry('request')
        self.assertEqual(self.u.call_count, 4)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [1, 2, 4])

    def test_permanent_failure(self):
        self.u.side_effect = http_error(403)
        with self.assertRaises(urllib.error.HTTPError):
            read_with_retry('request')
        self.assertEqual(self.u.call_count, 1)
        self.sleep.assert_not_called()

    def test_long_retry_after_stops(self):
        self.u.side_effect = http_error(429, '120')
        with self.assertRaises(urllib.error.HTTPError):
            read_with_retry('request')
        self.assertEqual(self.u.call_count, 1)
        self.sleep.assert_not_called()

    def test_invalid_json_not_retried(self):
        self.u.return_value = io.BytesIO(b'bad')
        with self.assertRaises(json.JSONDecodeError):
            read_with_retry('request')
        self.assertEqual(self.u.call_count, 1)

    def run_in_temp(self, filename, check):
        with tempfile.TemporaryDirectory() as d:
            old = os.getcwd()
            try:
                os.chdir(d)
                check(Path(d), lambda: runpy.run_path(str(ROOT / filename), run_name='__main__'))
            finally:
                os.chdir(old)

    def test_ticker_integration(self):
        self.u.side_effect = [http_error(429), response({'code':'0','data':[{'instId':'ETH-USDT-SWAP','last':'1385.60','ts':'1797291956364'}]})]
        def check(d, run):
            run()
            o = json.loads((d/'okx_latest.json').read_text())
            self.assertEqual(o['price'], '1385.60')
            self.assertEqual(o['market_time'], 1797291956364)
            self.assertEqual(set(o), {'exchange','symbol','price','market_time','collected_at'})
        self.run_in_temp('fetch_okx.py', check)

    def test_ticker_failure_preserves_file(self):
        self.u.side_effect = [http_error(429) for _ in range(4)]
        def check(d, run):
            p = d/'okx_latest.json'
            p.write_text('old')
            with self.assertRaises(urllib.error.HTTPError):
                run()
            self.assertEqual(p.read_text(), 'old')
        self.run_in_temp('fetch_okx.py', check)

    def test_derivatives_integration(self):
        self.u.side_effect = [http_error(502), response({'code':'0','data':[{'oi':'1','oiCcy':'2','oiUsd':'3','ts':'4'}]}), http_error(429), response({'code':'0','data':[{'fundingRate':'0.01','ts':'5'}]})]
        def check(d, run):
            run()
            o = json.loads((d/'okx_derivatives.json').read_text())
            self.assertEqual(o['open_interest']['contracts'], '1')
            self.assertEqual(o['funding']['rate'], '0.01')
            self.assertEqual(self.u.call_count, 4)
            self.assertEqual(set(o), {'exchange','symbol','collected_at','open_interest','funding'})
        self.run_in_temp('fetch_derivatives.py', check)

    def test_derivatives_partial_failure_preserves_file(self):
        self.u.side_effect = [response({'code':'0','data':[{'oi':'1'}]})] + [http_error(429) for _ in range(4)]
        def check(d, run):
            p = d/'okx_derivatives.json'
            p.write_text('old')
            with self.assertRaises(urllib.error.HTTPError):
                run()
            self.assertEqual(p.read_text(), 'old')
        self.run_in_temp('fetch_derivatives.py', check)


if __name__ == '__main__':
    unittest.main()
