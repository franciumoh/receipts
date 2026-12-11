"""The pipeline without the bot: the trending source, the price jobs, kept tips, the price at the tip."""
import httpx
import pytest

from receipts.app import refresh_prices, retry_kept_tips, trending
from receipts.db import EXAMPLE, user_ledger
from receipts.market import DataUnavailable
from receipts.pipeline import Tip
from tests.conftest import USER, ts
from tests.fakes import MINT, POOL
from tests.helpers import AS_OF, raw


QUIET = {"data": {"attributes": {"ohlcv_list": []}}}


def tip(at, kind="user", key="user:5001", title="Max", via="forward"):
    return Tip(user_ledger(USER["id"]), kind, key, title, at, via, USER["id"])


async def test_trending_source_fills_the_example_ledger(ctx, clock):
    assert await ctx.pipeline.trending_due()
    await trending(ctx)
    [r] = await ctx.store.receipts_of_ledger(EXAMPLE)
    src = await ctx.store.source_by_id(r["source_id"])
    assert (r["token"], r["via"], r["basis"], r["tipped_at"]) == (MINT["TWO"], "auto", "now", AS_OF)
    assert (src["kind"], src["title"], src["ledger_id"]) == ("list", "Trending on Solana", EXAMPLE)
    await trending(ctx)                                   # not due again for six hours
    assert len(await ctx.store.receipts_of_ledger(EXAMPLE)) == 1
    clock["t"] += 6 * 3600
    await trending(ctx)
    tokens = [r["token"] for r in await ctx.store.receipts_of_ledger(EXAMPLE)]
    # TWO was picked this week; the next two pools' tokens are unknown to the captured answers, so FUNNY is next
    assert tokens == [MINT["TWO"], MINT["FUNNY"]]
    ledger = await ctx.views.ledger(1, "example")
    assert [(s["title"], s["kind"], s["tips"]) for s in ledger["sources"]] == [("Trending on Solana", "list", 2)]


async def test_trending_list_unavailable(ctx):
    ctx.fake.queue.append(("/trending_pools", httpx.Response(500, json={"error": "x"})))
    with pytest.raises(DataUnavailable):
        await ctx.pipeline.trending_tip()
    assert await ctx.store.receipts_of_ledger(EXAMPLE) == []


async def test_prices_are_refreshed_by_tier(ctx, clock):
    for sym, at in (("JIMMY", "2026-11-25T09:00:00Z"), ("WIF", "2026-11-28T16:00:00Z")):
        filed = await ctx.pipeline.file(tip(ts(at)), MINT[sym])
        assert filed.kind == "receipt"
    await ctx.store.run("UPDATE receipts SET tipped_at=? WHERE token=?", AS_OF - 40 * 86400, MINT["WIF"])
    multi = lambda: [c.split("?")[0] for c in ctx.fake.calls if "/tokens/multi/" in c]
    await refresh_prices(ctx)
    assert multi() == []                                   # quotes are fresh
    clock["t"] += 601                                      # a tip younger than 30 days: every 10 minutes
    await refresh_prices(ctx)
    assert multi() == [f"/api/v2/networks/solana/tokens/multi/{MINT['JIMMY']}"]
    clock["t"] += 3600                                     # older: every hour
    await refresh_prices(ctx)
    assert sorted(multi()[-1].split("/")[-1].split(",")) == sorted([MINT["JIMMY"], MINT["WIF"]])
    ctx.market.opened(MINT["WIF"])                         # someone has its receipt open: every minute
    clock["t"] += 61
    ctx.cg.cache.clear()
    await refresh_prices(ctx)
    assert multi()[-1].endswith("/" + MINT["WIF"]) and len(multi()) == 3


async def test_kept_tip_becomes_a_receipt_when_data_is_back(ctx):
    ctx.fake.down = True
    filed = await ctx.pipeline.file(tip(ts("2026-11-25T09:00:00Z")), MINT["JIMMY"])
    assert filed.kind == "pending"
    await retry_kept_tips(ctx)
    assert (await ctx.store.receipt(filed.receipt["id"]))["status"] == "pending"
    ctx.fake.down = False
    await retry_kept_tips(ctx)
    r = await ctx.store.receipt(filed.receipt["id"])
    assert (r["status"], r["basis"]) == ("ok", "minute_candle") and len(r["seal_hash"]) == 64


async def test_kept_pool_address_turns_into_its_token(ctx):
    ctx.fake.down = True
    first = await ctx.pipeline.file(tip(ts("2026-11-25T09:00:00Z")), POOL["JIMMY"])
    ctx.fake.down = False
    await retry_kept_tips(ctx)
    r = await ctx.store.receipt(first.receipt["id"])
    assert (r["status"], r["token"]) == ("ok", MINT["JIMMY"])


async def test_kept_pool_address_that_duplicates_a_receipt_is_dropped(ctx):
    ctx.fake.down = True
    kept = await ctx.pipeline.file(tip(ts("2026-11-25T09:00:00Z")), POOL["JIMMY"])
    ctx.fake.down = False
    done = await ctx.pipeline.file(tip(ts("2026-11-25T09:00:00Z")), MINT["JIMMY"])
    await retry_kept_tips(ctx)
    assert await ctx.store.receipt(kept.receipt["id"]) is None
    assert (await ctx.store.receipt(done.receipt["id"]))["status"] == "ok"


async def test_price_from_another_pool_when_the_main_one_was_quiet(ctx):
    # The main pool has no candle at or before the tip; of the other pools, the third by money traded then.
    pools = sorted((p for p in raw("pools.JIMMY")["data"] if p["attributes"]["address"] != POOL["JIMMY"]),
                   key=lambda p: -float(p["attributes"]["reserve_in_usd"]))
    second = pools[2]["attributes"]["address"]
    ctx.fake.queue.append((f"/pools/{POOL['JIMMY']}/ohlcv/minute?aggregate=1&limit=1&", httpx.Response(200, json=QUIET)))
    ctx.fake.more_pools[second] = "JIMMY"
    filed = await ctx.pipeline.file(tip(ts("2026-11-25T09:00:00Z")), MINT["JIMMY"])
    assert (filed.kind, filed.receipt["pool"], filed.receipt["basis"]) == ("receipt", second, "minute_candle")
    asked = [c.split("/ohlcv/")[0].split("/")[-1] for c in ctx.fake.calls if "/ohlcv/" in c]
    assert asked == [POOL["JIMMY"]] + [p["attributes"]["address"] for p in pools[:3]]


async def test_at_most_five_other_pools_are_tried(ctx):
    ctx.fake.queue.append((f"/pools/{POOL['JIMMY']}/ohlcv/minute?aggregate=1&limit=1&", httpx.Response(200, json=QUIET)))
    ctx.fake.launched_at[POOL["JIMMY"]] = ts("2026-11-25T08:55:00Z")
    filed = await ctx.pipeline.file(tip(ts("2026-11-25T08:50:00Z")), MINT["JIMMY"])
    asked = [c.split("/ohlcv/")[0].split("/")[-1] for c in ctx.fake.calls if "/ohlcv/" in c]
    assert len(asked) == 1 + 5 + 1 and asked[-1] == POOL["JIMMY"]
    assert filed.receipt["basis"] == "first_trade"
    assert ts("2026-11-25T08:55:00Z") <= filed.receipt["then_at"] <= ts("2026-11-25T09:00:00Z")


async def test_rate_limited_while_pricing_keeps_the_tip(ctx):
    async def no_sleep(_s):
        return None
    ctx.cg.sleep = no_sleep
    for _ in range(4):
        ctx.fake.queue.append(("/ohlcv/minute", httpx.Response(429, json={})))
    filed = await ctx.pipeline.file(tip(ts("2026-11-25T09:00:00Z")), MINT["JIMMY"])
    assert filed.kind == "pending" and filed.receipt["status"] == "pending"
    assert len([c for c in ctx.fake.calls if "/ohlcv/" in c]) == 4


async def test_tip_from_a_fresh_forward_uses_the_price_now(ctx):
    filed = await ctx.pipeline.file(tip(AS_OF - 5 * 60), MINT["JIMMY"])
    assert (filed.receipt["basis"], filed.receipt["then_at"]) == ("now", AS_OF)


async def test_tip_older_than_six_months_on_the_analyst_plan(ctx):
    ctx.pipeline.plan = "pro"
    filed = await ctx.pipeline.file(tip(AS_OF - 200 * 86400), MINT["JIMMY"])
    # the captured candles start in November; asking before them gives the first trade window or nothing
    assert filed.kind in ("receipt", "no_price")
    assert any("before_timestamp" in c for c in ctx.fake.calls)
