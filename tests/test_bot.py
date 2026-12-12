"""The bot in a private chat, fed real-shaped Telegram updates; replies are checked against the bot texts.
Market data comes from captured answers (tests/fakes.py), the clock stands at their capture time."""
import asyncio
import dataclasses

from aiogram.methods import AnswerCallbackQuery, DeleteMessage, EditMessageText, SendMessage

from receipts import texts
from receipts.db import user_ledger
from tests.conftest import USER, ts
from tests.fakes import MINT, POOL, UNTRADED, WALLET
from tests.helpers import AS_OF, TIPS

CG = texts.CG
GEMS = {"type": "channel", "chat": {"id": -1001000000001, "title": "Early Gems Club", "username": "earlygemsclub", "type": "channel"}}
ORIGINS = {
    "s_gems": GEMS,
    "s_max": {"type": "user", "sender_user": {"id": 5001, "is_bot": False, "first_name": "Max"}},
    "s_leo": {"type": "hidden_user", "sender_user_name": "Uncle Leo"},
    "s_dina": {"type": "user", "sender_user": {"id": 5002, "is_bot": False, "first_name": "Dina"}},
}


def origin(source, at, message_id=1):
    o = dict(ORIGINS[source], date=at)
    if o["type"] == "channel":
        o["message_id"] = message_id
    return o


async def forward_all(chat, ctx):
    """Every tip of the prototype, oldest first, as it would arrive: forwards, and the person's own picks
    filed at their original time so the numbering matches the prototype's."""
    from receipts.pipeline import Tip
    last = None
    for i, tip in enumerate(sorted(TIPS["tips"], key=lambda t: t["at"])):
        at, mint = ts(tip["at"]), MINT[tip["token"]]
        if tip["source"] == "s_self":
            await ctx.pipeline.file(Tip(user_ledger(USER["id"]), "self", "self", "My own picks", at, "forward", USER["id"]), mint)
            continue
        last = await chat.send(f"New gem {mint} buy now", forward_origin=origin(tip["source"], at, i + 1))
    return last


async def test_forwarded_tip_gives_the_receipt_from_the_bot_texts(chat, ctx):
    last = await forward_all(chat, ctx)
    assert last == ["\n".join([
        "<b>Receipt No. 23</b> · tip from <b>Early Gems Club</b>",
        "NETs, posted 16 hours ago",
        "",
        "Price then $0.000125 (a minute before the post)",   # the last full minute before the tip's own
        "Price now $0.00000124",   # fmt.js writes three meaningful digits; the bot texts example rounds it
        "",
        "<b>$100 then → $0.00 now</b> (−99%)",
        "It can't be sold: almost no money is left in its pool.",
        "",
        "Your other 8 tips from Early Gems Club: 1 in profit, $100 on each → $38.68 on average.",
        "",
        CG,
    ])]
    sent = chat.session.sent()[-1]
    rows = sent.reply_markup.inline_keyboard
    assert rows[0][0].text == "Open receipt" and rows[0][0].web_app.url.startswith("https://receipts.example/?open=r_")
    assert rows[1][0].text == "Early Gems Club's record" and rows[1][0].web_app.url.startswith("https://receipts.example/?open=s_")


async def test_first_tip_of_a_source(chat):
    jimmy = next(t for t in TIPS["tips"] if t["token"] == "JIMMY")
    out = await chat.send(f"{MINT['JIMMY']}", forward_origin=origin("s_max", ts(jimmy["at"])))
    assert out[0].splitlines()[:2] == ["<b>Receipt No. 1</b> · tip from <b>Max</b>", "JIMMY, posted 16 days ago"]
    assert "<b>$100 then → $8.76 now</b> (−91%)" in out[0]
    assert "Easy to sell today." in out[0]
    assert "First tip from Max on file." in out[0]
    assert len(chat.session.sent()[-1].reply_markup.inline_keyboard) == 1


async def test_all_four_kinds_of_forward_origin(chat, ctx):
    at = ts("2026-11-25T09:00:00Z")
    group = {"type": "chat", "sender_chat": {"id": -1002000000002, "title": "Weekend Traders", "type": "supergroup"}, "date": at}
    for o, title in [(origin("s_gems", at), "Early Gems Club"), (origin("s_max", at), "Max"),
                     (origin("s_leo", at), "Uncle Leo"), (group, "Weekend Traders")]:
        out = await chat.send(MINT["JIMMY"], forward_origin=o)
        assert f"tip from <b>{title}</b>" in out[0]
    sources = await ctx.store.sources_of_ledger(user_ledger(USER["id"]))
    assert sorted((s["kind"], s["key"]) for s in sources) == [
        ("channel", "channel:-1001000000001"), ("chat", "chat:-1002000000002"), ("hidden_user", "hidden:Uncle Leo"), ("user", "user:5001")]


async def test_same_tip_again_is_already_on_file(chat):
    nets = next(t for t in TIPS["tips"] if t["token"] == "NETs")
    o = origin("s_gems", ts(nets["at"]))
    await chat.send(MINT["NETs"], forward_origin=o)
    out = await chat.send(f"repost {MINT['NETs']}", forward_origin=o)
    assert out == ["Already on file: <b>Receipt No. 1</b>, NETs from Early Gems Club.\n$100 then → $0.00 now (−99%)."]


async def test_two_identical_forwards_at_once_make_one_receipt(chat, ctx):
    o = origin("s_max", ts("2026-11-25T09:00:00Z"))
    await asyncio.gather(chat.send(MINT["JIMMY"], forward_origin=o), chat.send(MINT["JIMMY"], forward_origin=o))
    sent = chat.session.texts()
    assert len(sent) == 2
    assert sorted(t.splitlines()[0] for t in sent) == ["<b>Receipt No. 1</b> · tip from <b>Max</b>",
                                                       "Already on file: <b>Receipt No. 1</b>, JIMMY from Max."]
    assert await ctx.store.count_receipts(user_ledger(USER["id"])) == 1


async def test_pasted_address_tracks_from_now(chat):
    out = await chat.send(f"https://pump.fun/coin/{MINT['NEURABRAIN']}")
    assert out == ["\n".join([
        "<b>Receipt No. 1</b> · NEURABRAIN",
        "Price now $0.00000378. Tracking starts now.",
        "",
        "Before you decide:",
        "· still on its launchpad, 47% of the way to open trading",
        "· 47 wallets hold it, the 10 biggest hold 99%",
        "· selling $100 of it today would return about $90.18",
        "",
        CG,
    ])]


async def test_pasted_older_token(chat):
    out = await chat.send(MINT["WOJAK"])
    lines = out[0].splitlines()
    assert lines[0] == "<b>Receipt No. 1</b> · WOJAK"
    assert lines[4] == "· trading for at least 13 months"   # older than 180 days (build spec, token age)
    assert lines[5] == "· 18,792 wallets hold it, the 10 biggest hold 30%"


async def test_five_tokens_in_one_message(chat):
    out = await chat.send(" ".join(MINT[s] for s in ("JIMMY", "NETs", "WOJAK", "BONK", "WIF")))
    assert out[0] == "This message names 5 tokens. Here are receipts for the first three."
    assert [o.splitlines()[0] for o in out[1:]] == ["<b>Receipt No. 1</b> · JIMMY", "<b>Receipt No. 2</b> · NETs", "<b>Receipt No. 3</b> · WOJAK"]


async def test_refusals(chat):
    assert await chat.send("buy BONK now!!") == [texts.NO_TOKEN]
    assert await chat.send("0x6982508145454Ce325dDbE47a25d4ec3d2311933") == [texts.OTHER_NETWORK]
    assert await chat.send(f"my wallet {WALLET}") == [texts.WALLET]
    assert chat.session.sent()[-1].reply_markup.inline_keyboard[0][0].text == "Open my receipts"
    assert await chat.send(UNTRADED) == [texts.NOT_TRADED]
    assert await chat.send("4" * 32) == [texts.NO_TOKEN]       # a valid address of nothing at all
    assert await chat.send(None, caption=None) == [texts.NO_TOKEN]   # a sticker or a photo without words


async def test_pool_address_in_a_link_means_its_token(chat):
    out = await chat.send(f"https://dexscreener.com/solana/{POOL['JIMMY'].lower() if False else POOL['JIMMY']}")
    assert out[0].splitlines()[0] == "<b>Receipt No. 1</b> · JIMMY"


async def test_tip_before_the_first_trade(chat, ctx):
    ctx.fake.launched_at[POOL["JIMMY"]] = 1795597150
    out = await chat.send(MINT["JIMMY"], forward_origin=origin("s_max", 1795597100))
    assert out[0].splitlines()[1] == "JIMMY, posted 16 days ago, before anyone had traded it. Counted from the first trade, 2 minutes later."
    r = (await ctx.store.receipts_of_ledger(user_ledger(USER["id"])))[0]
    assert (r["basis"], r["then_at"]) == ("first_trade", 1795597200)


async def test_tip_in_the_minute_trading_began(chat, ctx):
    ctx.fake.launched_at[POOL["JIMMY"]] = 1795597080
    out = await chat.send(MINT["JIMMY"], forward_origin=origin("s_max", 1795597130))
    assert out[0].splitlines()[1] == "JIMMY, posted 16 days ago, as trading in it began. Counted from its first trade."
    r = (await ctx.store.receipts_of_ledger(user_ledger(USER["id"])))[0]
    assert (r["basis"], r["then_at"], r["price_then"]) == ("first_trade", 1795597080, repr(0.0014001931360623494))


async def test_tip_older_than_six_months_without_analyst(chat, ctx):
    out = await chat.send(MINT["JIMMY"], forward_origin=origin("s_max", AS_OF - 200 * 86400))
    assert out == [texts.TOO_OLD]
    assert await ctx.store.all("SELECT * FROM receipts") == []
    assert not any("/ohlcv/" in c for c in ctx.fake.calls)        # nothing asked that the plan can't answer


async def test_data_down_keeps_the_tip_and_sends_the_receipt_later(chat, ctx, clock):
    from receipts.app import retry_kept_tips
    ctx.fake.down = True
    jimmy = next(t for t in TIPS["tips"] if t["token"] == "JIMMY")
    out = await chat.send(MINT["JIMMY"], forward_origin=origin("s_max", ts(jimmy["at"])))
    assert out == [texts.DATA_DOWN]
    assert [r["status"] for r in await ctx.store.all("SELECT status FROM receipts")] == ["pending"]
    ctx.bot = chat.bot
    ctx.fake.down = False
    await retry_kept_tips(ctx)
    later = chat.session.texts()[-1]
    assert later.startswith("<b>Receipt No. 1</b> · tip from <b>Max</b>") and "$8.76" in later


async def test_data_down_for_fifteen_minutes(chat, ctx, clock):
    from receipts.app import retry_kept_tips
    ctx.bot = chat.bot
    ctx.fake.down = True
    await chat.send(MINT["JIMMY"], forward_origin=origin("s_max", ts("2026-11-25T09:00:00Z")))
    clock["t"] += 16 * 60
    await retry_kept_tips(ctx)
    assert chat.session.texts()[-1] == texts.DATA_LATE
    assert (await ctx.store.all("SELECT status FROM receipts"))[0]["status"] == "late"


async def test_start_and_the_buttons(chat):
    out = await chat.command("/start")
    assert out == [texts.start()]
    rows = chat.session.sent()[-1].reply_markup.inline_keyboard
    assert [(r[0].text, r[0].web_app.url) for r in rows] == [
        ("See a live example", "https://receipts.example/?open=example"), ("Open my receipts", "https://receipts.example/")]
    await chat.command("/start r_abcdefabcdefab")
    rows = chat.session.sent()[-1].reply_markup.inline_keyboard
    assert (rows[0][0].text, rows[0][0].web_app.url) == ("Open that receipt", "https://receipts.example/?open=r_abcdefabcdefab")


async def test_without_the_mini_app_the_receipt_comes_as_text_alone(chat, ctx):
    ctx.settings = dataclasses.replace(ctx.settings, public_url="")
    assert (await chat.command("/start")) == [texts.start()]
    assert chat.session.sent()[-1].reply_markup is None
    jimmy = next(t for t in TIPS["tips"] if t["token"] == "JIMMY")
    out = await chat.send(MINT["JIMMY"], forward_origin=origin("s_max", ts(jimmy["at"])))
    assert out[0].startswith("<b>Receipt No. 1</b> · tip from <b>Max</b>") and out[0].endswith(CG)
    assert "<b>$100 then → $8.76 now</b> (−91%)" in out[0]
    assert chat.session.sent()[-1].reply_markup is None


MAX_TIPS = {t["token"]: ts(t["at"]) for t in TIPS["tips"] if t["source"] == "s_max"}


async def test_the_sources_other_tips_come_with_the_receipt(chat):
    outs = [(await chat.send(MINT[sym], forward_origin=origin("s_max", MAX_TIPS[sym])))[0] for sym in ("JIMMY", "CoT", "DEXDATA", "XMAS")]
    assert "First tip from Max on file." in outs[0]
    assert "Max so far: 2 tips" in outs[1] and "Your other" not in outs[1]
    assert "Your other 2 tips from Max: 1 in profit, $100 on each → $71.50 on average." in outs[2].splitlines()
    assert "Your other 3 tips from Max: 1 in profit, $100 on each → $73.38 on average." in outs[3].splitlines()
    assert "so far" not in outs[3]


async def test_fresh_tip_shows_the_sources_other_tips_before_the_facts(chat):
    for sym in ("JIMMY", "CoT"):
        await chat.send(MINT[sym], forward_origin=origin("s_max", MAX_TIPS[sym]))
    lines = (await chat.send(MINT["WOJAK"], forward_origin=origin("s_max", AS_OF - 120)))[0].splitlines()
    assert lines[2:lines.index("Before you decide:")] == ["", "Your other 2 tips from Max: 1 in profit, $100 on each → $71.50 on average.", ""]


async def test_picks_still_tracking_from_today_make_no_record(chat, clock):
    for sym in ("JIMMY", "CoT", "WOJAK"):
        out = await chat.send(MINT[sym])
    assert "Your other" not in out[0]
    clock["t"] += 3601
    out = await chat.send(MINT["BONK"])
    assert "Your other 3 picks: none in profit, $100 on each → $" in out[0]


async def test_receipts_privacy_forget(chat, ctx):
    assert (await chat.command("/receipts")) == [texts.start()]
    await forward_all(chat, ctx)
    out = await chat.command("/receipts")
    assert out == ["Your receipts: 23 tips from 5 people and channels.\n$100 on each would be $1,773 today, out of $2,300."]
    assert (await chat.command("/privacy")) == [texts.privacy("TipReceiptsBot")]
    assert (await chat.command("/forget")) == ["Delete all 23 of your receipts and your wallet address? Receipts in group chats stay, they belong to the chat."]
    ask = chat.session.sent()[-1]
    assert [b.callback_data for b in ask.reply_markup.inline_keyboard[0]] == ["forget:yes", "forget:no"]
    await chat.feed({"update_id": 1, "callback_query": {"id": "cb1", "from": USER, "chat_instance": "ci", "data": "forget:no",
                                                          "message": {"message_id": 77, "date": AS_OF, "chat": {"id": USER["id"], "type": "private"}, "text": "x"}}})
    assert isinstance(chat.session.calls[-2], DeleteMessage) and isinstance(chat.session.calls[-1], AnswerCallbackQuery)
    assert await ctx.store.count_receipts(user_ledger(USER["id"])) == 23
    await chat.feed({"update_id": 2, "callback_query": {"id": "cb2", "from": USER, "chat_instance": "ci", "data": "forget:yes",
                                                          "message": {"message_id": 77, "date": AS_OF, "chat": {"id": USER["id"], "type": "private"}, "text": "x"}}})
    edit = next(c for c in reversed(chat.session.calls) if isinstance(c, EditMessageText))
    assert edit.text == texts.FORGET_DONE
    assert await ctx.store.count_receipts(user_ledger(USER["id"])) == 0


async def test_long_and_tagged_names_are_escaped_and_cut(chat):
    o = {"type": "hidden_user", "sender_user_name": "<b>Very Loud</b> Crypto Calls & Signals 🚀🚀🚀 Official", "date": ts("2026-11-25T09:00:00Z")}
    out = await chat.send(MINT["JIMMY"], forward_origin=o)
    first = out[0].splitlines()[0]
    assert first == "<b>Receipt No. 1</b> · tip from <b>&lt;b&gt;Very Loud&lt;/b&gt; Crypto Calls &amp;…</b>"


async def test_other_messages_are_not_stored(chat, ctx):
    await chat.send("hello there, how does this work?")
    assert await ctx.store.all("SELECT * FROM receipts") == []
    assert await ctx.store.all("SELECT * FROM sources") == []


def test_a_token_nobody_traded_for_a_day_is_not_said_to_have_no_money():
    quiet = {"state": "none", "other_side_usd": 512.4, "quotes": [{"sell_usd": 100, "get_usd": 83.6}]}
    empty = {"state": "none", "other_side_usd": 3.1, "quotes": [{"sell_usd": 100, "get_usd": 3.0}]}
    assert texts.SELL_LINE[texts.sell_word(quiet)] == "Nobody has traded it in 24 hours, so it counts as unsellable for now."
    assert texts.SELL_LINE[texts.sell_word(empty)] == "It can't be sold: almost no money is left in its pool."
    lines = texts.before_you_decide({"first_seen_at": AS_OF - 3 * 86400}, quiet, AS_OF)
    assert "· nobody has traded it in the last 24 hours" in lines and "· it can't really be sold today" not in lines
