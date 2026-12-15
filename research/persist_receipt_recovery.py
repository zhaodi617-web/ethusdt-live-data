"""Recover a create-only receipt without ever replaying Telegram transport."""
import time
import urllib.error


def persist_receipt(request, read, path, payload, outcome, sleep=time.sleep):
    if not path.endswith('/result.json') or 'sha' in payload or payload.get('branch') != 'main':
        raise ValueError('receipt only')
    for attempt in range(3):
        try:
            status, reply = request(path, payload)
        except (TimeoutError, OSError, urllib.error.URLError, RuntimeError):
            status, reply = None, None
        if status not in (None, 201, 409, 422, 500, 502, 503, 504):
            return False
        # A confirmed or ambiguous create may already have reached GitHub.
        # Only a successful read proving absence permits another create-only PUT.
        absent = False
        for delay in (0, 0.4):
            if delay:
                sleep(delay)
            try:
                seen = read(path)
            except (TimeoutError, OSError, urllib.error.URLError, RuntimeError):
                continue
            if seen is not None:
                return seen == outcome
            absent = True
        if status == 201 or not absent or attempt == 2:
            return False
        sleep(0.5 * (attempt + 1))
    return False
