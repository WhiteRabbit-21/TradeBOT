"""Read-only position request metrics and short-lived PnL snapshot reuse."""
import copy
import json
import logging
import threading
import time

_lock = threading.Lock()
_snapshot = None
_at = 0.0
_owner = None
_stats = dict(requests=0, hits=0, errors=0, rate_limits=0, latency_ms=0.0)
_report_at = time.monotonic()


def fetch_positions(exchange, *, allow_cached=False):
    global _snapshot, _at, _owner, _report_at
    with _lock:
        now = time.monotonic()
        if allow_cached and _owner is exchange and _snapshot is not None and now - _at <= 0.75:
            _stats["hits"] += 1
            return copy.deepcopy(_snapshot)
        _stats["requests"] += 1
        try:
            rows = exchange.fetch_positions()
            if not isinstance(rows, list):
                raise ValueError("Invalid positions response")
            _snapshot = copy.deepcopy(rows)
            _owner = exchange
            _at = time.monotonic()
            return rows
        except Exception as exc:
            _snapshot = None
            _stats["errors"] += 1
            if type(exc).__name__ in ("RateLimitExceeded", "DDoSProtection"):
                _stats["rate_limits"] += 1
            raise
        finally:
            _stats["latency_ms"] += (time.monotonic() - now) * 1000
            if time.monotonic() - _report_at >= 300:
                payload = dict(_stats)
                payload["method"] = "fetch_positions_all"
                payload["window_sec"] = round(time.monotonic() - _report_at, 1)
                payload["avg_ms"] = round(payload["latency_ms"] / max(1, payload["requests"]), 1)
                logging.getLogger("api_metrics").warning("API_METRICS %s", json.dumps(payload))
                for key in _stats:
                    _stats[key] = 0
                _report_at = time.monotonic()
