import gzip
import json
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from io import BytesIO
from threading import Lock
from time import monotonic, sleep

import httpx

from app.brokers.base import ProviderError

API = "https://api.upstox.com"
MASTER = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
SUSPENDED = "https://assets.upstox.com/market-quote/instruments/exchange/suspended-instrument.json.gz"
MAX_BODY = 64 * 1024 * 1024


@dataclass(frozen=True)
class CachedResponse:
    expires_at: float
    payload: object
    received_at: datetime
    requested_at: datetime


class UpstoxClient:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None, wait=sleep):
        self._token = token
        self._http = httpx.Client(timeout=3, transport=transport, follow_redirects=False)
        self._wait = wait
        self._lock = Lock()
        self._rate_limited_until = 0.0
        self._requests = self._cache_hits = self._rate_limits = 0
        self._cache: OrderedDict[tuple, CachedResponse] = OrderedDict()

    def usage(self):
        with self._lock:
            return {
                "upstox_http_attempts_since_start": self._requests,
                "upstox_cache_hits_since_start": self._cache_hits,
                "upstox_rate_limits_since_start": self._rate_limits,
            }

    def close(self):
        self._http.close()

    def api(
        self, path: str, *, params: dict | None = None, ttl: int = 0,
        cache_date: date | None = None, min_requested_at: datetime | None = None,
    ) -> tuple:
        if not self._token:
            raise ProviderError("token_missing")
        result, received_at = self._get(
            API + path, params, ttl, authenticated=True,
            cache_date=cache_date, min_requested_at=min_requested_at,
        )
        if (
            not isinstance(result, dict)
            or result.get("status") != "success"
            or "data" not in result
        ):
            raise ProviderError("malformed_response")
        return result["data"], received_at

    def master(self, *, suspended=False) -> list:
        result, _ = self._get(SUSPENDED if suspended else MASTER, None, 0, authenticated=False)
        if not isinstance(result, list):
            raise ProviderError("malformed_response")
        return result

    def _get(
        self, url: str, params: dict | None, ttl: int, *, authenticated: bool,
        cache_date: date | None = None, min_requested_at: datetime | None = None,
    ) -> tuple:
        key = (url, tuple(sorted((params or {}).items())), cache_date)
        headers = {"Accept": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {self._token}"

        for attempt in range(3):
            with self._lock:
                now = monotonic()
                cached = self._cache.get(key)
                if (
                    ttl and cached and cached.expires_at > now
                    and (min_requested_at is None or cached.requested_at >= min_requested_at)
                ):
                    self._cache_hits += 1
                    return cached.payload, cached.received_at
                remaining = self._rate_limited_until - now if authenticated else 0
            if remaining > 0:
                raise ProviderError("rate_limited")
            with self._lock:
                self._requests += 1
            requested_at = datetime.now(UTC)
            try:
                with self._http.stream("GET", url, params=params, headers=headers) as response:
                    code = response.status_code
                    if code == 429:
                        delay = retry_after(response.headers.get("Retry-After"), attempt)
                        with self._lock:
                            self._rate_limits += 1
                            if authenticated:
                                self._rate_limited_until = max(
                                    self._rate_limited_until, monotonic() + delay
                                )
                        if attempt < 2 and delay <= 1:
                            self._wait(delay + 0.01)
                            continue
                        raise ProviderError("rate_limited")
                    if code in (401, 403):
                        raise ProviderError(
                            "authentication_failed" if code == 401 else "permission_denied"
                        )
                    if code >= 500:
                        raise httpx.TransportError("Upstream unavailable")
                    if code != 200:
                        raise ProviderError("upstream_unavailable")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        if len(body) + len(chunk) > MAX_BODY:
                            raise ProviderError("malformed_response")
                        body.extend(chunk)
                if body.startswith(b"\x1f\x8b"):
                    with gzip.GzipFile(fileobj=BytesIO(body)) as compressed:
                        body = compressed.read(MAX_BODY + 1)
                if len(body) > MAX_BODY:
                    raise ProviderError("malformed_response")
                result = json.loads(body)
                received_at = datetime.now(UTC)
                if ttl and isinstance(result, dict) and result.get("status") == "success":
                    with self._lock:
                        current = self._cache.get(key)
                        if current is None or current.requested_at <= requested_at:
                            self._cache[key] = CachedResponse(
                                monotonic() + ttl, result, received_at, requested_at
                            )
                            self._cache.move_to_end(key)
                        while len(self._cache) > 64:
                            self._cache.popitem(last=False)
                return result, received_at
            except httpx.HTTPError:
                if attempt == 2:
                    raise ProviderError("disconnected") from None
                self._wait(0.25 * (2**attempt))
            except (ValueError, OSError, EOFError):
                raise ProviderError("malformed_response") from None
        raise ProviderError("disconnected")


def retry_after(value: str | None, attempt: int) -> float:
    if value:
        try:
            if value.isdecimal():
                return max(float(value), 0.1)
            return max((parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds(), 0.1)
        except (TypeError, ValueError, OverflowError):
            pass
    return 0.25 * (2**attempt)
