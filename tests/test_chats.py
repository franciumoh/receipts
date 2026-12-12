"""The bot outside its private chat: guest answers to `@bot` (Bot API 10.0) and groups it was added to.

Updates are built field by field from the Bot API page (Update.guest_message, Message.guest_query_id,
ChatMemberUpdated). The replied-to message travels in reply_to_message, as the features page says
("Guest Bots"); the exact shape of a real guest update is still to be recorded on a live bot."""
import asyncio
import dataclasses
import itertools

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import AnswerGuestQuery, SendMessage, SetMyCommands, SetMySettings

from receipts import bot as tg, texts
from receipts.bot import set_up_profile
from tests.conftest import USER, ts
from tests.fakes import MINT
from tests.helpers import AS_OF, TIPS

CG = texts.CG
GROUP = {"id": -1003000000003, "title": "Weekend Traders", "type": "supergroup"}
MAX = {"id": 5001, "is_bot": False, "first_name": "Max"}
DINA = {"id": 5002, "is_bot": False, "first_name": "Dina", "last_name": "K"}
ME = {"id": 123456789, "is_bot": True, "first_name": "Receipts", "username": "TipReceiptsBot"}
MENTION = "@TipReceiptsBot"
ids = itertools.count(7000)


def at_of(symbol: str) -> int:
    return ts(next(t for t in TIPS["tips"] if t["token"] == symbol)["at"])


def message(author, text, at=AS_OF, chat=GROUP, **more) -> dict:
    msg = {"message_id": next(ids), "date": at, "chat": chat, "text": text, **more}
    if author:
        msg["from"] = author
    return msg


def guest(text, reply_to=None, chat=GROUP, caller=USER) -> dict:
    msg = message(caller, text, chat=chat, guest_query_id=f"AAEguest{next(ids)}")
    if text.startswith(MENTION):
        msg["entities"] = [{"type": "mention", "offset": 0, "length": len(MENTION)}]
    if reply_to:
        msg["reply_to_message"] = reply_to
    return {"update_id": next(ids), "guest_message": msg}


async def ask(chat, update) -> list[AnswerGuestQuery]:
    before = len(chat.session.calls)
    await chat.feed(update)
    return [c for c in chat.session.calls[before:] if isinstance(c, AnswerGuestQuery)]


def body(answer: AnswerGuestQuery) -> str:
    return answer.result.input_message_content.message_text


async def in_group(chat, msg) -> list[SendMessage]:
    before = len(chat.session.calls)
    await chat.feed({"update_id": next(ids), "message": msg})
    return [c for c in chat.session.calls[before:] if isinstance(c, SendMessage)]


# ---------- guest answers ----------

async def test_guest_answer_to_an_old_tip(chat, ctx):
    tip = message(MAX, f"aped {MINT['JIMMY']}, thank me later", at=at_of("JIMMY"))
    [answer] = await ask(chat, guest(MENTION, reply_to=tip))
    [r] = await ctx.store.all("SELECT * FROM receipts")
    lines = body(answer).splitlines()
    assert lines[0] == "<b>JIMMY</b> · tip from <b>Max</b>, 16 days ago"
    assert lines[2].startswith("Price then $") and " → now $" in lines[2]
    assert lines[4:6] == ["<b>$100 then → $8.76 now</b> (−91%)", "Easy to sell today."]
    assert lines[-1] == CG and "checked in this chat" not in body(answer)        # the score line starts at the second tip
    assert answer.result.title == "Receipt" and answer.result.input_message_content.parse_mode == "HTML"
    assert answer.result.input_message_content.link_preview_options.is_disabled
    [[button]] = answer.result.reply_markup.inline_keyboard
    assert (button.text, button.url) == ("Open receipt", f"https://t.me/TipReceiptsBot?startapp={r['id']}")
    src = await ctx.store.source_by_id(r["source_id"])
    assert (r["ledger_id"], r["via"], r["tipped_at"], src["key"]) == (f"c:{GROUP['id']}", "guest", at_of("JIMMY"), "user:5001")
    ledger = await ctx.store.ledger(r["ledger_id"])
    assert (ledger["kind"], ledger["title"]) == ("chat", "Weekend Traders") and ledger["link_token"]


async def test_second_tip_of_a_person_shows_their_record_in_this_chat(chat, ctx):
    await ask(chat, guest(MENTION, reply_to=message(MAX, MINT["JIMMY"], at=at_of("JIMMY"))))
    [answer] = await ask(chat, guest(MENTION, reply_to=message(MAX, MINT["CoT"], at=at_of("CoT"))))
    [src] = await ctx.store.sources_of_ledger(f"c:{GROUP['id']}")
    score = await ctx.views.score(src["id"])
    assert score["tips"] == 2
    assert f"Max's tips checked in this chat: 2 · $200 → {texts.fmt.usd(score['value_usd'])}" in body(answer).splitlines()


async def test_third_tip_of_a_person_shows_their_other_tips_in_this_chat(chat, ctx):
    for sym in ("JIMMY", "CoT"):
        await ask(chat, guest(MENTION, reply_to=message(MAX, MINT[sym], at=at_of(sym))))
    [answer] = await ask(chat, guest(MENTION, reply_to=message(MAX, MINT["DEXDATA"], at=at_of("DEXDATA"))))
    assert "Max's other 2 tips in this chat: 1 in profit, $100 on each → $71.50 on average." in body(answer).splitlines()
    assert "checked in this chat" not in body(answer)


async def test_guest_answer_to_a_fresh_tip(chat, ctx):
    [answer] = await ask(chat, guest(MENTION, reply_to=message(DINA, MINT["WOJAK"], at=AS_OF - 60)))
    lines = body(answer).splitlines()
    assert lines[:4] == ["<b>WOJAK</b> · tip from <b>Dina K</b>, just now", lines[1], "", "Before you decide:"]
    assert lines[1].startswith("Price now $") and lines[1].endswith(". Tracking starts now.")
    assert "earlier tips" not in body(answer) and lines[-1] == CG


async def test_address_right_after_the_bots_name(chat, ctx):
    [answer] = await ask(chat, guest(f"{MENTION} {MINT['WOJAK']}"))
    assert body(answer).startswith("<b>WOJAK</b> · tip from <b>Sam</b>, just now")
    [src] = await ctx.store.sources_of_ledger(f"c:{GROUP['id']}")
    assert src["key"] == f"user:{USER['id']}"


async def test_replied_message_without_an_author(chat, ctx):
    [answer] = await ask(chat, guest(MENTION, reply_to=message(None, MINT["WOJAK"], at=AS_OF - 7200)))
    assert body(answer).splitlines()[0] == "<b>WOJAK</b>"
    [r] = await ctx.store.all("SELECT * FROM receipts")
    assert r["tipped_at"] == AS_OF and r["basis"] == "now"
    assert (await ctx.store.source_by_id(r["source_id"]))["key"] == f"user:{USER['id']}"


async def test_guest_without_a_token(chat, ctx):
    [a] = await ask(chat, guest(MENTION, reply_to=message(MAX, "this one is going to the moon")))
    [b] = await ask(chat, guest(MENTION))
    [c] = await ask(chat, guest(MENTION, reply_to=message(MAX, "0x6982508145454Ce325dDbE47a25d4ec3d2311933")))
    assert [body(a), body(b), body(c)] == [texts.GUEST_NO_TOKEN, texts.GUEST_NOT_A_REPLY, texts.OTHER_NETWORK]
    assert a.result.reply_markup is None
    assert await ctx.store.all("SELECT * FROM receipts") == []


async def test_slow_receipt_gets_a_short_answer_and_is_finished_after(chat, ctx, monkeypatch):
    monkeypatch.setattr(tg, "GUEST_WAIT", 0.05)
    file = ctx.pipeline.file

    async def slow_file(*args, **kwargs):
        await asyncio.sleep(0.3)
        return await file(*args, **kwargs)

    monkeypatch.setattr(ctx.pipeline, "file", slow_file)
    [answer] = await ask(chat, guest(MENTION, reply_to=message(MAX, MINT["JIMMY"], at=at_of("JIMMY"))))
    assert body(answer) == texts.GUEST_WORKING
    [[button]] = answer.result.reply_markup.inline_keyboard
    receipt_id = button.url.split("startapp=")[1]
    assert await ctx.store.receipt(receipt_id) is None
    await asyncio.gather(*ctx.background)
    assert (await ctx.store.receipt(receipt_id))["status"] == "ok"
    assert len([c for c in chat.session.calls if isinstance(c, AnswerGuestQuery)]) == 1


async def test_slow_receipt_without_the_mini_app_says_ask_again(chat, ctx, monkeypatch):
    ctx.settings = dataclasses.replace(ctx.settings, public_url="")
    monkeypatch.setattr(tg, "GUEST_WAIT", 0.05)
    file = ctx.pipeline.file

    async def slow_file(*args, **kwargs):
        await asyncio.sleep(0.3)
        return await file(*args, **kwargs)

    monkeypatch.setattr(ctx.pipeline, "file", slow_file)
    tip = message(MAX, MINT["JIMMY"], at=at_of("JIMMY"))
    [answer] = await ask(chat, guest(MENTION, reply_to=tip))
    assert (body(answer), answer.result.reply_markup) == (texts.GUEST_ASK_AGAIN, None)
    await asyncio.gather(*ctx.background)
    monkeypatch.setattr(ctx.pipeline, "file", file)
    [again] = await ask(chat, guest(MENTION, reply_to=tip))
    assert body(again).startswith("<b>JIMMY</b> · tip from <b>Max</b>, 16 days ago") and again.result.reply_markup is None
    assert len(await ctx.store.all("SELECT * FROM receipts")) == 1


# ---------- groups ----------

def member_update(old: dict, new: dict) -> dict:
    return {"update_id": next(ids), "my_chat_member": {"chat": GROUP, "from": MAX, "date": AS_OF,
                                                       "old_chat_member": old, "new_chat_member": new}}


ADMIN = {"status": "administrator", "user": ME, "can_be_edited": False, "is_anonymous": False, "can_manage_chat": True,
         "can_delete_messages": True, "can_manage_video_chats": False, "can_restrict_members": False, "can_promote_members": False,
         "can_change_info": False, "can_invite_users": True, "can_post_stories": False, "can_edit_stories": False,
         "can_delete_stories": False, "can_send_welcome_messages": False}


async def test_added_to_a_group_says_hello_once(chat, ctx):
    before = len(chat.session.calls)
    await chat.feed(member_update({"status": "left", "user": ME}, {"status": "member", "user": ME}))
    await chat.feed(member_update({"status": "member", "user": ME}, ADMIN))           # made an admin later: no second hello
    sent = [c for c in chat.session.calls[before:] if isinstance(c, SendMessage)]
    assert [(s.chat_id, s.text) for s in sent] == [(GROUP["id"], texts.greeting("TipReceiptsBot"))]
    assert (await ctx.store.ledger(f"c:{GROUP['id']}"))["title"] == "Weekend Traders"


async def test_tip_in_a_group_gets_a_reply(chat, ctx):
    msg = message(MAX, f"new one {MINT['WOJAK']}")
    [sent] = await in_group(chat, msg)
    assert sent.chat_id == GROUP["id"] and sent.reply_parameters.message_id == msg["message_id"]
    assert sent.text.startswith("<b>WOJAK</b> · tip from <b>Max</b>, just now\nPrice now $")
    assert "earlier tips" not in sent.text
    [r] = await ctx.store.all("SELECT * FROM receipts")
    assert sent.reply_markup.inline_keyboard[0][0].url == f"https://t.me/TipReceiptsBot?startapp={r['id']}"
    assert (r["via"], r["ledger_id"]) == ("group", f"c:{GROUP['id']}")


async def test_earlier_tips_line_from_the_second_tip(chat, ctx, clock):
    await in_group(chat, message(MAX, MINT["WOJAK"]))
    clock["t"] += 60
    [sent] = await in_group(chat, message(MAX, MINT["JIMMY"], at=clock["t"]))
    assert "Max's earlier tips checked in this chat: 1 · $100 → $" in sent.text


async def test_one_token_once_a_day_and_one_reply_per_twenty_seconds(chat, ctx, clock):
    replies = await in_group(chat, message(MAX, MINT["WOJAK"]))
    clock["t"] += 30
    replies += await in_group(chat, message(DINA, f"{MINT['WOJAK']} is sending", at=clock["t"]))   # stays Max's
    assert len(replies) == 1 and len(await ctx.store.all("SELECT * FROM receipts")) == 1
    symbols = [s for s in dict.fromkeys(t["token"] for t in TIPS["tips"]) if s != "WOJAK"][:10]
    for i, symbol in enumerate(symbols):
        clock["t"] += 6
        replies += await in_group(chat, message(DINA if i % 2 else MAX, MINT[symbol], at=clock["t"]))
    assert len(await ctx.store.all("SELECT * FROM receipts")) == 11           # every tip is filed
    assert len(replies) == 1 + 3                                              # answers 24 s apart: the 1st, 5th, 9th


async def test_reply_that_mentions_the_bot_checks_the_tip_it_replies_to(chat, ctx):
    tip = message(MAX, f"aped {MINT['JIMMY']}", at=at_of("JIMMY"))
    [sent] = await in_group(chat, message(DINA, f"{MENTION} how did this go?", reply_to_message=tip))
    assert sent.text.startswith("<b>JIMMY</b> · tip from <b>Max</b>, 16 days ago")
    assert sent.reply_parameters.message_id == tip["message_id"]


async def test_bots_and_plain_talk_are_left_alone(chat, ctx):
    other_bot = {"id": 999, "is_bot": True, "first_name": "Some bot"}
    assert await in_group(chat, message(other_bot, MINT["WOJAK"])) == []
    assert await in_group(chat, message(MAX, "gm, anyone around?")) == []
    assert await ctx.store.all("SELECT * FROM receipts") == []


async def test_board(chat, ctx, clock):
    empty = await in_group(chat, message(MAX, "/board", entities=[{"type": "bot_command", "offset": 0, "length": 6}]))
    assert [s.text for s in empty] == [texts.board_empty("TipReceiptsBot")]
    for i, symbol in enumerate(["WOJAK", "JIMMY", "CoT", "BONK"]):
        clock["t"] += 30
        await in_group(chat, message(MAX if i < 3 else DINA, MINT[symbol], at=clock["t"]))
    cmd = f"/board@{ME['username']}"
    [sent] = await in_group(chat, message(DINA, cmd, entities=[{"type": "bot_command", "offset": 0, "length": len(cmd)}]))
    lines = sent.text.splitlines()
    assert lines[:3] == ["<b>Who tips in Weekend Traders</b>", "$100 on each tip, counted today", ""]
    assert lines[3].startswith("Max · 3 tips · $300 → $")
    assert lines[4:] == ["", "Too few tips to judge: Dina K.", "", CG]
    ledger = await ctx.store.ledger(f"c:{GROUP['id']}")
    assert sent.reply_markup.inline_keyboard[0][0].url == f"https://t.me/TipReceiptsBot?startapp=c_{ledger['link_token']}"


async def test_without_the_mini_app_chats_get_the_receipt_as_text_alone(chat, ctx):
    ctx.settings = dataclasses.replace(ctx.settings, public_url="")
    [answer] = await ask(chat, guest(MENTION, reply_to=message(MAX, MINT["JIMMY"], at=at_of("JIMMY"))))
    assert body(answer).startswith("<b>JIMMY</b> · tip from <b>Max</b>, 16 days ago") and body(answer).endswith(CG)
    assert answer.result.reply_markup is None
    [sent] = await in_group(chat, message(DINA, f"new one {MINT['WOJAK']}"))
    assert sent.text.startswith("<b>WOJAK</b> · tip from <b>Dina K</b>, just now") and sent.reply_markup is None
    [board] = await in_group(chat, message(MAX, "/board", entities=[{"type": "bot_command", "offset": 0, "length": 6}]))
    assert board.text.startswith("<b>Who tips in Weekend Traders</b>") and board.reply_markup is None


async def test_help_in_a_group(chat):
    sent = await in_group(chat, message(MAX, "/help", entities=[{"type": "bot_command", "offset": 0, "length": 5}]))
    assert [s.text for s in sent] == [texts.group_help("TipReceiptsBot")]


# ---------- start ----------

async def test_start_switches_on_guest_mode(chat):
    await set_up_profile(chat.bot)
    calls = chat.session.calls
    scopes = [c.scope.type for c in calls if isinstance(c, SetMyCommands)]
    assert scopes == ["all_private_chats", "all_group_chats"]
    [settings] = [c for c in calls if isinstance(c, SetMySettings)]
    assert settings.supports_guest_queries is True


async def test_start_goes_on_when_settings_are_refused(chat, caplog):
    chat.session.errors[SetMySettings] = TelegramBadRequest(method=SetMySettings(), message="Bad Request: method not found")
    await set_up_profile(chat.bot)
    assert "switch it on in BotFather" in caplog.text


@pytest.mark.parametrize("chat_type", ["private"])
async def test_private_chat_is_not_a_group(chat, ctx, chat_type):
    me = {"id": USER["id"], "first_name": USER["first_name"], "type": chat_type}
    out = await in_group(chat, message(USER, MINT["WOJAK"], chat=me))
    assert len(out) == 1 and out[0].text.startswith("<b>Receipt No. 1</b> · WOJAK")


async def test_anonymous_admin_tip_is_the_groups(chat, ctx):
    anonymous = {"id": 1087968824, "is_bot": True, "first_name": "Group", "username": "GroupAnonymousBot"}
    [sent] = await in_group(chat, message(anonymous, MINT["WOJAK"], sender_chat=GROUP))
    assert sent.text.startswith("<b>WOJAK</b> · tip from <b>Weekend Traders</b>, just now")
    [src] = await ctx.store.sources_of_ledger(f"c:{GROUP['id']}")
    assert (src["kind"], src["key"]) == ("chat", f"chat:{GROUP['id']}")


async def test_guest_in_a_private_chat_of_two_people(chat, ctx):
    with_dina = {"id": DINA["id"], "type": "private", "first_name": "Dina", "last_name": "K"}
    [answer] = await ask(chat, guest(MENTION, reply_to=message(DINA, MINT["JIMMY"], at=at_of("JIMMY"), chat=with_dina), chat=with_dina))
    assert body(answer).startswith("<b>JIMMY</b> · tip from <b>Dina K</b>, 16 days ago")
    assert (await ctx.store.ledger(f"c:{DINA['id']}"))["title"] == "Dina K"
