"""The price at the moment of a tip comes only from trades made before it: the close of the last full minute before
the minute the tip was posted in. The minute OHLCV endpoint is played here over hand-made candles, with the semantics
seen in the captured answers: newest first, every candle whose minute starts at or before before_timestamp."""
from receipts import texts
from receipts.db import user_ledger
from receipts.pipeline import Tip
from tests.conftest import USER
from tests.fakes import MINT
from tests.helpers import AS_OF

POOL = "PooL1111111111111111111111111111111111111111"
QUOTE = {"price_usd": "9.99", "pool": POOL}
M = AS_OF - AS_OF % 60 - 86400            # a minute that began a day before the clock


def candle(start, open_, close):
    return [start, open_, max(open_, close), min(open_, close), close, 1000.0]


def api(ctx, candles, other_pools=()):
    """The minute candles of POOL; other pools have none. Records every before_timestamp asked."""
    asked = []

    async def candles_of(pool, token, timeframe, aggregate, limit, before=None):
        asked.append((pool, limit, before))
        got = candles if pool == POOL else []
        return sorted((c for c in got if before is None or c[0] <= before), reverse=True)[:limit]

    async def token_pools(address):
        return {"data": [{"attributes": {"address": p, "reserve_in_usd": "1000"}} for p in other_pools]}

    ctx.cg.candles = candles_of
    ctx.cg.token_pools = token_pools
    return asked


async def test_tip_in_the_first_second_of_a_minute(ctx):
    asked = api(ctx, [candle(M - 60, 1.0, 1.1), candle(M, 1.1, 3.0)])     # the tip's own minute tripled the price
    price = await ctx.market.price_then(MINT["JIMMY"], QUOTE, M, False, "demo")
    assert (price.price, price.at, price.basis) == ("1.1", M - 60, "minute_candle")
    assert asked == [(POOL, 1, M - 1)]


async def test_tip_in_the_last_second_of_a_minute(ctx):
    api(ctx, [candle(M - 60, 1.0, 1.1), candle(M, 1.1, 3.0)])
    price = await ctx.market.price_then(MINT["JIMMY"], QUOTE, M + 59, False, "demo")
    assert (price.price, price.at) == ("1.1", M - 60)


async def test_quiet_pool_gives_its_last_earlier_trade_and_says_how_old_it_is(ctx):
    api(ctx, [candle(M - 3 * 3600, 2.0, 2.5), candle(M, 2.5, 7.0)])
    price = await ctx.market.price_then(MINT["JIMMY"], QUOTE, M + 30, False, "demo")
    assert (price.price, price.at) == ("2.5", M - 3 * 3600)
    r = {"basis": price.basis, "tipped_at": M + 30, "then_at": price.at}
    assert texts.then_note(r) == " (last trade 3 hours before the post)"


async def test_token_younger_than_an_hour_first_traded_in_the_minute_of_the_tip(ctx):
    # Trading began in the tip's own minute: nothing closed before it, so the receipt counts from the first trade,
    # at the open of that minute, not at its close.
    api(ctx, [candle(M, 0.5, 4.0), candle(M + 60, 4.0, 5.0)])
    price = await ctx.market.price_then(MINT["JIMMY"], QUOTE, M + 20, False, "demo")
    assert (price.price, price.at, price.basis) == ("0.5", M, "first_trade")


async def test_token_younger_than_an_hour_that_traded_before_the_tip(ctx):
    api(ctx, [candle(M - 20 * 60, 0.2, 0.3), candle(M - 60, 0.3, 0.4), candle(M, 0.4, 2.0)])
    price = await ctx.market.price_then(MINT["JIMMY"], QUOTE, M + 45, False, "demo")
    assert (price.price, price.at, price.basis) == ("0.4", M - 60, "minute_candle")


async def test_tip_before_the_first_trade_counts_from_it(ctx):
    asked = api(ctx, [candle(M + 7 * 60, 0.8, 1.6)], other_pools=["Other111111111111111111111111111111111111111"])
    price = await ctx.market.price_then(MINT["JIMMY"], QUOTE, M + 10, False, "demo")
    assert (price.price, price.at, price.basis) == ("0.8", M + 7 * 60, "first_trade")
    assert [a[0] for a in asked] == [POOL, "Other111111111111111111111111111111111111111", POOL]
    assert asked[-1] == (POOL, 1000, M + 1000 * 60 - 1)


async def test_no_trades_before_the_tip_or_in_the_window_after(ctx):
    api(ctx, [candle(M + 1000 * 60, 1.0, 1.0)])                              # the first trade came too late
    assert await ctx.market.price_then(MINT["JIMMY"], QUOTE, M + 5, False, "demo") is None
    filed = await ctx.pipeline.file(Tip(user_ledger(USER["id"]), "user", "user:5001", "Max", M + 5, "forward", USER["id"]),
                                    MINT["JIMMY"])
    assert filed.kind == "no_price"
    assert await ctx.store.all("SELECT * FROM receipts") == []


async def test_a_candle_from_the_tip_minute_is_never_used_even_if_the_api_sends_it(ctx):
    async def careless(pool, token, timeframe, aggregate, limit, before=None):
        return [candle(M, 1.0, 9.0)] if limit == 1 else []
    ctx.cg.candles = careless

    async def no_pools(address):
        return {"data": []}
    ctx.cg.token_pools = no_pools
    price = await ctx.market.price_then(MINT["JIMMY"], QUOTE, M + 10, False, "demo")
    assert price is None


def test_price_notes():
    def note(tipped_at, then_at, basis="minute_candle"):
        return texts.then_note({"basis": basis, "tipped_at": tipped_at, "then_at": then_at})
    assert note(M + 59, M - 60) == " (a minute before the post)"
    assert note(M + 10, M) == " (in the minute of the post)"            # a receipt filed before this rule
    assert note(M + 10, M - 2 * 86400) == " (last trade 2 days before the post)"
    assert note(M + 10, M + 10, "now") == "" and note(M + 10, M + 60, "first_trade") == ""
