"""The Coingecko client: retries after 429, 404, broken network, cache, the call log, the plans."""
import asyncio

import httpx
import pytest

from receipts.coingecko import CoinGecko, NotFound, NotOnPlan, RateLimiter, Unavailable
from tests.helpers import raw

WOJAK = "8J69rbLTzWWgUJziFY8jeu5tDwEPBwUz4pKBMr5rpump"
TOKEN_ANSWER = raw("gt.token-data.include-top_pools.composition.WOJAK", samples=True)


class Server:
    """Answers from a script of (status, body) or exceptions, records every request."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, Exception):
            raise step
        return httpx.Response(step[0], json=step[1])


def client(server, plan="keyless", key=""):
    calls, pauses = [], []

    async def on_call(path, status, ms):
        calls.append((path, status))

    async def sleep(s):
        pauses.append(s)

    http = httpx.AsyncClient(transport=httpx.MockTransport(server))
    cg = CoinGecko(plan, key, http, on_call=on_call, sleep=sleep)
    return cg, calls, pauses


async def test_answer_is_cached_and_logged_without_addresses():
    server = Server((200, TOKEN_ANSWER))
    cg, calls, _ = client(server)
    a = await cg.token(WOJAK)
    b = await cg.token(WOJAK)
    assert a == b == TOKEN_ANSWER
    assert len(server.requests) == 1
    assert calls == [("/networks/solana/tokens/{address}", 200)]
    assert server.requests[0].url.params["include"] == "top_pools"


async def test_two_requests_at_once_make_one_call():
    server = Server((200, TOKEN_ANSWER))
    cg, _, _ = client(server)
    a, b = await asyncio.gather(cg.token(WOJAK), cg.token(WOJAK))
    assert a == b and len(server.requests) == 1


async def test_cache_expires():
    t = {"now": 1000.0}
    server = Server((200, TOKEN_ANSWER))
    http = httpx.AsyncClient(transport=httpx.MockTransport(server))
    cg = CoinGecko("keyless", "", http, clock=lambda: t["now"])
    await cg.token(WOJAK)
    t["now"] += 59
    await cg.token(WOJAK)
    assert len(server.requests) == 1
    t["now"] += 2
    await cg.token(WOJAK)
    assert len(server.requests) == 2


async def test_429_is_retried_after_5_then_15_seconds():
    server = Server((429, {"status": {"error_code": 429}}), (429, {}), (200, TOKEN_ANSWER))
    cg, calls, pauses = client(server)
    assert await cg.token(WOJAK) == TOKEN_ANSWER
    assert pauses == [5, 15]
    assert [s for _, s in calls] == [429, 429, 200]


async def test_429_gives_up_after_three_retries():
    server = Server((429, {}))
    cg, calls, pauses = client(server)
    with pytest.raises(Unavailable):
        await cg.token(WOJAK)
    assert pauses == [5, 15, 45] and len(server.requests) == 4


async def test_404_is_not_found_and_remembered():
    server = Server((404, raw("gt.token-data.404-not-found", samples=True)))
    cg, _, _ = client(server)
    for _ in range(2):
        with pytest.raises(NotFound):
            await cg.token(WOJAK)
    assert len(server.requests) == 1


async def test_broken_network_is_unavailable_and_not_cached():
    server = Server(httpx.ConnectError("down"), (200, TOKEN_ANSWER))
    cg, calls, _ = client(server)
    with pytest.raises(Unavailable):
        await cg.token(WOJAK)
    assert calls == [("/networks/solana/tokens/{address}", 0)]
    assert await cg.token(WOJAK) == TOKEN_ANSWER


async def test_server_error_and_garbage_are_unavailable():
    for step in [(500, {"error": "x"}), (502, None)]:
        cg, _, _ = client(Server(step))
        with pytest.raises(Unavailable):
            await cg.token(WOJAK)


async def test_plan_errors():
    cg, _, _ = client(Server((401, raw("cg-keyless.onchain-token-info.401-needs-key", samples=True))))
    with pytest.raises(NotOnPlan):
        await cg.token_info(WOJAK)
    cg, _, _ = client(Server((400, {"status": {"error_code": 10005, "error_message": "plan"}})), plan="demo", key="k")
    with pytest.raises(NotOnPlan):
        await cg.token(WOJAK)


async def test_key_goes_in_a_header_and_paths_get_onchain():
    server = Server((200, TOKEN_ANSWER))
    cg, calls, _ = client(server, plan="demo", key="CG-secret")
    await cg.token(WOJAK)
    req = server.requests[0]
    assert str(req.url).startswith("https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/")
    assert req.headers["x-cg-demo-api-key"] == "CG-secret" and "CG-secret" not in str(req.url)
    assert calls == [("/onchain/networks/solana/tokens/{address}", 200)]
    server = Server((200, TOKEN_ANSWER))
    cg, _, _ = client(server, plan="pro", key="CG-secret")
    await cg.token(WOJAK)
    assert str(server.requests[0].url).startswith("https://pro-api.coingecko.com/api/v3/onchain/")
    assert server.requests[0].headers["x-cg-pro-api-key"] == "CG-secret"
    with pytest.raises(ValueError):
        CoinGecko("pro", "", httpx.AsyncClient())


async def test_candles_query():
    candles = raw("gt.pool-ohlcv.minute.before_timestamp.JIMMY", samples=True)
    server = Server((200, candles))
    cg, _, _ = client(server)
    got = await cg.candles("POOL", "TOKEN", "minute", 1, 1, before=1795597200)
    assert got[0][0] == 1795597200
    assert dict(server.requests[0].url.params) == {"aggregate": "1", "limit": "1", "currency": "usd", "token": "TOKEN",
                                                   "before_timestamp": "1795597200"}


async def test_rate_limiter_waits_for_the_window():
    t = {"now": 0.0}
    waited = []

    async def sleep(s):
        waited.append(s)
        t["now"] += s

    lim = RateLimiter(3, clock=lambda: t["now"], sleep=sleep)
    for _ in range(3):
        await lim.wait()
    assert waited == []
    t["now"] = 10
    await lim.wait()
    assert len(waited) == 1 and 50 < waited[0] <= 50.1
