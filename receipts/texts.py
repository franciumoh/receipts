"""Every word the bot says. HTML parse mode; numbers are written by fmt.py exactly as the mini app writes them.
Names of people and channels are escaped and cut to 32 characters. Times are relative: the bot
doesn't know the reader's time zone."""
import html

from . import fmt

CG = '<a href="https://www.coingecko.com/en/api/?utm_source=receipts&utm_medium=referral">Powered by Coingecko API</a>'
STAKE = "$100"


def cut(s: str, n: int = 32) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def name(s: str, n: int = 32) -> str:
    """A person's or channel's name, ready for an HTML message."""
    return html.escape(cut(s, n), quote=False)


def esc(s: str) -> str:
    return html.escape(s or "", quote=False)


# ---------- private chat ----------

def start() -> str:
    """Changed from the bot texts from design: it doesn't offer answers in other chats, since guest mode is off for this bot."""
    return ("<b>Receipts keeps score on token tips.</b>\n\n"
            "Forward me any message that names a Solana token. I'll show the price when it was posted, "
            "the price now, and what $100 put in back then would be worth today.\n\n"
            "Add me to a group as an admin and I'll do the same for every tip posted there. "
            "/board in the group shows who tips there and how it went.")


SELL_LINE = {
    "easy": "Easy to sell today.",
    "discount": "Can be sold today, at a small loss.",
    "hard": "Hard to sell: very little money is left in its pool.",
    "none": "It can't be sold: almost no money is left in its pool.",
    # Not in the bot texts from design: "none" because nobody traded it, while money is still in the pool.
    "quiet": "Nobody has traded it in 24 hours, so it counts as unsellable for now.",
}


def sell_word(sell: dict) -> str:
    """The key into SELL_LINE: a token that can't be sold either has almost no money left in its pool
    or has had no trades in 24 hours."""
    return "quiet" if sell["state"] == "none" and sell["other_side_usd"] >= 10 else sell["state"]


def so_far(source: str, score: dict) -> str:
    if score["tips"] < 2:
        return f"First tip from {name(source)} on file."
    return (f"{name(source)} so far: {fmt.plural(score['tips'], 'tip', 'tips')}, "
            f"{fmt.usd(score['staked_usd'])} → {fmt.usd(score['value_usd'])}.")


# Not in the bot texts from design: the source's other tips with every receipt, and how close to the tip its price is.

def track_record(source: str, kind: str, others: dict, chat: bool) -> list[str]:
    """The source's other tips on file that have an outcome already, shown when there are two or more:
    how many, how many are worth more than the $100 put in, and what $100 on each is worth on average."""
    n = others["tips"]
    if n < 2:
        return []
    if chat:
        head = f"{name(source)}'s other {fmt.count(n)} tips in this chat"
    elif kind == "self":
        head = f"Your other {fmt.count(n)} picks"
    else:
        head = f"Your other {fmt.count(n)} tips from {name(source)}"
    up = "none" if others["up"] == 0 else fmt.count(others["up"])
    return [f"{head}: {up} in profit, {STAKE} on each → {fmt.usd(others['average_usd'])} on average."]


def then_note(r: dict) -> str:
    """How close to the tip its price is. Receipts filed before the price came from the minute before the tip's
    own one carry the price of the tip's minute."""
    if r["basis"] != "minute_candle":
        return ""
    minute = r["tipped_at"] - r["tipped_at"] % 60
    if r["then_at"] >= minute:
        return " (in the minute of the post)"
    if r["then_at"] == minute - 60:
        return " (a minute before the post)"
    return f" (last trade {fmt.span(r['tipped_at'] - r['then_at'])} before the post)"


def forwarded(r: dict, source: str, symbol: str, price_then: float, price_now: float, stake: dict, change_pct: float,
              sell_state: str, score: dict, now: int, record: list[str] = ()) -> str:
    """A receipt for a tip with a past price: forwarded, or kept and finished later. record: track_record()."""
    second = f"{esc(symbol)}, posted {fmt.ago(r['tipped_at'], now)}"
    if r["basis"] == "first_trade" and r["then_at"] <= r["tipped_at"]:
        second += ", as trading in it began. Counted from its first trade."
    elif r["basis"] == "first_trade":
        second += f", before anyone had traded it. Counted from the first trade, {fmt.span(r['then_at'] - r['tipped_at'])} later."
    return "\n".join([
        f"<b>Receipt No. {r['no']}</b> · tip from <b>{name(source)}</b>",
        second,
        "",
        f"Price then {fmt.price(price_then)}{then_note(r)}",
        f"Price now {fmt.price(price_now)}",
        "",
        f"<b>{STAKE} then → {fmt.usd(stake['value_usd'])} now</b> ({fmt.pct(change_pct)})",
        SELL_LINE[sell_state],
        "",
        *(record or [so_far(source, score)]),
        "",
        CG,
    ])


def before_you_decide(facts: dict, sell: dict, as_of: int) -> list[str]:
    lp = facts.get("launchpad")
    if lp and not lp["completed"]:
        lines = [f"· still on its launchpad, {fmt.js_round(lp['graduation_percentage'])}% of the way to open trading"]
    else:
        age = as_of - facts["first_seen_at"]
        lines = [f"· trading for {'at least ' if age > 180 * 86400 else ''}{fmt.span(age)}"]
    if facts.get("holders") is not None:
        held = fmt.plural(facts["holders"], "wallet holds", "wallets hold") + " it"
        if facts.get("top10_pct") is not None:
            held += f", the 10 biggest hold {fmt.js_round(facts['top10_pct'])}%"
        lines.append("· " + held)
    if sell_word(sell) == "quiet":
        lines.append("· nobody has traded it in the last 24 hours")
    elif sell["state"] == "none":
        lines.append("· it can't really be sold today")
    else:
        lines.append(f"· selling $100 of it today would return about {fmt.usd(sell['quotes'][0]['get_usd'])}")
    if facts.get("mint_authority") == "yes":
        lines.append("· its creator can create more at any time")
    if facts.get("freeze_authority") == "yes":
        lines.append("· it can be frozen in your wallet")
    for flag in (facts.get("chain") or {}).get("flags") or []:
        if flag["kind"] == "permanent_delegate":
            lines.append("· its issuer can move or burn it in any wallet")
        if flag["kind"] == "transfer_fee":
            lines.append(f"· a fee of {_js_number(flag['percent'])}% is taken on every transfer")
    return lines


def _js_number(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def fresh(r: dict, symbol: str, price_now: float, facts: dict, sell: dict, as_of: int, record: list[str] = ()) -> str:
    """A receipt that starts at today's price: a pasted address, or a tip younger than ten minutes.
    record: track_record(), the source's other tips, right before the facts about the token."""
    return "\n".join([
        f"<b>Receipt No. {r['no']}</b> · {esc(symbol)}",
        f"Price now {fmt.price(price_now)}. Tracking starts now.",
        *([""] + list(record) if record else []),
        "",
        "Before you decide:",
        *before_you_decide(facts, sell, as_of),
        "",
        CG,
    ])


def many(n: int) -> str:
    return f"This message names {n} tokens. Here are receipts for the first three."


def on_file(no: int, symbol: str, source: str, stake: dict, change_pct: float) -> str:
    return (f"Already on file: <b>Receipt No. {no}</b>, {esc(symbol)} from {name(source)}.\n"
            f"{STAKE} then → {fmt.usd(stake['value_usd'])} now ({fmt.pct(change_pct)}).")


NO_TOKEN = ("I couldn't find a Solana token in that message.\n\n"
            "A tip needs the token's address (a long string of letters and digits) or a link to it on pump.fun, "
            "DEX Screener, GeckoTerminal, Birdeye, Jupiter or Solscan. If the tip only says a name like \"buy BONK\", "
            "open the token's page and send me its address.")

OTHER_NETWORK = "That address is from another network (it starts with 0x). I work with Solana tokens for now."

WALLET_NOT_TOKEN = "That's a wallet address, a tip needs the address of the token itself."
WALLET = (WALLET_NOT_TOKEN + "\n\n"
          "If it's your own wallet and you want to see which tips you really bought, open your receipts and tap "
          "\"Did you buy any of these?\".")

NOT_TRADED = ("That's a real Solana token, but no exchange trades it yet, so there's no price to record. "
              "If it just launched, send it again in a few minutes.")

DATA_DOWN = "The price data isn't answering right now. I've saved the tip and will send the receipt as soon as it's ready."

DATA_LATE = "I still can't get a price for that tip. It's saved, and the receipt will appear in your list when the data comes back."

# Not in the bot texts from design: a forwarded tip older than the data plan's six months of history.
TOO_OLD = "That tip is more than six months old. Prices that far back can't be read yet, so there's nothing to record."
NO_PRICE = "Nobody traded this token for a long time after that tip, so there's no price to record."


def receipts_summary(tips: int, sources: int, value_usd: float, staked_usd: float) -> str:
    who = "1 person or channel" if sources == 1 else f"{fmt.count(sources)} people and channels"
    return (f"Your receipts: {fmt.plural(tips, 'tip', 'tips')} from {who}.\n"
            f"$100 on each would be {fmt.usd(value_usd)} today, out of {fmt.usd(staked_usd)}.")


def privacy(bot: str) -> str:
    return ("<b>What I keep</b>\n"
            "· messages you forward to me, only if they name a token: who posted them, when, and the token\n"
            f"· tips checked with @{esc(bot)} in chats: the same three things\n"
            "· your wallet address, if you add one. It's public information and I can only read it\n\n"
            "<b>What I don't keep</b>\n"
            "· any other messages from any chat\n"
            "· anything that could move your money. I never ask for a seed phrase or a signature\n\n"
            "Send /forget to delete your receipts and your wallet address.")


def forget_ask(n: int) -> str:
    return (f"Delete all {fmt.count(n)} of your receipts and your wallet address? "
            "Receipts in group chats stay, they belong to the chat.")


FORGET_DONE = "Done. Your receipts and wallet address are deleted."

# ---------- in other chats: guest answers (@bot) and groups ----------

def in_chat(source: str, score: dict, earlier: bool) -> list[str]:
    """The source's record in this chat: all their tips here, or only the ones before this one."""
    if score["tips"] < 1:
        return []
    what = "earlier tips" if earlier else "tips"
    return ["", f"{name(source)}'s {what} checked in this chat: {fmt.count(score['tips'])} · "
                f"{fmt.usd(score['staked_usd'])} → {fmt.usd(score['value_usd'])}"]


def chat_old(r: dict, source: str | None, symbol: str, price_then: float, price_now: float, stake: dict, change_pct: float,
             sell_state: str, score: dict, as_of: int, record: list[str] = ()) -> str:
    """A tip with a past price, answered in a chat. source is None when the author of the tip is unknown.
    record: track_record(), which takes the place of the source's line when it has something to say."""
    head = f"<b>{esc(symbol)}</b>" + (f" · tip from <b>{name(source)}</b>, {fmt.ago(r['tipped_at'], as_of)}" if source else "")
    lines = [head]
    if r["basis"] == "first_trade" and r["then_at"] <= r["tipped_at"]:
        lines.append("Posted as trading in it began. Counted from its first trade.")
    elif r["basis"] == "first_trade":
        lines.append(f"Posted before anyone had traded it. Counted from the first trade, {fmt.span(r['then_at'] - r['tipped_at'])} later.")
    lines += ["", f"Price then {fmt.price(price_then)}{then_note(r)} → now {fmt.price(price_now)}", "",
              f"<b>{STAKE} then → {fmt.usd(stake['value_usd'])} now</b> ({fmt.pct(change_pct)})", SELL_LINE[sell_state]]
    if source and record:
        lines += [""] + list(record)
    elif source and score["tips"] >= 2:
        lines += in_chat(source, score, earlier=False)
    return "\n".join(lines + ["", CG])


def chat_fresh(symbol: str, source: str | None, price_now: float, facts: dict, sell: dict, as_of: int, earlier: dict,
               record: list[str] = (), tracking: bool = True) -> str:
    """A tip younger than ten minutes, answered in a chat; earlier is the source's record before it.
    record: track_record(), shown before the facts about the token in place of the record line.
    tracking=False: a token looked up in inline mode, where nothing is filed."""
    head = f"<b>{esc(symbol)}</b>" + (f" · tip from <b>{name(source)}</b>, just now" if source else "")
    lines = [head, f"Price now {fmt.price(price_now)}." + (" Tracking starts now." if tracking else "")]
    if source and record:
        lines += [""] + list(record)
    lines += ["", "Before you decide:", *before_you_decide(facts, sell, as_of)]
    if source and not record:
        lines += in_chat(source, earlier, earlier=True)
    return "\n".join(lines + ["", CG])


GUEST_WORKING = "Working on the receipt. Open it in a moment."
# Not in the bot texts from design: the same answer before the mini app has its address, with no button to open.
GUEST_ASK_AGAIN = "Working on the receipt. Ask me again in a minute and I'll show it."
GUEST_NOT_A_REPLY = "Reply to the message with the tip and mention me, or put the token's address right after my name."
GUEST_NO_TOKEN = "I don't see a Solana token in that message. A tip needs the token's address or a link to its page."


# Not in the bot texts from design: inline mode, `@bot <address>` typed in any chat. Nothing is filed until
# someone taps "Track it in Receipts" and opens the bot.
INLINE_HINT_TITLE = "Paste a Solana token address"
INLINE_HINT = "I'll show its price now and whether it can be sold today."
INLINE_DOWN_TITLE = "Couldn't get the data"
INLINE_DOWN = "The price data isn't answering right now. Try again in a minute."
INLINE_TRACK = "Track it in Receipts"
INLINE_OPEN = "Open Receipts"
INLINE_NOT_TOKEN_TITLE = {"wallet": "That's a wallet address", "no_pool": "Not traded yet", "not_found": "No token at that address"}
INLINE_NOT_TOKEN = {"wallet": WALLET_NOT_TOKEN, "no_pool": NOT_TRADED, "not_found": GUEST_NO_TOKEN}


def inline_hint_message(bot: str) -> str:
    return f"Type <code>@{esc(bot)}</code> and paste a Solana token's address to see its price now and whether it can be sold today."


def inline_title(token_name: str, symbol: str, price_now: float) -> str:
    return f"{cut(token_name)} ({cut(symbol, 16)}) · {fmt.price(price_now)}"


def inline_description(facts: dict, sell: dict, as_of: int) -> str:
    """The verdict on selling today, then the first two lines of before_you_decide(): the token's age and who holds it."""
    known = "; ".join(line.removeprefix("· ") for line in before_you_decide(facts, sell, as_of)[:2])
    return SELL_LINE[sell_word(sell)] + "\n" + known[:1].upper() + known[1:]


def greeting(bot: str) -> str:
    return ("I keep score on token tips in this chat.\n\n"
            f"To check a tip, reply to it with <code>@{esc(bot)}</code>.\n"
            "To have me catch every tip by myself, make me an admin. I only keep messages that name a token.\n\n"
            "/board shows who tips here and how it went.")


def board(chat: str, people: list[tuple[str, int, float, float]], few: list[str]) -> str:
    """people: (name, tips, staked, value) with three tips or more, most tips first; few: names with one or two."""
    lines = [f"<b>Who tips in {name(chat)}</b>", f"{STAKE} on each tip, counted today", ""]
    lines += [f"{name(n)} · {fmt.plural(k, 'tip', 'tips')} · {fmt.usd(s)} → {fmt.usd(v)}" for n, k, s, v in people]
    if few:
        lines += ([""] if people else []) + [f"Too few tips to judge: {', '.join(name(n) for n in few)}."]
    return "\n".join(lines + ["", CG])


def board_empty(bot: str) -> str:
    return f"No tips on file in this chat yet. Reply to a tip with <code>@{esc(bot)}</code> and it will appear here."


def group_help(bot: str) -> str:
    return (f"Reply to any message that names a Solana token with <code>@{esc(bot)}</code>. "
            "I'll show what the price was when it was posted and what $100 would be worth now.")


COMMANDS_PRIVATE = [("start", "How it works"), ("receipts", "Open my receipts"), ("privacy", "What I keep and how to delete it")]
COMMANDS_GROUPS = [("board", "Who tips in this chat and how it went"), ("help", "How to check a tip")]
SHORT_DESCRIPTION = "See how past token tips turned out before you follow the next one. Solana tokens."


def description() -> str:
    """Changed from the bot texts from design like start(): groups instead of any chat."""
    return ("Someone tells you to buy a token. Should you listen?\n\n"
            "Forward the tip here and get a receipt: the price at that moment, the price now, and whether the token "
            "can still be sold. Receipts keeps score for everyone who gives you tips.\n\n"
            "It works in groups too: add it as an admin and it keeps score on every tip posted there.")
