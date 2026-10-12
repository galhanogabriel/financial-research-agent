"""The single HTTP layer for data sources: allowlist, rate limit, timeouts, retries, cache.

Every data request in the project goes through `HttpClient.get_json`. Keeping these
concerns in one place means the EDGAR client (and later FRED or CVM) contains only
source-specific logic, and the operational behaviour is tested once.

The retry logic (`send_with_retries`) is shared with the LLM adapter, because the
rules for "is this failure worth retrying?" are the same for both.
"""

from __future__ import annotations

import json
import random
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from fra.errors import (
    AuthError,
    HostNotAllowed,
    InvalidRequest,
    NotFound,
    QuotaExhausted,
    RateLimited,
    RequestTimeout,
    SourceFormatError,
    SourceUnavailable,
)

EventSink = Callable[[dict[str, Any]], None]

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_BACKOFF_SECONDS = 60.0


def _noop(_: dict[str, Any]) -> None:
    pass


# --------------------------------------------------------------------------------------
# Retry policy
# --------------------------------------------------------------------------------------

def looks_like_daily_quota(response: httpx.Response) -> bool:
    """Heuristic: does this 429 mean "quota used up" rather than "slow down"?

    Providers use the same status code for both. Gemini, for example, names the
    violated quota in the body (e.g. "...PerDay..."). Retrying a daily quota just
    wastes time, so we stop immediately in that case.
    """
    body = response.text.lower()
    return "perday" in body or "per day" in body or "daily" in body


def backoff_delay(attempt: int, response: httpx.Response | None) -> float:
    """Seconds to wait before retry number `attempt` (1-based).

    Honour the server's Retry-After header if present; otherwise exponential
    backoff (2, 4, 8 … seconds) plus random jitter, so many clients don't retry
    in lockstep.
    """
    if response is not None:
        retry_after = response.headers.get("retry-after")
        if retry_after:
            try:
                return min(float(retry_after), MAX_BACKOFF_SECONDS)
            except ValueError:
                pass  # an HTTP date instead of seconds; fall back to exponential backoff
    return min(2.0**attempt + random.uniform(0, 1), MAX_BACKOFF_SECONDS)


def send_with_retries(
    send: Callable[[], httpx.Response],
    *,
    url: str,
    max_retries: int = 3,
    sleep: Callable[[float], None] = time.sleep,
    on_event: EventSink = _noop,
) -> httpx.Response:
    """Call `send()` and apply the retry policy. Returns a 2xx response or raises a typed error.

    Retried: 429 (unless it looks like a daily quota), 500/502/503/504, timeouts,
    network errors. Never retried: 400, 401, 403, 404 and other 4xx — those mean our
    request is wrong or the thing doesn't exist, and repeating it won't help.
    """
    attempt = 0
    while True:
        response: httpx.Response | None = None
        try:
            response = send()
        except httpx.TimeoutException as exc:
            failure: Exception = RequestTimeout(f"Timed out calling {url}", url=url)
            cause: Exception | None = exc
        except httpx.TransportError as exc:
            failure = SourceUnavailable(f"Network error calling {url}: {exc}", url=url)
            cause = exc
        else:
            status = response.status_code
            if status < 300:
                return response
            if status == 429 and looks_like_daily_quota(response):
                raise QuotaExhausted(
                    f"Quota exhausted at {urlparse(url).hostname}: {response.text[:300]}", url=url, status=status
                )
            if status in (401, 403):
                raise AuthError(f"HTTP {status} from {url}: {response.text[:300]}", url=url, status=status)
            if status == 404:
                raise NotFound(f"Not found: {url}", url=url, status=status)
            if status not in RETRYABLE_STATUS:
                raise InvalidRequest(f"HTTP {status} from {url}: {response.text[:500]}", url=url, status=status,
                                     body=response.text)
            if status == 429:
                failure = RateLimited(f"Rate limited by {urlparse(url).hostname}", url=url, status=status)
            else:
                failure = SourceUnavailable(f"HTTP {status} from {url}", url=url, status=status)
            cause = None

        attempt += 1
        if attempt > max_retries:
            raise failure from cause
        delay = backoff_delay(attempt, response)
        on_event({"event": "retry", "url": url, "attempt": attempt, "reason": type(failure).__name__, "delay_s": round(delay, 2)})
        sleep(delay)


# --------------------------------------------------------------------------------------
# Rate limiting and caching
# --------------------------------------------------------------------------------------

class RateLimiter:
    """Guarantees a minimum interval between requests to the same host.

    Simple on purpose: this is a single-user CLI making requests one at a time.
    """

    def __init__(self, requests_per_second: dict[str, float], *, sleep=time.sleep, clock=time.monotonic):
        self._intervals = {host: 1.0 / rps for host, rps in requests_per_second.items()}
        self._last: dict[str, float] = {}
        self._sleep = sleep
        self._clock = clock

    def wait(self, host: str) -> None:
        interval = self._intervals.get(host)
        if interval is None:
            return
        last = self._last.get(host)
        now = self._clock()
        if last is not None and now - last < interval:
            self._sleep(interval - (now - last))
        self._last[host] = self._clock()


class ResponseCache:
    """A tiny SQLite cache of response bodies, keyed by URL, with per-call expiry.

    SQLite is in Python's standard library and stores everything in one file you can
    open and inspect, which is all this project needs.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS responses (url TEXT PRIMARY KEY, fetched_at REAL NOT NULL, body TEXT NOT NULL)"
        )
        self._conn.commit()

    def get(self, url: str, ttl_seconds: float | None) -> str | None:
        row = self._conn.execute("SELECT fetched_at, body FROM responses WHERE url = ?", (url,)).fetchone()
        if row is None:
            return None
        fetched_at, body = row
        if ttl_seconds is not None and time.time() - fetched_at > ttl_seconds:
            return None
        return body

    def put(self, url: str, body: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO responses (url, fetched_at, body) VALUES (?, ?, ?)", (url, time.time(), body)
        )
        self._conn.commit()

    def clear(self) -> int:
        count = self._conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0]
        self._conn.execute("DELETE FROM responses")
        self._conn.commit()
        return count

    def close(self) -> None:
        self._conn.close()


# --------------------------------------------------------------------------------------
# The client
# --------------------------------------------------------------------------------------

class HttpClient:
    """GET-JSON client used by all data providers."""

    def __init__(
        self,
        *,
        user_agent: str,
        allowed_hosts: set[str],
        requests_per_second: dict[str, float] | None = None,
        cache: ResponseCache | None = None,
        use_cache: bool = True,
        timeout: httpx.Timeout | None = None,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        on_event: EventSink = _noop,
    ):
        self.allowed_hosts = allowed_hosts
        self.cache = cache
        self.use_cache = use_cache
        self.max_retries = max_retries
        self.on_event = on_event
        self._sleep = sleep
        self._limiter = RateLimiter(requests_per_second or {}, sleep=sleep)
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=timeout or httpx.Timeout(30.0, connect=5.0),
            transport=transport,
            follow_redirects=False,  # a redirect could lead outside the allowlist
        )

    def get_json(self, url: str, *, ttl_seconds: float | None) -> Any:
        """Fetch a URL and parse it as JSON.

        `ttl_seconds` is how long a cached copy stays valid; `None` means forever
        (appropriate for immutable documents such as a published filing).
        """
        host = urlparse(url).hostname or ""
        if host not in self.allowed_hosts:
            raise HostNotAllowed(f"Refusing to fetch {url}: host {host!r} is not in the allowlist", url=url)

        if self.cache is not None and self.use_cache:
            cached = self.cache.get(url, ttl_seconds)
            if cached is not None:
                self.on_event({"event": "http_get", "url": url, "cache": "hit"})
                return self._parse(cached, url)

        def send() -> httpx.Response:
            self._limiter.wait(host)
            return self._client.get(url)

        started = time.monotonic()
        response = send_with_retries(
            send, url=url, max_retries=self.max_retries, sleep=self._sleep, on_event=self.on_event
        )
        body = response.text
        self.on_event(
            {
                "event": "http_get",
                "url": url,
                "cache": "miss",
                "status": response.status_code,
                "bytes": len(body),
                "duration_ms": round((time.monotonic() - started) * 1000),
            }
        )
        data = self._parse(body, url)
        if self.cache is not None:
            self.cache.put(url, body)
        return data

    @staticmethod
    def _parse(body: str, url: str) -> Any:
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise SourceFormatError(f"Response from {url} is not valid JSON: {exc}") from exc

    def close(self) -> None:
        self._client.close()
