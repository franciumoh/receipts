"""Market data as the rest of the app needs it: what an address is, the price at a moment,
prices now, token facts and the chart. Coingecko and Solana answers are cached in memory by
the clients and kept in the database, so a page still opens when a source is briefly down."""
import json
import logging
from dataclasses import dataclass

from . import formulas as F
from .coingecko import ApiError, CoinGecko, NotFound
from .db import Store, now
from .solana_rpc import RpcError, SolanaRpc, account_kind
from .tokens import NOT_TIPS

log = logging.getLogger(__name__)

BATCH = 30                    # addresses per call of No. 2
FRESH_TIP = 600               # a tip younger than ten minutes is priced at today's price
NO_HISTORY_AFTER = 180 * 86400  # candles older than six months need the Analyst plan
STALE_LIMIT = 2 * 3600        # beyond this age a price is not shown when it can't be refreshed
OTHER_POOLS = 5               # other pools tried, most money first, when the main one hadn't traded by the tip
FIRST_TRADE_WITHIN = 1000     # minutes after the tip searched for the first trade: as many candles as one call returns
TTL_INFO = 3600
TTL_CHAIN = 600


class DataUnavailable(Exception):
    """Market data needed right now could not be read. The cause is chained."""


@dataclass
class Resolved:
    kind: str                 # token, wallet, no_pool, not_found
    address: str
    quote: dict | None = None


@dataclass
class PriceThen:
    price: str                # repr(float), kept as is in the receipt and its fingerprint
    at: int
    basis: str                # minute_candle, first_trade, now
    pool: str


class Market:
    def __init__(self, cg: CoinGecko, rpc: SolanaRpc, store: Store):
        self.cg = cg
        self.rpc = rpc
        self.store = store
        self.hot: dict[str, float] = {}   # token -> when its receipt was last opened, for the refresher

    # ---------- step 2: what is this address ----------

    async def resolve(self, address: str) -> Resolved:
        try:
            answer = await self._token_or_none(address)
            if answer is None:
                token = await self._token_of_pool(address)
                if token:
                    address = token
                    answer = await self._token_or_none(address)
            if answer is None:
                value, _ = await self.rpc.account(address)
                kind = account_kind(value)
                return Resolved({"wallet": "wallet", "mint": "no_pool"}.get(kind, "not_found"), address)
        except (ApiError, RpcError) as e:
            raise DataUnavailable(str(e)) from e
        quote = F.quotes_from_answer(answer).get(address)
        if quote is None:
            return Resolved("no_pool", address)
        await self.store.save_quote(quote, now())
        created = [F.iso_ts(p["attributes"]["pool_created_at"]) for p in answer.get("included") or []
                   if (p.get("attributes") or {}).get("pool_created_at")]
        tok = await self.store.token(address)
        if created and not (tok or {}).get("first_seen_at"):
            await self.store.save_first_seen(address, min(created))
        return Resolved("token", address, quote)

    async def _token_or_none(self, address: str) -> dict | None:
        try:
            return await self.cg.token(address)
        except NotFound:
            return None

    async def _token_of_pool(self, address: str) -> str | None:
        """Links from DEX Screener and GeckoTerminal often carry the pool's address. The tip is its token."""
        try:
            pool = await self.cg.pool(address)
        except NotFound:
            return None
        rel = pool["data"]["relationships"]
        base = rel["base_token"]["data"]["id"].removeprefix("solana_")
        other = rel["quote_token"]["data"]["id"].removeprefix("solana_")
        token = base if base not in NOT_TIPS else other
        return None if token in NOT_TIPS else token

    # ---------- step 3: the price at the moment of the tip ----------

    @staticmethod
    def history_reaches(tipped_at: int, plan: str) -> bool:
        """Minute candles go back six months, except on the Analyst plan (COINGECKO_PLAN=pro)."""
        return plan == "pro" or now() - tipped_at <= NO_HISTORY_AFTER

    async def price_then(self, address: str, quote: dict, tipped_at: int, paste: bool, plan: str) -> PriceThen | None:
        """The price just before the tip: the close of the last full minute before the minute the tip was posted in.
        The candle of the tip's own minute can hold trades made after the tip, so it never counts; a pool that was
        quiet then gives its last earlier trade. A token nobody had traded before that minute is counted from its
        first trade, at the open of the first minute with trades, which can be the tip's own minute.
        None when there is no trade within FIRST_TRADE_WITHIN minutes. Call history_reaches first."""
        t = now()
        if paste or t - tipped_at < FRESH_TIP:
            return PriceThen(F.price_string(quote["price_usd"]), t, "now", quote["pool"])
        minute = tipped_at - tipped_at % 60
        try:
            c = await self._closed_before(quote["pool"], address, minute)
            if c:
                return PriceThen(F.price_string(c[4]), int(c[0]), "minute_candle", quote["pool"])
            # The largest pool didn't trade before the tip. Try the others, the ones with most money first.
            pools = await self.cg.token_pools(address)
            others = sorted((p for p in pools.get("data") or [] if p["attributes"]["address"] != quote["pool"]),
                            key=lambda p: -float(p["attributes"].get("reserve_in_usd") or 0))
            for p in others[:OTHER_POOLS]:
                c = await self._closed_before(p["attributes"]["address"], address, minute)
                if c:
                    return PriceThen(F.price_string(c[4]), int(c[0]), "minute_candle", p["attributes"]["address"])
            # Nobody had traded it before the tip: count from its first trade.
            window = await self._candles(quote["pool"], address, "minute", 1, FIRST_TRADE_WITHIN,
                                         before=minute + FIRST_TRADE_WITHIN * 60 - 1)
            after = [c for c in window if c[0] >= minute]
            if after:
                c = min(after)
                return PriceThen(F.price_string(c[1]), int(c[0]), "first_trade", quote["pool"])
            return None
        except ApiError as e:
            raise DataUnavailable(str(e)) from e

    async def _closed_before(self, pool: str, token: str, minute: int) -> list | None:
        """The pool's last one-minute candle that closed before `minute` began. before_timestamp also returns the
        candle containing the timestamp, hence the second before the minute, and the check on what came back."""
        got = await self._candles(pool, token, "minute", 1, 1, before=minute - 1)
        return got[0] if got and got[0][0] < minute else None

    async def _candles(self, pool, token, timeframe, aggregate, limit, before=None) -> list:
        try:
            return await self.cg.candles(pool, token, timeframe, aggregate, limit, before=before)
        except NotFound:
            return []

    # ---------- prices now ----------

    async def refresh(self, addresses: list[str]) -> dict[str, dict]:
        """No. 2 in batches of 30. Saves and returns the quotes that came back."""
        got = {}
        for i in range(0, len(addresses), BATCH):
            answer = await self.cg.tokens(addresses[i:i + BATCH])
            at = now()
            for addr, q in F.quotes_from_answer(answer).items():
                await self.store.save_quote(q, at)
                got[addr] = dict(q, at=at)
        return got

    async def quotes(self, addresses: list[str], max_age: int) -> dict[str, dict]:
        """Latest quotes, refreshing those older than max_age. When the refresh fails, quotes up to
        two hours old are still shown; anything older or missing makes the page fail with a clear error."""
        addresses = list(dict.fromkeys(addresses))
        have = await self.store.quotes(addresses)
        t = now()
        stale = [a for a in addresses if a not in have or t - have[a]["at"] > max_age]
        if stale:
            try:
                have.update(await self.refresh(stale))
            except ApiError as e:
                unusable = [a for a in addresses if a not in have or t - have[a]["at"] > STALE_LIMIT]
                if unusable:
                    raise DataUnavailable(str(e)) from e
                log.warning("prices not refreshed, showing the last ones read: %s", e)
        missing = [a for a in addresses if a not in have]
        if missing:
            raise DataUnavailable(f"no price for {len(missing)} token(s)")
        return have

    # ---------- token facts ----------

    async def facts(self, address: str, quote: dict) -> tuple[dict, dict]:
        """(token card, facts block). Each part falls back to what was read before when its source is down."""
        tok = await self.store.token(address) or {}
        t = now()
        info = json.loads(tok["info_json"]) if tok.get("info_json") else None
        if not tok.get("info_at") or t - tok["info_at"] > TTL_INFO:
            try:
                info = (await self.cg.token_info(address))["data"]["attributes"]
                await self.store.save_info(address, info, t)
            except ApiError as e:
                log.warning("token facts not refreshed for %s: %s", address, e)
        chain_value = json.loads(tok["chain_json"]) if tok.get("chain_json") else None
        chain_at = tok.get("chain_at")
        if not chain_at or t - chain_at > TTL_CHAIN:
            try:
                chain_value, read_at = await self.rpc.account(address)
                chain_at = int(read_at)
                await self.store.save_chain(address, chain_value, chain_at)
            except RpcError as e:
                log.warning("mint account not read for %s: %s", address, e)
        first_seen = tok.get("first_seen_at")
        try:
            seen = F.first_seen(await self.cg.token_pools(address))
            if seen and seen != first_seen:
                first_seen = seen
                await self.store.save_first_seen(address, seen)
        except ApiError as e:
            log.warning("token pools not read for %s: %s", address, e)
        if first_seen is None:
            raise DataUnavailable(f"no age known for {address}")
        chain = F.chain_from(chain_value)
        card = F.token_card(quote, info)
        return card, F.facts_block(info, first_seen, chain, chain_at if chain else None, quote["launchpad"])

    async def cards(self, quotes: dict[str, dict]) -> dict[str, dict]:
        """Token cards for list rows, from what is stored: lists never wait for token facts."""
        toks = await self.store.tokens(list(quotes))
        out = {}
        for addr, q in quotes.items():
            t = toks.get(addr) or {}
            out[addr] = {"address": addr, "symbol": q["symbol"], "name": q["name"], "image": t.get("image"), "nsfw": bool(t.get("nsfw"))}
        return out

    # ---------- the chart ----------

    async def chart(self, receipt: dict, quote: dict, price_then: float, price_now: float, as_of: int) -> dict:
        """No. 5: hourly candles, or 15-minute ones for tips younger than three days. Closed candles stay in the
        database, so the chart still draws if the source is down and the tail is all that's missing."""
        young = as_of - receipt["tipped_at"] < 3 * 86400
        timeframe, aggregate, frame = ("minute", 15, "m15") if young else ("hour", 1, "h1")
        pool = quote["pool"]
        try:
            fresh = await self._candles(pool, receipt["token"], timeframe, aggregate, 1000)
            await self.store.save_candles(pool, frame, fresh)
        except ApiError as e:
            if not await self.store.candles(pool, frame, receipt["tipped_at"]):
                raise DataUnavailable(str(e)) from e
            log.warning("chart tail not refreshed for %s: %s", receipt["id"], e)
        candles = await self.store.candles(pool, frame, receipt["tipped_at"] - 1)
        return F.chart(candles, receipt["tipped_at"], price_then, price_now, as_of)

    def opened(self, token: str) -> None:
        self.hot[token] = now()
