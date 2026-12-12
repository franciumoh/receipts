"""The Telegram side. Private chat: /start, /receipts, /privacy, /forget, forwarded tips and pasted addresses.
Other chats: guest answers to `@bot` in chats the bot isn't in, inline answers to `@bot <address>` typed in any chat,
and groups the bot was added to."""
import asyncio
import logging
from dataclasses import dataclass

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import JOIN_TRANSITION, ChatMemberUpdatedFilter, Command, CommandObject, CommandStart
from aiogram.types import (BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats, CallbackQuery,
                           ChatMemberUpdated, ErrorEvent, InlineKeyboardButton, InlineKeyboardMarkup, InlineQuery,
                           InlineQueryResultArticle, InlineQueryResultsButton, InputTextMessageContent, LinkPreviewOptions,
                           Message, ReplyParameters, WebAppInfo)

from . import texts
from .db import new_id, now, user_ledger
from .formulas import STAKE_USD, sell_block
from .market import DataUnavailable
from .pipeline import Filed, Tip
from .tokens import MAX_TOKENS, find_tokens, message_texts
from .views import RECEIPT_AGE

log = logging.getLogger(__name__)

ALLOWED_UPDATES = ["message", "guest_message", "inline_query", "callback_query", "my_chat_member"]
ORIGIN_KIND = {"user": "user", "hidden_user": "hidden_user", "channel": "channel", "chat": "chat"}
GUEST_WAIT = 4.0               # s; a guest query is answered once, so the answer doesn't wait longer for the receipt
GROUP_QUIET = 20               # s; at most one answer per group this often, the other tips are filed silently
GROUP_TOKEN_ONCE = 24 * 3600   # a token named again in a group within a day stays with whoever named it first
GROUPS = {"group", "supergroup"}
INLINE_WAIT = 2.5              # s; an inline answer goes out by then, the lookup finishes into the cache for the next keystroke
INLINE_KEEP = 45               # s; one lookup of a token serves every inline query about it this long
INLINE_CACHE_TIME = 30         # s; how long Telegram may serve the same answer again: prices move
TRACK_PREFIX = "t_"            # /start t_<address>: "Track it in Receipts" under an inline answer

def make_bot(token: str, session=None) -> Bot:
    return Bot(token, session=session, default=DefaultBotProperties(parse_mode="HTML", link_preview_is_disabled=True))


def make_dispatcher(ctx) -> Dispatcher:
    dp = Dispatcher(ctx=ctx)
    dp.include_router(private_chat())
    dp.include_router(other_chats())
    dp.errors.register(on_error)
    return dp


def private_chat() -> Router:
    """A fresh router per dispatcher: aiogram attaches a router to one parent only."""
    r = Router(name="private")
    r.message.filter(F.chat.type == "private")
    r.message.register(on_start, CommandStart())
    r.message.register(on_receipts, Command("receipts"))
    r.message.register(on_privacy, Command("privacy"))
    r.message.register(on_forget, Command("forget"))
    r.callback_query.register(on_forget_answer, F.data.in_({"forget:yes", "forget:no"}))
    r.message.register(on_tip)
    return r


def other_chats() -> Router:
    r = Router(name="chats")
    r.guest_message.register(on_guest)
    r.inline_query.register(on_inline)
    r.my_chat_member.register(on_added, F.chat.type.in_(GROUPS), ChatMemberUpdatedFilter(member_status_changed=JOIN_TRANSITION))
    r.message.filter(F.chat.type.in_(GROUPS))
    r.message.register(on_board, Command("board"))
    r.message.register(on_group_help, Command("help"))
    r.message.register(on_group_message)
    return r


async def on_error(event: ErrorEvent) -> bool:
    log.error("update %s failed", event.update.update_id, exc_info=event.exception)
    return True


async def set_up_profile(bot: Bot) -> None:
    """Commands and descriptions, the same every start."""
    await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in texts.COMMANDS_PRIVATE],
                              scope=BotCommandScopeAllPrivateChats())
    await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in texts.COMMANDS_GROUPS],
                              scope=BotCommandScopeAllGroupChats())
    await bot.set_my_description(texts.description())
    await bot.set_my_short_description(texts.SHORT_DESCRIPTION)
    try:
        await bot.set_my_settings(supports_guest_queries=True)
    except TelegramAPIError as e:
        log.warning("guest mode not switched on through setMySettings (%s): switch it on in BotFather", e)


# ---------- buttons ----------

def app_button(ctx, text: str, open_param: str | None = None) -> InlineKeyboardButton | None:
    """A button that opens the mini app; web_app buttons work in private chats only."""
    if not ctx.settings.public_url:
        return None
    url = ctx.settings.public_url + "/" + (f"?open={open_param}" if open_param else "")
    return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=url))


def link_button(ctx, text: str, param: str) -> InlineKeyboardButton | None:
    """Outside the private chat web_app buttons don't work: a t.me link that opens the main mini app.
    Without PUBLIC_URL there is no mini app to open, so no button either."""
    if not ctx.settings.public_url:
        return None
    return InlineKeyboardButton(text=text, url=f"https://t.me/{ctx.bot_username}?startapp={param}")


def keyboard(*rows) -> InlineKeyboardMarkup | None:
    rows = [[b for b in row if b] for row in rows]
    rows = [row for row in rows if row]
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


# ---------- who gave the tip ----------

@dataclass
class Origin:
    kind: str
    key: str
    title: str
    username: str | None
    tipped_at: int
    via: str
    named: bool = True        # False: the author is unknown, the tip is the asker's own and the answer names nobody


def origin_of(message: Message) -> Origin:
    """The source and time of a tip: the original author and posting time of a forwarded message,
    or the person themselves, now, for an address they pasted."""
    o = message.forward_origin
    if o is None:
        return Origin("self", "self", "My own picks", None, now(), "paste")
    username = None
    if o.type == "user":
        u = o.sender_user
        title, key, username = " ".join(x for x in (u.first_name, u.last_name) if x), f"user:{u.id}", u.username
    elif o.type == "hidden_user":
        title, key = o.sender_user_name, f"hidden:{o.sender_user_name}"
    elif o.type == "channel":
        title, key, username = o.chat.title or "Channel", f"channel:{o.chat.id}", o.chat.username
    else:
        title, key, username = o.sender_chat.title or "Group", f"chat:{o.sender_chat.id}", o.sender_chat.username
    return Origin(ORIGIN_KIND[o.type], key, title, username, int(o.date.timestamp()), "forward")


def full_name(u) -> str:
    return " ".join(x for x in (u.first_name, u.last_name) if x)


def chat_title(chat) -> str:
    return chat.title or full_name(chat) or "Private chat"


def author_of(message: Message, via: str, caller: Message | None = None) -> Origin:
    """Who posted a tip in a chat, and when: a forward's original author, a channel or an anonymous admin,
    or the sender. With no author on the message, the person who asked, now."""
    if message.forward_origin:
        o = origin_of(message)
        return Origin(o.kind, o.key, o.title, o.username, o.tipped_at, via)
    if message.sender_chat:
        c = message.sender_chat
        kind = "channel" if c.type == "channel" else "chat"
        return Origin(kind, f"{kind}:{c.id}", c.title or kind.title(), c.username, int(message.date.timestamp()), via)
    if message.from_user:
        u = message.from_user
        return Origin("user", f"user:{u.id}", full_name(u), u.username, int(message.date.timestamp()), via)
    u = (caller or message).from_user
    return Origin("user", f"user:{u.id}", full_name(u), u.username, now(), via, named=False)


def bot_wrote(message: Message) -> bool:
    """A bot's own message. Anonymous admins and linked channels also show a bot as the sender, but with sender_chat set."""
    return bool(message.from_user and message.from_user.is_bot and not message.sender_chat)


def mentions(message: Message, username: str) -> bool:
    return f"@{username}".lower() in " ".join(message_texts(message)).lower()


# ---------- what the bot says about a filed tip ----------

async def render(ctx, filed: Filed) -> tuple[str, InlineKeyboardMarkup | None]:
    if filed.kind == "receipt":
        return await receipt_message(ctx, filed.receipt, filed.source)
    if filed.kind == "on_file":
        r = filed.receipt
        if r["status"] in ("pending", "late"):
            return texts.DATA_DOWN, None
        row = (await ctx.views.scored([r], RECEIPT_AGE))[0]
        return (texts.on_file(r["no"], row["quote"]["symbol"], filed.source["title"], row["stake"], row["change_pct"]),
                keyboard([app_button(ctx, "Open receipt", r["id"])]))
    if filed.kind == "wallet":
        return texts.WALLET, keyboard([app_button(ctx, "Open my receipts")])
    return {"no_pool": texts.NOT_TRADED, "not_found": texts.NO_TOKEN, "pending": texts.DATA_DOWN,
            "late": texts.DATA_LATE, "too_old": texts.TOO_OLD, "no_price": texts.NO_PRICE}[filed.kind], None


async def receipt_message(ctx, r: dict, src: dict) -> tuple[str, InlineKeyboardMarkup | None]:
    row = (await ctx.views.scored([r], RECEIPT_AGE))[0]
    q = row["quote"]
    as_of = now()
    open_it = [app_button(ctx, "Open receipt", r["id"])]
    history = texts.track_record(src["title"], src["kind"], await ctx.views.others(src["id"], r["id"]), chat=False)
    if r["basis"] == "now":
        _card, facts = await ctx.market.facts(r["token"], q)
        return texts.fresh(r, q["symbol"], float(q["price_usd"]), facts, row["sell"], as_of, history), keyboard(open_it)
    score = await ctx.views.score(src["id"])
    record = [app_button(ctx, f"{texts.cut(src['title'])}'s record", src["id"])] if score["tips"] >= 2 else []
    text = texts.forwarded(r, src["title"], q["symbol"], float(r["price_then"]), float(q["price_usd"]), row["stake"],
                           row["change_pct"], texts.sell_word(row["sell"]), score, as_of, history)
    return text, keyboard(open_it, record)


async def chat_answer(ctx, filed: Filed, named: bool) -> tuple[str, InlineKeyboardMarkup | None]:
    """A receipt as it's shown in a chat other than the bot's own: a guest answer or a reply in a group."""
    r = filed.receipt
    if filed.kind in ("pending", "late") or (r and r["status"] != "ok"):
        return working(ctx, r["id"] if r else None)
    if filed.kind not in ("receipt", "on_file"):
        return {"wallet": texts.WALLET_NOT_TOKEN, "no_pool": texts.NOT_TRADED, "not_found": texts.GUEST_NO_TOKEN,
                "too_old": texts.TOO_OLD, "no_price": texts.NO_PRICE}[filed.kind], None
    src = filed.source
    row = (await ctx.views.scored([r], RECEIPT_AGE))[0]
    q = row["quote"]
    source = src["title"] if named else None
    score = await ctx.views.score(src["id"])
    history = texts.track_record(src["title"], src["kind"], await ctx.views.others(src["id"], r["id"]), chat=True)
    if r["basis"] == "now":
        _card, facts = await ctx.market.facts(r["token"], q)
        earlier = {"tips": score["tips"] - 1, "staked_usd": score["staked_usd"] - STAKE_USD,
                   "value_usd": round(score["value_usd"] - row["stake"]["value_usd"], 2)}
        text = texts.chat_fresh(q["symbol"], source, float(q["price_usd"]), facts, row["sell"], now(), earlier, history)
    else:
        text = texts.chat_old(r, source, q["symbol"], float(r["price_then"]), float(q["price_usd"]), row["stake"],
                              row["change_pct"], texts.sell_word(row["sell"]), score, now(), history)
    return text, keyboard([link_button(ctx, "Open receipt", r["id"])])


def working(ctx, receipt_id: str | None) -> tuple[str, InlineKeyboardMarkup | None]:
    """The answer in a chat while the receipt isn't ready: a link to it, or with nothing to open, a word to ask again."""
    button = link_button(ctx, "Open receipt", receipt_id) if receipt_id else None
    return (texts.GUEST_WORKING, keyboard([button])) if button else (texts.GUEST_ASK_AGAIN, None)


async def tell(ctx, bot: Bot, r: dict, filed: Filed) -> None:
    """A kept tip changed in the background: tell the person who sent it, in their private chat."""
    if not r.get("added_by") or not r["ledger_id"].startswith("u:"):
        return
    if filed.kind == "receipt" and r["status"] == "late":
        return          # they were told it would quietly appear in the list
    text, markup = await render(ctx, filed)
    await bot.send_message(r["added_by"], text, reply_markup=markup)


# ---------- handlers (registered in private_chat) ----------

async def on_start(message: Message, command: CommandObject, ctx) -> None:
    await ctx.store.touch_user(message.from_user.id, message.from_user.first_name)
    if (command.args or "").startswith(TRACK_PREFIX):
        found = find_tokens(command.args.removeprefix(TRACK_PREFIX))
        if found.tokens:
            await file_tips(message, ctx, found.first[:1])
            return
    first = [app_button(ctx, "Open that receipt", command.args)] if (command.args or "").startswith("r_") else []
    await message.answer(texts.start(),
                         reply_markup=keyboard(first, [app_button(ctx, "See a live example", "example")],
                                               [app_button(ctx, "Open my receipts")]))


async def on_receipts(message: Message, ctx) -> None:
    user = message.from_user
    await ctx.store.touch_user(user.id, user.first_name)
    rows = await ctx.views.scored(await ctx.store.receipts_of_ledger(user_ledger(user.id)))
    if not rows:
        await message.answer(texts.start(),
                             reply_markup=keyboard([app_button(ctx, "See a live example", "example")], [app_button(ctx, "Open my receipts")]))
        return
    value = round(sum(r["stake"]["value_usd"] for r in rows), 2)
    text = texts.receipts_summary(len(rows), len({r["source_id"] for r in rows}), value, 100.0 * len(rows))
    await message.answer(text, reply_markup=keyboard([app_button(ctx, "Open my receipts")]))


async def on_privacy(message: Message, ctx) -> None:
    await message.answer(texts.privacy(ctx.bot_username))


async def on_forget(message: Message, ctx) -> None:
    n = await ctx.store.count_receipts(user_ledger(message.from_user.id))
    await message.answer(texts.forget_ask(n), reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Yes, delete", callback_data="forget:yes"),
        InlineKeyboardButton(text="Keep them", callback_data="forget:no")]]))


async def on_forget_answer(query: CallbackQuery, ctx) -> None:
    if query.data == "forget:yes":
        n = await ctx.store.forget_user(query.from_user.id)
        log.info("a user deleted %s receipts", n)
        await query.message.edit_text(texts.FORGET_DONE)
    else:
        await query.message.delete()
    await query.answer()


async def on_tip(message: Message, ctx) -> None:
    """A forwarded message or anything typed or pasted: look for tokens and file a receipt for each."""
    user = message.from_user
    await ctx.store.touch_user(user.id, user.first_name)
    found = find_tokens(*message_texts(message))
    if not found.tokens:
        await message.answer(texts.OTHER_NETWORK if found.other_network else texts.NO_TOKEN)
        return
    if len(found.tokens) > MAX_TOKENS:
        await message.answer(texts.many(len(found.tokens)))
    await file_tips(message, ctx, found.first)


async def file_tips(message: Message, ctx, addresses: list[str]) -> None:
    """A receipt for each address, from the message's author and time, answered in the private chat."""
    user = message.from_user
    origin = origin_of(message)
    for address in addresses:
        tip = Tip(user_ledger(user.id), origin.kind, origin.key, origin.title, origin.tipped_at, origin.via, user.id, origin.username)
        filed = await ctx.pipeline.file(tip, address)
        text, markup = await render(ctx, filed)
        await message.answer(text, reply_markup=markup)


# ---------- handlers for other chats (registered in other_chats) ----------

async def answer_guest(message: Message, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    await message.answer_guest_query(InlineQueryResultArticle(
        id="receipt", title="Receipt", reply_markup=markup,
        input_message_content=InputTextMessageContent(message_text=text, parse_mode="HTML",
                                                      link_preview_options=LinkPreviewOptions(is_disabled=True))))


async def on_guest(message: Message, ctx) -> None:
    """`@bot` in a chat the bot isn't in. The tip is the message replied to, or the address right after the bot's name;
    it goes into the chat's ledger, and the one answer goes out within four seconds."""
    target = message.reply_to_message
    found = find_tokens(*message_texts(target)) if target else None
    if found and found.tokens:
        origin = author_of(target, "guest", caller=message)
    else:
        own = find_tokens(*message_texts(message))
        if not own.tokens:
            other = own.other_network or (found and found.other_network)
            await answer_guest(message, texts.OTHER_NETWORK if other else texts.GUEST_NO_TOKEN if target else texts.GUEST_NOT_A_REPLY)
            return
        found, origin = own, author_of(message, "guest")
    ledger = await ctx.store.chat_ledger(message.chat.id, chat_title(message.chat))
    tip = Tip(ledger["id"], origin.kind, origin.key, origin.title, origin.tipped_at, "guest",
              message.from_user.id if message.from_user else None, origin.username, receipt_id=new_id("r_"))
    filing = asyncio.create_task(ctx.pipeline.file(tip, found.first[0]))
    try:
        filed = await asyncio.wait_for(asyncio.shield(filing), GUEST_WAIT)
    except TimeoutError:
        ctx.background.add(filing)
        filing.add_done_callback(lambda task: finished_late(ctx, task))
        await answer_guest(message, *working(ctx, tip.receipt_id))
        return
    await answer_guest(message, *await chat_answer(ctx, filed, origin.named))


def finished_late(ctx, task: asyncio.Task) -> None:
    ctx.background.discard(task)
    if not task.cancelled() and task.exception():
        log.error("a guest receipt failed after the answer went out", exc_info=task.exception())


# ---------- inline mode: `@bot <address>` typed in any chat (registered in other_chats) ----------

@dataclass
class InlineCard:
    title: str
    description: str
    text: str
    address: str | None = None     # set for a token: the "Track it in Receipts" link carries it
    thumbnail: str | None = None


async def inline_card(ctx, address: str) -> InlineCard:
    """What a pasted address is, with the same facts a pasted address gets in the private chat. Nothing is filed."""
    res = await ctx.market.resolve(address)
    if res.kind != "token":
        return InlineCard(texts.INLINE_NOT_TOKEN_TITLE[res.kind], texts.INLINE_NOT_TOKEN[res.kind], texts.INLINE_NOT_TOKEN[res.kind])
    q = res.quote
    card, facts = await ctx.market.facts(res.address, q)
    sell, price, as_of = sell_block(q), float(q["price_usd"]), now()
    return InlineCard(texts.inline_title(q["name"], q["symbol"], price), texts.inline_description(facts, sell, as_of),
                      texts.chat_fresh(q["symbol"], None, price, facts, sell, as_of, {}, tracking=False),
                      res.address, None if card["nsfw"] else card["image"])


def inline_lookup(ctx, address: str) -> asyncio.Task:
    """One lookup per token for INLINE_KEEP seconds, shared by every query about it, finished or still running."""
    t = now()
    hit = ctx.inline_cache.get(address)
    if hit and hit[0] > t and not (hit[1].done() and (hit[1].cancelled() or hit[1].exception())):
        return hit[1]
    if len(ctx.inline_cache) > 500:
        ctx.inline_cache = {a: h for a, h in ctx.inline_cache.items() if h[0] > t}
    task = asyncio.create_task(inline_card(ctx, address))
    task.add_done_callback(lambda done: inline_failed(address, done))
    ctx.inline_cache[address] = (t + INLINE_KEEP, task)
    return task


def inline_failed(address: str, task: asyncio.Task) -> None:
    if task.cancelled() or not task.exception():
        return
    if isinstance(task.exception(), DataUnavailable):
        log.warning("inline lookup of %s: market data unavailable: %s", address, task.exception())
    else:
        log.error("inline lookup of %s failed", address, exc_info=task.exception())


def inline_result(result_id: str, title: str, description: str, text: str, markup=None, thumbnail=None) -> InlineQueryResultArticle:
    return InlineQueryResultArticle(
        id=result_id, title=title, description=description, thumbnail_url=thumbnail, reply_markup=markup,
        input_message_content=InputTextMessageContent(message_text=text, parse_mode="HTML",
                                                      link_preview_options=LinkPreviewOptions(is_disabled=True)))


def track_link(ctx, address: str) -> InlineKeyboardMarkup:
    """A plain url button: web_app buttons work only in the private chat with the bot. The base58 address fits
    the start parameter (A-Z, a-z, 0-9, _ and -, up to 64 characters)."""
    return keyboard([InlineKeyboardButton(text=texts.INLINE_TRACK, url=f"https://t.me/{ctx.bot_username}?start={TRACK_PREFIX}{address}")])


async def on_inline(query: InlineQuery, ctx) -> None:
    """`@bot <address>` in any chat: one card with the token's price and whether it can be sold today. The message
    it sends ends with a link that opens the bot and starts tracking the token, as a pasted address would."""
    found = find_tokens(query.query)
    if not found.tokens:
        hint = inline_result("hint", texts.INLINE_HINT_TITLE, texts.OTHER_NETWORK if found.other_network else texts.INLINE_HINT,
                             texts.inline_hint_message(ctx.bot_username))
        await query.answer([hint], cache_time=INLINE_CACHE_TIME,
                           button=InlineQueryResultsButton(text=texts.INLINE_OPEN, start_parameter="inline"))
        return
    address = found.tokens[0]
    try:
        card = await asyncio.wait_for(asyncio.shield(inline_lookup(ctx, address)), INLINE_WAIT)
    except Exception as e:      # logged by inline_failed(); a timeout leaves the lookup running into the cache
        if isinstance(e, TimeoutError):
            log.warning("inline lookup of %s took longer than %ss, answered without it", address, INLINE_WAIT)
        down = inline_result(address, texts.INLINE_DOWN_TITLE, texts.INLINE_DOWN, texts.INLINE_DOWN, track_link(ctx, address))
        await query.answer([down], cache_time=0)
        return
    markup = track_link(ctx, card.address) if card.address else None
    await query.answer([inline_result(card.address or address, card.title, card.description, card.text, markup, card.thumbnail)],
                       cache_time=INLINE_CACHE_TIME)


async def on_added(event: ChatMemberUpdated, bot: Bot, ctx) -> None:
    await ctx.store.chat_ledger(event.chat.id, chat_title(event.chat))
    await bot.send_message(event.chat.id, texts.greeting(ctx.bot_username))


async def on_board(message: Message, ctx) -> None:
    ledger = await ctx.store.chat_ledger(message.chat.id, chat_title(message.chat))
    rows = await ctx.views.scored(await ctx.store.receipts_of_ledger(ledger["id"]))
    if not rows:
        await message.answer(texts.board_empty(ctx.bot_username))
        return
    names = {s["id"]: s["title"] for s in await ctx.store.sources_of_ledger(ledger["id"])}
    by_source: dict[str, list] = {}
    for r in rows:
        by_source.setdefault(r["source_id"], []).append(r)
    tally = sorted(((names[sid], len(rs), STAKE_USD * len(rs), round(sum(r["stake"]["value_usd"] for r in rs), 2))
                    for sid, rs in by_source.items()), key=lambda t: (-t[1], -t[3]))
    people = [t for t in tally if t[1] >= 3][:10]
    few = [t[0] for t in tally if t[1] < 3]
    await message.answer(texts.board(ledger["title"], people, few),
                         reply_markup=keyboard([link_button(ctx, "Open the board", "c_" + ledger["link_token"])]))


async def on_group_help(message: Message, ctx) -> None:
    await message.answer(texts.group_help(ctx.bot_username))


async def on_group_message(message: Message, bot: Bot, ctx) -> None:
    """Any other message the bot gets in a group: as an admin it gets them all, as a member only replies to it
    and commands. A message naming a token is a tip from its author; a reply that mentions the bot checks
    the message it replies to."""
    if not message.from_user or bot_wrote(message):
        return
    target, found = message, find_tokens(*message_texts(message))
    if not found.tokens and message.reply_to_message and mentions(message, ctx.bot_username):
        target = message.reply_to_message
        found = find_tokens(*message_texts(target))
    if not found.tokens or bot_wrote(target):
        return
    ledger = await ctx.store.chat_ledger(message.chat.id, chat_title(message.chat))
    origin = author_of(target, "group", caller=message)
    for address in found.first:
        if await ctx.store.named_lately(ledger["id"], address, now() - GROUP_TOKEN_ONCE):
            continue
        tip = Tip(ledger["id"], origin.kind, origin.key, origin.title, origin.tipped_at, "group", message.from_user.id, origin.username)
        filed = await ctx.pipeline.file(tip, address)
        if filed.kind != "receipt" or now() - ctx.group_replies.get(message.chat.id, -GROUP_QUIET) < GROUP_QUIET:
            continue
        ctx.group_replies[message.chat.id] = now()
        text, markup = await chat_answer(ctx, filed, origin.named)
        await bot.send_message(message.chat.id, text, reply_markup=markup, reply_parameters=ReplyParameters(message_id=target.message_id))
