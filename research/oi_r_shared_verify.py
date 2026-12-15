"""Reuse exact confirmed minute endpoints; independent fetch on cache miss."""
import json
from pathlib import Path
from fast_verify_minutes import M, load, merge


def shared_cache(root, log=print):
    try:
        root = Path(root) / 'research'
        return merge(load(root / 'advantage_portfolio_v1/minute_cache.json'),
                     load(root / 'fast_verify_minutes_v1/bars.json'))
    except (OSError, ValueError, TypeError, AttributeError, OverflowError):
        log(json.dumps({'status': 'VERIFY_CACHE_INVALID', 'fallback': 'independent_OKX'}))
        return {}


def verification_bars(event, cache, fetch, clock_ms, log=print):
    t, target = event['t'], event['target']
    end = (target + M - 1) // M * M
    start = (t + M - 1) // M * M - M
    required = {start, end - M}
    receipt = event['prediction_delivery']
    if receipt.get('status') == 'ACK':
        visible_close = (receipt['ack_seen_ms'] // M + 1) * M
        if visible_close < end:
            required.add(visible_close - M)
    if end > clock_ms:
        raise ValueError('target minute not confirmed yet')
    if required.issubset(cache):
        log(json.dumps({'status': 'VERIFY_CACHE_HIT', 'required_bars': len(required)}))
        return {k: cache[k] for k in required}
    log(json.dumps({'status': 'VERIFY_CACHE_MISS', 'required_bars': len(required),
                    'missing_bars': len(required.difference(cache))}))
    return fetch(end)
