"""Seals on Solana (sections 7.2 and 7.3), against a devnet node answering in shapes captured from it."""
import httpx
import pytest
from solders.keypair import Keypair

from receipts import keygen, seal
from receipts.app import create_app
from tests.conftest import USER
from tests.fakes import MINT, devnet
from tests.helpers import raw
from tests.test_api import signed

sealing = pytest.mark.parametrize("ctx", [str(Keypair())], indirect=True)


@pytest.fixture
async def api(ctx):
    app = create_app(ctx.settings, start_bot=False, run_jobs=False)
    app.state.ctx = ctx
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", headers=signed()) as client:
        yield client


async def paste(chat, ctx) -> dict:
    await chat.send(MINT["NEURABRAIN"])
    [r] = await ctx.store.all("SELECT * FROM receipts")
    return r


def test_memo_is_read_from_captured_transactions():
    assert seal.memo_in(raw("solana-rpc.getTransaction.memo", samples=True)["result"]) == "0a8b3e564a381bce"
    tx = devnet("getTransaction.memo")["result"]
    assert seal.memo_in(tx).startswith("APF1|")
    tx["meta"]["err"] = {"InstructionError": [0, {"Custom": 1}]}
    assert seal.memo_in(tx) is None
    assert seal.memo_in(None) is None


def test_payer_key_in_both_spellings():
    key = Keypair()
    assert seal.load_payer(str(key)) == key
    assert seal.load_payer(key.to_json() + "\n") == key


@sealing
async def test_receipt_is_sealed_and_checks_out(ctx, chat, api):
    r = await paste(chat, ctx)
    url = f"/api/receipts/{r['id']}"
    assert (await api.get(url)).json()["seal"] == {"state": "pending", "cluster": "devnet", "hash": r["seal_hash"]}
    await ctx.sealer.run()                       # sent
    await ctx.sealer.run()                       # confirmed, not final yet
    assert (await ctx.store.seal_of(r["id"]))["status"] == "sent"
    await ctx.sealer.run()                       # finalized
    s = await ctx.store.seal_of(r["id"])
    assert s["status"] == "sealed" and s["slot"] == devnet("getSignatureStatuses.finalized")["result"]["value"][0]["slot"]
    assert ctx.fake.devnet.memos == {s["signature"]: "receipts:v1:" + r["seal_hash"]}
    assert (await api.get(url)).json()["seal"] == {"state": "sealed", "cluster": "devnet", "at": s["sealed_at"],
                                                   "hash": r["seal_hash"], "signature": s["signature"]}
    assert (await api.get(url + "/seal-check")).json() == {"ok": True}
    await ctx.sealer.run()
    assert ctx.fake.devnet.calls.count("sendTransaction") == 1


@sealing
async def test_edited_receipt_no_longer_matches(ctx, chat, api):
    r = await paste(chat, ctx)
    for _ in range(3):
        await ctx.sealer.run()
    await ctx.store.run("UPDATE receipts SET price_then=? WHERE id=?", repr(float(r["price_then"]) / 2), r["id"])
    assert (await api.get(f"/api/receipts/{r['id']}/seal-check")).json() == {"ok": False}


@sealing
async def test_three_refusals_give_the_seal_up(ctx, chat, api, caplog):
    r = await paste(chat, ctx)
    ctx.fake.devnet.refuse_sends = 3
    for _ in range(4):
        await ctx.sealer.run()
    s = await ctx.store.seal_of(r["id"])
    assert (s["status"], s["attempts"]) == ("failed", 3)
    assert ctx.fake.devnet.calls.count("sendTransaction") == 3
    assert "given up after 3 tries" in caplog.text and "InvalidAccountForFee" in caplog.text
    assert (await api.get(f"/api/receipts/{r['id']}")).json()["seal"]["state"] == "failed"   # still "Sealing on Solana…"
    assert (await api.get(f"/api/receipts/{r['id']}/seal-check")).status_code == 404


@sealing
async def test_seals_wait_for_sol(ctx, chat, caplog):
    r = await paste(chat, ctx)
    ctx.fake.devnet.lamports = 0
    await ctx.sealer.run()
    await ctx.sealer.run()
    assert "sendTransaction" not in ctx.fake.devnet.calls
    assert (await ctx.store.seal_of(r["id"]))["attempts"] == 0
    assert caplog.text.count("seals wait") == 1
    ctx.fake.devnet.lamports = 10**9
    for _ in range(3):
        await ctx.sealer.run()
    assert (await ctx.store.seal_of(r["id"]))["status"] == "sealed"


@sealing
async def test_transaction_that_never_lands_is_sent_again(ctx, chat, clock):
    r = await paste(chat, ctx)
    await ctx.sealer.run()
    ctx.fake.devnet.statuses.clear()             # the node never heard of it
    await ctx.sealer.run()
    assert (await ctx.store.seal_of(r["id"]))["status"] == "sent"
    clock["t"] += seal.LOST_AFTER + 1
    await ctx.sealer.run()
    s = await ctx.store.seal_of(r["id"])
    assert (s["status"], s["attempts"], s["signature"]) == ("pending", 1, None)
    for _ in range(3):
        await ctx.sealer.run()
    assert (await ctx.store.seal_of(r["id"]))["status"] == "sealed"
    assert ctx.fake.devnet.calls.count("sendTransaction") == 2


@sealing
async def test_start_tells_where_the_sol_goes(ctx, caplog):
    ctx.fake.devnet.lamports = 0
    await ctx.sealer.prepare()
    assert ctx.sealer.address in caplog.text
    assert "The RPC faucet is closed on this cluster" in caplog.text


@sealing
async def test_forget_drops_the_queue(ctx, chat):
    await paste(chat, ctx)
    await ctx.store.forget_user(USER["id"])
    assert await ctx.store.all("SELECT * FROM seals") == []


async def test_without_a_key_nothing_is_sealed(ctx, chat, api):
    r = await paste(chat, ctx)
    assert ctx.sealer is None and await ctx.store.all("SELECT * FROM seals") == []
    assert (await api.get(f"/api/receipts/{r['id']}")).json()["seal"] == {"state": "off", "hash": r["seal_hash"]}
    assert ctx.fake.devnet.calls == []


def test_keygen_writes_the_key_for_the_owner_only(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("BOT_TOKEN=\nSOLANA_SEAL_SECRET=                      # empty: receipts are not sealed\n")
    assert keygen.main([str(env)]) == 0
    out = capsys.readouterr().out
    lines = env.read_text().splitlines()
    secret = lines[1].split("=", 1)[1]
    assert lines[0] == "BOT_TOKEN=" and len(lines) == 2
    assert str(seal.load_payer(secret).pubkey()) in out and secret not in out
    assert env.stat().st_mode & 0o777 == 0o600
    assert keygen.main([str(env)]) == 1
    assert env.read_text().splitlines()[1] == lines[1]
