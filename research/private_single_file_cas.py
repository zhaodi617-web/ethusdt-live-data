"""Fail-closed single-file persistence for existing private research files."""
import base64
import hashlib
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO = 'zhaodi617-web/observer-ladder-private-data'
ALLOWED = {'research/fast_verify_minutes_v1/bars.json',
           'research/talent_semifinal_v1/state.json'}


class StorageError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f'private storage status {status}')


def blob(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


class Contents:
    def __init__(self, token, path):
        if not token or path not in ALLOWED:
            raise ValueError('invalid storage scope')
        self.url = f'https://api.github.com/repos/{REPO}/contents/{path}'
        self.token = token

    def request(self, method, payload=None):
        req = urllib.request.Request(self.url + ('?ref=main' if method == 'GET' else ''),
            data=None if payload is None else json.dumps(payload).encode(), method=method,
            headers={'Authorization': 'Bearer ' + self.token, 'Accept': 'application/vnd.github+json',
                     'Content-Type': 'application/json', 'X-GitHub-Api-Version': '2022-11-28',
                     'Cache-Control': 'no-cache', 'User-Agent': 'observer-ladder-single-file-cas'})
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return json.load(res) if method == 'GET' else None
        except urllib.error.HTTPError as e:
            raise StorageError(e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise StorageError(0) from None

    def read_sha(self):
        value = self.request('GET')
        sha = value.get('sha') if isinstance(value, dict) else None
        if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha):
            raise ValueError('invalid remote blob identity')
        return sha

    def write(self, expected, data):
        self.request('PUT', {'branch': 'main', 'sha': expected,
            'message': 'Persist isolated research file using blob CAS',
            'content': base64.b64encode(data).decode()})


def persist(api, base, data, sleep=time.sleep):
    desired = blob(data)
    if desired == base:
        return 'NO_LOCAL_CHANGE'
    for attempt in range(4):
        current = api.read_sha()
        if current == desired:
            return 'READBACK_CONFIRMED'
        if current != base:
            raise ValueError('concurrent target modification; refusing overwrite')
        try:
            api.write(base, data)
        except StorageError as e:
            if e.status not in (0, 409, 500, 502, 503, 504):
                raise
            # A timeout or 5xx might hide a successful write. Always re-read
            # before retrying; never overwrite a different target revision.
            current = api.read_sha()
            if current == desired:
                return 'READBACK_CONFIRMED'
            if current != base:
                raise ValueError('concurrent target modification; refusing overwrite') from None
            if attempt == 3:
                raise StorageError(e.status) from None
            sleep(2 ** attempt + random.uniform(0, 0.5))
            continue
        if api.read_sha() != desired:
            raise ValueError('successful PUT not confirmed; refusing replay')
        return 'SAVED'
    raise AssertionError('unreachable')


def main(root, path):
    if path not in ALLOWED:
        raise ValueError('path not allowed')
    base = subprocess.check_output(['git', '-C', root, 'rev-parse', 'HEAD:' + path], text=True).strip()
    if not re.fullmatch(r'[0-9a-f]{40}', base):
        raise ValueError('invalid checkout blob identity')
    file = Path(root) / path
    if not file.is_file() or file.is_symlink():
        raise ValueError('expected regular file')
    data = file.read_bytes()
    if not data or len(data) > 1_000_000:
        raise ValueError('file size outside safe range')
    json.loads(data)
    print(persist(Contents(os.environ.get('PRIVATE_DATA_TOKEN'), path), base, data))


if __name__ == '__main__':
    main(*sys.argv[1:])
