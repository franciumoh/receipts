"""A thin Coingecko onchain client: cache, rate limit, retries after 429, a log of every call.

With a key it talks to the Coingecko API (`pro` or `demo` plan). Without one it reads the
same onchain data from the public GeckoTerminal API, which Coingecko's onchain endpoints
are built on: same paths without the /onchain prefix, same answers, no key. Switching
is two variables, COINGECKO_API_KEY and COINGECKO_PLAN.
"""
import asyncio
import logging
import time
from collections import deque

import httpx

log = logging.getLogger(__name__)

# base URL, key header, path prefix, requests per minute we allow ourselves
PLANS = {
    "pro": ("https://pro-api.coingecko.com/api/v3", "x-cg-pro-api-key", "/onchain", 400),
    "demo": ("https://api.coingecko.com/api/v3", "x-cg-demo-api-key", "/onchain", 80),
    # The public GeckoTerminal API allows 10 calls a minute (geckoterminal.com/dex-api, December 2026).
    "keyless": ("https://api.geckoterminal.com/api/v2", None, "", 10),
}
RETRY_PAUSES = (5, 15, 45)      # after a 429; every answer, errors included, counts towards the limit
NETWORK = "/networks/solana"

TTL_PRICE = 60                  # No. 1, No. 2 and pool lookups
TTL_FACTS = 3600                # No. 3 and No. 6
TTL_CANDLE_AT = 86400           # No. 4: a closed minute in the past never changes (the receipt keeps it anyway)
TTL_SERIES = 300                # No. 5: the newest candle is still open


class ApiError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class NotFound(ApiError):
    """404: no such token or pool."""


class Unavailable(ApiError):
    """No usable answer: network error, timeout, 5xx, 429 after the retries, unreadable body."""


class NotOnPlan(ApiError):
    """401/403 or error code 10005: the endpoint is not available on this plan or key."""


class RateLimiter:
    """At most per_minute requests in any 60 seconds."""

    def __init__(self, per_minute: int, clock=time.monotonic, sleep=asyncio.sleep):
        self.per_minute = per_minute
        self.clock = clock
        self.sleep = sleep
        self.sent: deque[float] = deque()
        self.lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self.lock:
            while True:
                now = self.clock()
                while self.sent and now - self.sent[0] >= 60:
                    self.sent.popleft()
                if len(self.sent) < self.per_minute:
                    break
                await self.sleep(60 - (now - self.sent[0]) + 0.05)
            self.sent.append(self.clock())


class CoinGecko:
    def __init__(self, plan: str, api_key: str, http: httpx.AsyncClient, on_call=None,
                 clock=time.monotonic, sleep=asyncio.sleep):
        base, header, prefix, per_minute = PLANS[plan]
        if header and not api_key:
            raise ValueError(f"plan {plan} needs an API key")
        self.plan = plan
        self.url = base + prefix
        self.prefix = prefix
        self.headers = {header: api_key} if header else {"accept": "application/json;version=20230302"}
        self.http = http
        self.on_call = on_call          # async (path_template, status, ms), for the api_log table
        self.clock = clock
        self.sleep = sleep
        self.limiter = RateLimiter(per_minute, clock, sleep)
        self.cache: dict = {}
        self.inflight: dict = {}

    # ---------- the endpoints Receipts uses (numbers as in the README table) ----------

    async def token(self, address: str) -> dict:
        """No. 1: price now, largest pools, money in them, trades in 24 hours."""
        return await self.get(f"{NETWORK}/tokens/{address}", {"include": "top_pools", "include_composition": "true"},
                              ttl=TTL_PRICE, label=f"{NETWORK}/tokens/{{address}}")

    async def tokens(self, addresses: list[str]) -> dict:
        """No. 2: the same for up to 30 tokens at once. Unknown addresses are left out of the answer."""
        return await self.get(f"{NETWORK}/tokens/multi/{','.join(addresses)}", {"include": "top_pools", "include_composition": "true"},
                              ttl=TTL_PRICE, label=f"{NETWORK}/tokens/multi/{{addresses}}")

    async def token_info(self, address: str) -> dict:
        """No. 3: image, holders, authorities, creator's share, launchpad."""
        return await self.get(f"{NETWORK}/tokens/{address}/info", None, ttl=TTL_FACTS, label=f"{NETWORK}/tokens/{{address}}/info")

    async def candles(self, pool: str, token: str, timeframe: str, aggregate: int, limit: int, before: int | None = None) -> list:
        """No. 4 (one minute candle at a moment, `before` set) and No. 5 (the series to now).
        Prices are in dollars for `token`, whichever side of the pool it is on. Newest first."""
        params = {"aggregate": aggregate, "limit": limit, "currency": "usd", "token": token}
        if before is not None:
            params["before_timestamp"] = before
        answer = await self.get(f"{NETWORK}/pools/{pool}/ohlcv/{timeframe}", params,
                                ttl=TTL_CANDLE_AT if before is not None else TTL_SERIES,
                                label=f"{NETWORK}/pools/{{pool}}/ohlcv/{timeframe}")
        return ((answer.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []

    async def token_pools(self, address: str) -> dict:
        """No. 6: all pools of a token: which existed at the moment of a tip, how old the token is."""
        return await self.get(f"{NETWORK}/tokens/{address}/pools", {"page": 1, "include": "dex"},
                              ttl=TTL_FACTS, label=f"{NETWORK}/tokens/{{address}}/pools")

    async def trending(self) -> dict:
        """No. 7: trending pools on Solana over 24 hours."""
        return await self.get(f"{NETWORK}/trending_pools", {"page": 1, "duration": "24h"},
                              ttl=TTL_PRICE, label=f"{NETWORK}/trending_pools")

    async def pool(self, address: str) -> dict:
        """A pool by its address: links from DEX Screener and GeckoTerminal often carry the pool, not the token."""
        return await self.get(f"{NETWORK}/pools/{address}", None, ttl=TTL_PRICE, label=f"{NETWORK}/pools/{{pool}}")

    # ---------- machinery ----------

    async def get(self, path: str, params: dict | None, *, ttl: float, label: str) -> dict:
        key = (path, tuple(sorted((params or {}).items())))
        hit = self.cache.get(key)
        if hit and hit[0] > self.clock():
            if isinstance(hit[1], NotFound):
                raise hit[1]
            return hit[1]
        task = self.inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(self._fetch_and_keep(key, path, params, ttl, label))
            self.inflight[key] = task
            task.add_done_callback(lambda _t, k=key: self.inflight.pop(k, None))
        return await asyncio.shield(task)

    async def _fetch_and_keep(self, key, path, params, ttl, label) -> dict:
        if len(self.cache) > 5000:
            now = self.clock()
            self.cache = {k: v for k, v in self.cache.items() if v[0] > now}
        try:
            value = await self._fetch(path, params, label)
        except NotFound as e:
            self.cache[key] = (self.clock() + ttl, e)
            raise
        self.cache[key] = (self.clock() + ttl, value)
        return value

    async def _fetch(self, path: str, params: dict | None, label: str) -> dict:
        logged = self.prefix + label
        for attempt in range(len(RETRY_PAUSES) + 1):
            await self.limiter.wait()
            started = self.clock()
            try:
                r = await self.http.get(self.url + path, params=params, headers=self.headers)
            except httpx.HTTPError as e:
                await self._log(logged, 0, started)
                raise Unavailable(f"{logged}: {type(e).__name__}") from e
            await self._log(logged, r.status_code, started)
            if r.status_code == 429 and attempt < len(RETRY_PAUSES):
                log.warning("rate limited on %s, retrying in %ss", logged, RETRY_PAUSES[attempt])
                await self.sleep(RETRY_PAUSES[attempt])
                continue
            return self._read(r, logged)
        raise AssertionError("unreachable")

    @staticmethod
    def _read(r: httpx.Response, logged: str) -> dict:
        code = None
        try:
            body = r.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            status = body.get("status") if isinstance(body.get("status"), dict) else {}
            code = status.get("error_code")
        if r.status_code == 200:
            if not isinstance(body, dict):
                raise Unavailable(f"{logged}: unreadable answer", 200)
            return body
        if r.status_code == 404:
            raise NotFound(f"{logged}: not found", 404)
        if r.status_code in (401, 403) or code in (10005, 10010, 10011):
            raise NotOnPlan(f"{logged}: not on this plan or key (HTTP {r.status_code}, code {code})", r.status_code)
        raise Unavailable(f"{logged}: HTTP {r.status_code}", r.status_code)

    async def _log(self, path: str, status: int, started: float) -> None:
        if self.on_call:
            await self.on_call(path, status, int((self.clock() - started) * 1000))
