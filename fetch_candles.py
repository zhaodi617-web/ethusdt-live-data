import json
import urllib.request
import urllib.error
import random
import time
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

BASE = "https://www.okx.com/api/v5/market/candles"
SYMBOL = "ETH-USDT-SWAP"

def read_with_retry(req, *, timeout=20):
    """Bound transient read retries; never turn stale or invalid data into success."""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
            delay = min(8, 2 ** attempt) + random.uniform(0, 0.5)
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            if retry_after:
                try:
                    seconds = float(retry_after)
                except ValueError:
                    try:
                        seconds = (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds()
                    except (TypeError, ValueError, OverflowError):
                        seconds = 0
                delay = max(delay, seconds)
            if not 0 <= delay <= 15:
                raise
            print(f"OKX transient HTTP {exc.code}; retry {attempt + 1}/3 after {delay:.1f}s")
            time.sleep(delay)


def fetch_candles(bar):
    url = f"{BASE}?instId={SYMBOL}&bar={bar}&limit=100"
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0"}
    )

    result = read_with_retry(req)

    if result.get("code") != "0":
        raise RuntimeError(f"OKX error: {result}")

    candles = []
    for row in result["data"]:
        if len(row) < 9:
            raise RuntimeError("Unexpected candle format")
        candles.append({
            "time": int(row[0]),
            "open": row[1],
            "high": row[2],
            "low": row[3],
            "close": row[4],
            "volume_contracts": row[5],
            "volume_eth": row[6],
            "volume_usdt": row[7],
            "confirmed": row[8] == "1"
        })

    return sorted(candles, key=lambda x: x["time"])


def main():
    data = {
        "exchange": "OKX",
        "symbol": SYMBOL,
        "collected_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "candles_15m": fetch_candles("15m"),
        "candles_1h": fetch_candles("1H")
    }

    with open("okx_candles.json", "w") as f:
        json.dump(data, f, indent=2)

    print("OKX candle data saved")


if __name__ == '__main__':
    main()
