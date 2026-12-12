"""The server's formulas against the prototype: the same captured answers must give the same
figures that webapp/js/sample-data.js shows, to the cent."""
import pytest

from receipts import formulas as F
from tests.helpers import AS_OF, SAMPLE, TIPS, raw

SOURCES = {s["id"]: s for s in TIPS["sources"]}
ORDERED = sorted(TIPS["tips"], key=lambda t: t["at"])
MINTS = {}


def build(sym: str):
    tok = raw(f"token.{sym}")
    quotes = F.quotes_from_answer(tok)
    mint = tok["data"]["attributes"]["address"]
    MINTS[sym] = mint
    quote = quotes[mint]
    info = raw(f"info.{sym}")["data"]["attributes"]
    chain = F.chain_from(raw(f"chain.{sym}")["result"]["value"])
    return {
        "quote": quote,
        "token": F.token_card(quote, info),
        "sell": F.sell_block(quote),
        "facts": F.facts_block(info, F.first_seen(raw(f"pools.{sym}")), chain, AS_OF - 60, quote["launchpad"]),
        "price_now": float(quote["price_usd"]),
    }


@pytest.mark.parametrize("no,tip", list(enumerate(ORDERED, start=1)), ids=[t["token"] for t in ORDERED])
def test_receipt_matches_prototype(no, tip):
    sym = tip["token"]
    want = SAMPLE["receipts"]["r_" + sym.lower()]
    b = build(sym)
    t = F.iso_ts(tip["at"])
    candle = max(c for c in raw(f"then.{sym}")["data"]["attributes"]["ohlcv_list"] if c[0] < t - t % 60)   # the last full minute before the tip's
    price_then = candle[4]
    st = F.stake(price_then, b["price_now"], b["sell"], "minute_candle", t, AS_OF)
    ch = F.chart(raw(f"since.{sym}")["data"]["attributes"]["ohlcv_list"], t, price_then, b["price_now"], AS_OF)

    assert want["no"] == no
    assert st["state"] == want["state"]
    assert st["stake"] == want["stake"]
    assert st["change_pct"] == want["change_pct"]
    assert b["sell"] == want["sell"]
    assert b["facts"] == want["facts"]
    assert b["token"] == want["token"]
    assert want["then"] == {"price_usd": price_then, "at": candle[0], "basis": "minute_candle"}
    assert want["now"]["price_usd"] == b["price_now"]
    assert ch["peak"] == want["peak"]
    assert ch["series"] == want["series"]
    fp = F.fingerprint(no, tip["source"], b["token"]["address"], t, F.price_string(price_then), b["sell"]["pool"]["address"])
    assert fp == want["seal"]["hash"]


def test_fresh_receipt_is_tracking():
    f = TIPS["fresh"]
    want = SAMPLE["receipts"]["r_fresh"]
    b = build(f["token"])
    st = F.stake(b["price_now"], b["price_now"], b["sell"], "now", AS_OF, AS_OF)
    assert st["state"] == "new" == want["state"]
    assert st["stake"] == want["stake"]
    assert st["change_pct"] == want["change_pct"] == 0
    assert b["sell"] == want["sell"]
    assert b["facts"] == want["facts"]


def test_tracking_ends_after_an_hour():
    sell = {"state": "easy", "other_side_usd": 50000.0}
    assert F.stake(1.0, 1.0, sell, "now", 1000, 1000 + F.NEW_FOR - 1)["state"] == "new"
    assert F.stake(1.0, 1.0, sell, "now", 1000, 1000 + F.NEW_FOR)["state"] == "even"
    assert F.stake(1.0, 1.0, sell, "minute_candle", 1000, 1001)["state"] == "even"


def rows_of(source_id):
    rows = []
    for no, tip in enumerate(ORDERED, start=1):
        if tip["source"] != source_id:
            continue
        r = SAMPLE["receipts"]["r_" + tip["token"].lower()]
        rows.append({"id": r["id"], "tipped_at": r["tipped_at"], "state": r["state"], "stake": r["stake"]})
    return rows


@pytest.mark.parametrize("source_id", [s["id"] for s in TIPS["sources"]])
def test_source_score_matches_prototype(source_id):
    got = F.source_summary(SOURCES[source_id], rows_of(source_id))
    want = SAMPLE["sources"][source_id]["source"]
    for key in ("tips", "staked_usd", "value_usd", "bars", "first_at", "last_at", "counts"):
        assert got[key] == want[key], key


def test_ledger_totals_match_prototype():
    body = F.ledger_body([F.source_summary(SOURCES[s], rows_of(s)) for s in SOURCES])
    want = SAMPLE["ledgers"]["me"]
    assert body["totals"] == want["totals"]
    assert body["sources"] == want["sources"]


def test_sell_states_at_the_edges():
    # Y below $10 or no trades: can't be sold
    assert F.sell_state(9.99, 100) == "none"
    assert F.sell_state(5000, 0) == "none"
    # loss on a $100 sale: 1 - Y / (Y + 100); 10 % at Y = 900, 1 % at Y = 9 900
    assert F.sell_state(899, 5) == "hard"
    assert F.sell_state(901, 5) == "discount"
    assert F.sell_state(9899, 5) == "discount"
    assert F.sell_state(9901, 5) == "easy"


def test_outcome_states_at_the_edges():
    assert F.outcome_state(0.99, "easy") == "dead"
    assert F.outcome_state(500, "none") == "dead"
    assert F.outcome_state(49.99, "easy") == "lost"
    assert F.outcome_state(50, "easy") == "down"
    assert F.outcome_state(90, "easy") == "even"
    assert F.outcome_state(110, "easy") == "up"


def test_dead_token_is_worth_zero():
    sell = {"state": "none", "other_side_usd": 3.0}
    o = F.outcome(1.0, 5.0, sell)
    assert o["value"] == 0.0 and o["state"] == "dead"


def test_chain_flags_from_token2022_extensions():
    # PYUSD has a permanent delegate; its transfer fee is 0 bp and its transfer hook has no program, so no flags for those
    pyusd = F.chain_from(raw("solana-rpc.getAccountInfo.mint-PYUSD-token2022", samples=True)["result"]["value"])
    assert pyusd["flags"] == [{"kind": "permanent_delegate"}]
    assert pyusd["mint_authority"] and pyusd["freeze_authority"]
    jimmy = F.chain_from(raw("solana-rpc.getAccountInfo.mint-JIMMY-token2022", samples=True)["result"]["value"])
    assert jimmy["flags"] == [] and jimmy["mint_authority"] is None


def test_authorities_fall_back_to_coingecko_when_solana_is_silent():
    info = raw("gt.token-info.WOJAK", samples=True)["data"]["attributes"]
    facts = F.facts_block(info, 1700000000, None, None, None)
    assert facts["mint_authority"] == "no" and facts["freeze_authority"] == "no" and facts["chain"] is None
    facts = F.facts_block(None, 1700000000, None, None, None)
    assert facts["mint_authority"] is None and facts["holders"] is None and facts["gt_score"] is None


def test_token_picture_only_from_an_address():
    quote = {"token": "T", "symbol": "TKN", "name": "Token"}
    assert F.token_card(quote, {"image": {"small": "https://assets.geckoterminal.com/abc"}})["image"] == "https://assets.geckoterminal.com/abc"
    assert F.token_card(quote, {"image": {"small": "missing_small.png"}})["image"] is None
    assert F.token_card(quote, None) == {"address": "T", "symbol": "TKN", "name": "Token", "image": None, "nsfw": False}
