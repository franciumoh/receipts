"""Inline mode: `@bot <address>` typed in any chat. Updates are built from the Bot API page (Update.inline_query,
InlineQuery); answers are read from the recorded answerInlineQuery call. Nothing reaches Telegram."""
import asyncio
import itertools

from aiogram.methods import AnswerInlineQuery

from receipts import bot as tg, texts
from tests.conftest import USER
from tests.fakes import MINT, POOL, UNTRADED, WALLET

ids = itertools.count(9000)
NOBODY = "4wBqpZM9xaSheZzJSMawUKKwhdpChKbZ5eu5ky4Vigw"   # bytes 1..32: a valid address with no account
NEURABRAIN = "\n".join([      # the pasted-address receipt of test_bot.py, without its number and "Tracking starts now."
    "<b>NEURABRAIN</b>",
    "Price now $0.00000378.",
    "",
    "Before you decide:",
    "· still on its launchpad, 47% of the way to open trading",
    "· 47 wallets hold it, the 10 biggest hold 99%",
    "· selling $100 of it today would return about $90.18",
    "",
    texts.CG,
])


async def inline(chat, query: str) -> AnswerInlineQuery:
    before = len(chat.session.calls)
    await chat.feed({"update_id": next(ids), "inline_query": {"id": f"q{next(ids)}", "from": USER, "query": query, "offset": "",
                                                              "chat_type": "supergroup"}})
    [answer] = [c for c in chat.session.calls[before:] if isinstance(c, AnswerInlineQuery)]
    return answer


def text(answer: AnswerInlineQuery) -> str:
    [result] = answer.results
    return result.input_message_content.message_text


async def test_an_address_gives_one_card_with_the_pasted_address_facts(chat, ctx):
    answer = await inline(chat, f"https://pump.fun/coin/{MINT['NEURABRAIN']}")
    [card] = answer.results
    assert card.title == "Neurabrain (NEURABRAIN) · $0.00000378"
    assert card.description == ("Can be sold today, at a small loss.\n"
                                "Still on its launchpad, 47% of the way to open trading; 47 wallets hold it, the 10 biggest hold 99%")
    assert card.thumbnail_url == "https://assets.geckoterminal.com/yygyaz3cvtcw52zdqep7civwsxhj"
    assert text(answer) == NEURABRAIN
    assert card.input_message_content.parse_mode == "HTML" and card.input_message_content.link_preview_options.is_disabled
    [[button]] = card.reply_markup.inline_keyboard
    assert (button.text, button.url, button.web_app) == (
        "Track it in Receipts", f"https://t.me/TipReceiptsBot?start=t_{MINT['NEURABRAIN']}", None)
    assert answer.cache_time == tg.INLINE_CACHE_TIME and answer.button is None
    assert await ctx.store.all("SELECT * FROM receipts") == []          # looking is not tracking


async def test_older_token_and_a_pool_address(chat):
    wojak = await inline(chat, MINT["WOJAK"])
    assert wojak.results[0].title.startswith("Wojak (WOJAK) · $")
    assert wojak.results[0].description.splitlines()[1] == "Trading for at least 13 months; 18,792 wallets hold it, the 10 biggest hold 30%"
    jimmy = await inline(chat, f"https://dexscreener.com/solana/{POOL['JIMMY']}")
    assert text(jimmy).startswith("<b>JIMMY</b>\nPrice now $")
    assert jimmy.results[0].reply_markup.inline_keyboard[0][0].url == f"https://t.me/TipReceiptsBot?start=t_{MINT['JIMMY']}"


async def test_empty_query_and_words_get_the_hint(chat):
    for query in ("", "buy BONK", "0x6982508145454Ce325dDbE47a25d4ec3d2311933"):
        answer = await inline(chat, query)
        [hint] = answer.results
        assert (hint.id, hint.title) == ("hint", "Paste a Solana token address")
        assert hint.description == (texts.OTHER_NETWORK if query.startswith("0x") else texts.INLINE_HINT)
        assert text(answer) == texts.inline_hint_message("TipReceiptsBot")
        assert (answer.button.text, answer.button.start_parameter, answer.button.web_app) == ("Open Receipts", "inline", None)


async def test_addresses_that_are_not_tokens(chat):
    wallet = await inline(chat, WALLET)
    assert (wallet.results[0].title, text(wallet)) == ("That's a wallet address", texts.WALLET_NOT_TOKEN)
    assert wallet.results[0].reply_markup is None
    nothing = await inline(chat, NOBODY)
    assert (nothing.results[0].title, text(nothing)) == ("No token at that address", texts.GUEST_NO_TOKEN)
    untraded = await inline(chat, UNTRADED)
    assert (untraded.results[0].title, text(untraded)) == ("Not traded yet", texts.NOT_TRADED)


async def test_source_down_gives_a_card_and_the_next_query_tries_again(chat, ctx, caplog):
    ctx.fake.down = True
    answer = await inline(chat, MINT["WOJAK"])
    [card] = answer.results
    assert (card.title, card.description, text(answer)) == ("Couldn't get the data", texts.INLINE_DOWN, texts.INLINE_DOWN)
    assert card.reply_markup.inline_keyboard[0][0].url == f"https://t.me/TipReceiptsBot?start=t_{MINT['WOJAK']}"
    assert answer.cache_time == 0
    assert any("market data unavailable" in r.getMessage() for r in caplog.records)
    ctx.fake.down = False
    assert (await inline(chat, MINT["WOJAK"])).results[0].title.startswith("Wojak (WOJAK)")


async def test_slow_source_gets_the_down_card_and_the_next_query_the_finished_lookup(chat, ctx, monkeypatch):
    real = tg.inline_card

    async def slow(c, address):
        await asyncio.sleep(0.2)
        return await real(c, address)

    monkeypatch.setattr(tg, "inline_card", slow)
    monkeypatch.setattr(tg, "INLINE_WAIT", 0.05)
    assert (await inline(chat, MINT["WOJAK"])).results[0].title == "Couldn't get the data"
    await asyncio.sleep(0.3)
    calls = len(ctx.fake.calls)
    assert (await inline(chat, MINT["WOJAK"])).results[0].title.startswith("Wojak (WOJAK)")
    assert len(ctx.fake.calls) == calls        # served from the finished lookup


async def test_one_lookup_per_token_until_it_expires(chat, ctx, clock):
    await inline(chat, MINT["WOJAK"])
    first = ctx.inline_cache[MINT["WOJAK"]][1]
    calls = len(ctx.fake.calls)
    await inline(chat, f"{MINT['WOJAK']} ")
    assert len(ctx.fake.calls) == calls and ctx.inline_cache[MINT["WOJAK"]][1] is first
    clock["t"] += tg.INLINE_KEEP + 1
    assert (await inline(chat, MINT["WOJAK"])).results[0].title.startswith("Wojak (WOJAK)")
    assert ctx.inline_cache[MINT["WOJAK"]][1] is not first


async def test_the_track_link_starts_tracking_like_a_pasted_address(chat, ctx):
    out = await chat.command(f"/start t_{MINT['NEURABRAIN']}")
    assert out == ["\n".join(["<b>Receipt No. 1</b> · NEURABRAIN", "Price now $0.00000378. Tracking starts now."] + NEURABRAIN.splitlines()[2:])]
    [r] = await ctx.store.all("SELECT * FROM receipts")
    assert (r["via"], r["basis"], r["token"]) == ("paste", "now", MINT["NEURABRAIN"])
    assert await chat.command("/start t_nonsense") == [texts.start()]
    assert await chat.command("/start inline") == [texts.start()]
