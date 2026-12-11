"""The server side of the mini app's calls (webapp/js/api.js): signed requests only, the same JSON as
webapp/js/sample-data.js for the same tips, the error codes the app knows."""
import copy

import httpx
import pytest

from receipts.app import create_app
from receipts.db import user_ledger
from receipts.tg_auth import sign_init_data
from tests.conftest import TOKEN, USER
from tests.fakes import MINT, POOL, UNTRADED, WALLET
from tests.helpers import AS_OF, SAMPLE
from tests.test_bot import forward_all

OTHER = {"id": 777, "is_bot": False, "first_name": "Ann"}


def signed(user=USER, auth_date=AS_OF - 60, token=TOKEN) -> dict:
    data = sign_init_data({"query_id": "AAHdF6IQAAAAAN0XohDhrOrc", "user": user, "auth_date": auth_date, "signature": "sig"}, token)
    return {"authorization": "tma " + data}


@pytest.fixture
async def api(ctx):
    app = create_app(ctx.settings, start_bot=False, run_jobs=False)
    app.state.ctx = ctx
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", headers=signed()) as client:
        yield client


async def numbered(ctx) -> dict:
    rows = await ctx.store.all("SELECT r.*, s.title AS source_title FROM receipts r JOIN sources s ON s.id = r.source_id ORDER BY no")
    return {r["no"]: r for r in rows}


@pytest.fixture
async def tips23(chat, ctx):
    """The 23 tips of the prototype's ledger, filed through the bot."""
    await forward_all(chat, ctx)
    return await numbered(ctx)


@pytest.fixture
async def filed(tips23, chat, ctx):
    """And No. 24, the fresh paste the prototype shows apart from the ledger."""
    await chat.send(MINT["NEURABRAIN"])
    return await numbered(ctx)


def by_no(no):
    return next(r for r in SAMPLE["receipts"].values() if r["no"] == no)


def without(d, *paths):
    d = copy.deepcopy(d)
    for path in paths:
        *head, last = path.split(".")
        x = d
        for k in head:
            x = x[k]
        x.pop(last, None)
    return d


# ---------- the same numbers as the prototype ----------

async def test_every_receipt_matches_the_prototype(api, filed):
    assert len(filed) == 24
    for no, row in filed.items():
        want = by_no(no)
        got = (await api.get(f"/api/receipts/{row['id']}")).json()
        assert got["token"] == want["token"], no
        assert got["source"]["kind"] == want["source"]["kind"] and got["source"]["title"] == row["source_title"]
        assert got["tipped_at"] == want["tipped_at"], no
        assert got["then"] == want["then"], no
        assert got["now"] == want["now"], no
        for key in ("change_pct", "stake", "state", "peak", "series", "sell"):
            assert got[key] == want[key], (no, key)
        assert without(got["facts"], "chain.checked_at") == without(want["facts"], "chain.checked_at"), no
        assert got["seal"]["state"] == "off" and len(got["seal"]["hash"]) == 64
        assert got["wallet"] is None
        assert set(got) == set(want), no


async def test_ledger_matches_the_prototype(api, tips23):
    got = (await api.get("/api/ledger?scope=me")).json()
    want = SAMPLE["ledgers"]["me"]
    assert got["scope"] == want["scope"] and got["scopes"] == [want["scopes"][0]]
    assert (got["as_of"], got["stake_usd"], got["totals"]) == (want["as_of"], want["stake_usd"], want["totals"])
    assert got["wallet"] is None and got["wallet_available"] is False
    strip = lambda s: dict(without(s, "id"), bars=[(b["v"], b["state"]) for b in s["bars"]])
    assert [strip(s) for s in got["sources"]] == [strip(s) for s in want["sources"]]


async def test_every_source_matches_the_prototype(api, tips23, ctx):
    sources = {s["title"]: s for s in await ctx.store.sources_of_ledger(user_ledger(USER["id"]))}
    for sid, want in SAMPLE["sources"].items():
        got = (await api.get(f"/api/sources/{sources[want['source']['title']]['id']}")).json()
        assert without(got["source"], "id", "bars", "wallet") == without(want["source"], "id", "bars", "wallet"), sid
        assert [(b["v"], b["state"]) for b in got["source"]["bars"]] == [(b["v"], b["state"]) for b in want["source"]["bars"]]
        assert got["source"]["wallet"] is None
        assert (got["as_of"], got["scope_kind"]) == (want["as_of"], want["scope_kind"])
        assert [without(r, "id") for r in got["receipts"]] == [without(r, "id") for r in want["receipts"]], sid


async def test_example_ledger_is_open_to_everyone(api, ctx):
    got = (await api.get("/api/ledger?scope=example", headers=signed(OTHER))).json()
    assert got["scope"] == {"id": "example", "kind": "user", "title": "Live example"}
    assert got["totals"] == {"tips": 0, "sources": 0, "staked_usd": 0, "value_usd": 0} and got["sources"] == []


async def test_empty_ledger_matches_the_prototype(api):
    got = (await api.get("/api/ledger")).json()
    want = SAMPLE["ledgers"]["empty"]
    assert without(got, "wallet_available") == want


async def test_chat_ledger_by_link_is_remembered_for_the_viewer(api, ctx):
    await ctx.store.ensure_ledger("g:-100123", "chat", "Weekend Traders", link_token="k7Hc2Qp9")
    got = (await api.get("/api/ledger?scope=c_k7Hc2Qp9")).json()
    assert got["scope"] == {"id": "c_k7Hc2Qp9", "kind": "chat", "title": "Weekend Traders"}
    mine = (await api.get("/api/ledger?scope=me")).json()
    assert mine["scopes"] == [{"id": "me", "kind": "user", "title": "My tips"}, {"id": "c_k7Hc2Qp9", "kind": "chat", "title": "Weekend Traders"}]
    assert (await api.get("/api/ledger?scope=c_nope")).json() == {"error": {"code": "not_found", "input": None}}


# ---------- Add a tip ----------

async def test_add_tip_files_a_receipt_from_now(api, ctx):
    r = await api.post("/api/tips", json={"text": f"  https://pump.fun/coin/{MINT['NEURABRAIN']}  "})
    assert r.status_code == 200
    rid = r.json()["receipt_id"]
    got = (await api.get(f"/api/receipts/{rid}")).json()
    assert (got["via"], got["then"]["basis"], got["state"], got["source"]["title"]) == ("paste", "now", "new", "My own picks")
    assert got["series"] == [] and got["peak"] is None
    again = await api.post("/api/tips", json={"text": MINT["NEURABRAIN"]})
    assert again.json() == {"receipt_id": rid}


async def test_add_tip_by_pool_address(api):
    r = await api.post("/api/tips", json={"text": POOL["JIMMY"]})
    got = (await api.get(f"/api/receipts/{r.json()['receipt_id']}")).json()
    assert got["token"]["symbol"] == "JIMMY"


@pytest.mark.parametrize("text,status,code,input", [
    ("buy BONK", 400, "no_address", "buy BONK"),
    ("0x6982508145454Ce325dDbE47a25d4ec3d2311933", 400, "not_solana", "0x6982508145454Ce325dDbE47a25d4ec3d2311933"),
    (WALLET, 400, "wallet_not_token", WALLET),
    (UNTRADED, 400, "no_pool", UNTRADED),
    ("4" * 32, 400, "no_address", "4" * 32),
])
async def test_add_tip_refusals(api, text, status, code, input):
    r = await api.post("/api/tips", json={"text": text})
    assert (r.status_code, r.json()) == (status, {"error": {"code": code, "input": input}})


async def test_add_tip_while_market_data_is_down(api, ctx):
    ctx.fake.down = True
    r = await api.post("/api/tips", json={"text": MINT["JIMMY"]})
    assert (r.status_code, r.json()["error"]["code"]) == (503, "unavailable")
    assert await ctx.store.all("SELECT * FROM receipts") == []


# ---------- access ----------

async def test_requests_must_be_signed_by_telegram_for_this_bot(api):
    for headers in ({"authorization": ""}, {"authorization": "Bearer x"}, signed(token="987654321:OTHER"),
                    signed(auth_date=AS_OF - 86400 - 60)):
        r = await api.get("/api/ledger", headers=headers)
        assert (r.status_code, r.json()["error"]["code"]) == (401, "unauthorized")


async def test_receipts_and_sources_open_by_id_for_anyone_with_the_link(api, filed):
    row = filed[5]
    r = await api.get(f"/api/receipts/{row['id']}", headers=signed(OTHER))
    assert r.status_code == 200 and r.json()["token"]["symbol"] == "JIMMY"
    assert (await api.get("/api/receipts/r_nope")).json() == {"error": {"code": "not_found", "input": None}}
    assert (await api.get("/api/sources/s_nope")).status_code == 404


async def test_my_ledger_is_only_mine(api, filed):
    other = (await api.get("/api/ledger?scope=me", headers=signed(OTHER))).json()
    assert other["totals"]["tips"] == 0


async def test_market_data_down_with_nothing_cached(api, filed, ctx, clock):
    clock["t"] += 3 * 3600          # every stored price is older than the two hours a list may show
    ctx.fake.down = True
    r = await api.get("/api/ledger")
    assert (r.status_code, r.json()) == (503, {"error": {"code": "unavailable", "input": None}})


async def test_stale_prices_are_shown_for_a_while(api, filed, ctx, clock):
    clock["t"] += 30 * 60
    ctx.fake.down = True
    r = await api.get("/api/ledger")
    assert r.status_code == 200 and r.json()["totals"]["tips"] == 24


async def test_wallet_and_seal_check_are_not_on_yet(api, filed):
    assert (await api.put("/api/wallet", json={"address": WALLET})).json()["error"]["code"] == "unavailable"
    assert (await api.delete("/api/wallet")).json()["error"]["code"] == "unavailable"
    assert (await api.get(f"/api/receipts/{filed[1]['id']}/seal-check")).status_code == 404


# ---------- the page itself ----------

async def test_index_names_the_bot_and_is_not_cached(api, ctx):
    ctx.bot_username = "SomeReceiptsBot"
    r = await api.get("/")
    assert r.status_code == 200 and 'window.RECEIPTS_BOT = "SomeReceiptsBot";' in r.text
    assert r.headers["cache-control"] == "no-cache"
    assert (await api.get("/js/api.js")).headers["cache-control"] == "no-cache"
    assert (await api.get("/api/ledger")).headers["cache-control"] == "no-store"
    font = await api.get("/fonts/geist-latin.woff2")
    assert font.status_code == 200 and font.headers["cache-control"] == "public, max-age=31536000, immutable"


async def test_app_starts_and_stops_cleanly(tmp_path, clock):
    from receipts.config import Settings
    settings = Settings(db_path=str(tmp_path / "x.db"))
    app = create_app(settings, start_bot=True, run_jobs=False)
    async with app.router.lifespan_context(app):
        assert app.state.ctx.bot is None and app.state.ctx.settings.data_plan == "keyless"
    assert (tmp_path / "x.db").exists()


async def test_polling_stops_with_the_app(tmp_path, clock, monkeypatch, caplog):
    import asyncio

    from aiogram.methods import GetUpdates

    import receipts.app
    from receipts.bot import make_bot
    from receipts.config import Settings
    from tests.fakes import FakeTelegram

    class LongPoll(FakeTelegram):
        async def make_request(self, bot, method, timeout=None):
            if isinstance(method, GetUpdates):
                self.calls.append(method)
                await asyncio.sleep(30)          # a long poll nobody answers
                return []
            return await super().make_request(bot, method, timeout)

    caplog.set_level("INFO")
    session = LongPoll()
    monkeypatch.setattr(receipts.app, "make_bot", lambda token: make_bot(token, session=session))
    app = create_app(Settings(bot_token=TOKEN, db_path=str(tmp_path / "x.db")), start_bot=True, run_jobs=False)
    async with app.router.lifespan_context(app):
        for _ in range(100):
            if any(isinstance(c, GetUpdates) for c in session.calls):
                break
            await asyncio.sleep(0.01)
        assert any(isinstance(c, GetUpdates) for c in session.calls)
    left = [t for t in asyncio.all_tasks() if "Dispatcher._polling" in repr(t.get_coro())]
    assert left == [] and "Polling stopped" in caplog.text and "Failed to fetch updates" not in caplog.text
