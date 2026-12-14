"""Bounded read-only retry and redacted diagnostics for OI-R private storage."""
import json
import math
import time
import urllib.error
import urllib.request

TRANSIENT = {429, 500, 502, 503, 504}


class RequestFailure(RuntimeError):
    def __init__(self, method, kind, status, category):
        self.method = method
        self.kind = kind
        self.status = status
        self.category = category
        super().__init__('private storage request failed')


def request_json(request, *, kind, missing=False, sleep=time.sleep):
    method = request.get_method()
    if method not in ('GET', 'PUT', 'POST') or kind not in ('ref', 'ledger', 'other'):
        raise ValueError('invalid request scope')
    for attempt in range(2 if method == 'GET' else 1):
        delay = 1
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                obj = json.load(response)
            if not isinstance(obj, dict):
                raise ValueError('invalid response')
            return obj
        except urllib.error.HTTPError as exc:
            if missing and method == 'GET' and exc.code == 404:
                return None
            status, category = exc.code, 'HTTP'
            retry = status in TRANSIENT
            header = exc.headers.get('Retry-After') if exc.headers else None
            if header is not None:
                try:
                    seconds = float(header)
                    if not math.isfinite(seconds) or seconds < 0:
                        retry = False
                    else:
                        delay = max(1, seconds)
                except (ValueError, TypeError):
                    retry = False
        except (urllib.error.URLError, TimeoutError, OSError):
            status, category, retry = None, 'TRANSPORT', True
        except (ValueError, TypeError):
            status, category, retry = None, 'INVALID_RESPONSE', False
        # Neither URL, headers, body, token nor exception text is logged.
        again = method == 'GET' and attempt == 0 and retry and delay <= 3
        print(json.dumps(dict(status='STORAGE_REQUEST_RETRY' if again else 'STORAGE_REQUEST_FAILED',
                              method=method, endpoint_kind=kind, http_status=status,
                              category=category, attempt=attempt+1)), flush=True)
        if not again:
            raise RequestFailure(method, kind, status, category) from None
        sleep(delay)
    raise AssertionError('unreachable')
