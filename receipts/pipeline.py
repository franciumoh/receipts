"""From a tip to a receipt. The same steps for every way a tip comes in: forwarded, pasted,
caught in a group, checked as a guest, or picked from the trending list.

Step 1 (finding addresses in a message) is in tokens.py, steps 2 and 3 in market.py.
"""
import logging
import sqlite3
import time
from dataclasses import dataclass

from . import formulas as F
from .coingecko import ApiError
from .db import EXAMPLE, Store, now
from .market import DataUnavailable, Market
from .tokens import NOT_TIPS

log = logging.getLogger(__name__)

PENDING_FOR = 15 * 60         # retried every minute this long, then the person is told and it goes on quietly
LATE_EVERY = 600
TRENDING_EVERY = 6 * 3600
TRENDING_REPEAT_AFTER = 7 * 86400
TRENDING = ("list", "list:trending", "Trending on Solana")


@dataclass
class Tip:
    ledger_id: str
    source_kind: str          # user, hidden_user, channel, chat, self, list
    source_key: str
    source_title: str
    tipped_at: int
    via: str                  # forward, paste, guest, group, auto
    added_by: int | None = None
    source_username: str | None = None
    receipt_id: str | None = None   # set ahead when a link to the receipt goes out before it's ready (guest answers)


@dataclass
class Filed:
    kind: str                 # receipt, on_file, wallet, no_pool, not_found, too_old, no_price, pending, late
    address: str
    receipt: dict | None = None
    source: dict | None = None


class Pipeline:
    def __init__(self, store: Store, market: Market, plan: str, sealer=None):
        self.store = store
        self.market = market
        self.plan = plan
        self.sealer = sealer          # seal.Sealer, or None when receipts are not sealed
        self.late_tries: dict[str, float] = {}

    async def file(self, tip: Tip, address: str, keep_pending: bool = True) -> Filed:
        """Steps 2 to 5 for one address. With keep_pending, a tip that can't be priced because market
        data is down is kept and retried; without it the DataUnavailable goes up to the caller.
        A tip older than the price history (too_old) or with no trade around it (no_price) files nothing."""
        src = await self.store.source(tip.ledger_id, tip.source_kind, tip.source_key, tip.source_title, tip.source_username)
        old = await self.store.find_receipt(tip.ledger_id, src["id"], address, tip.tipped_at)
        if old:
            return Filed("on_file", address, old, src)
        try:
            res = await self.market.resolve(address)
            if res.kind != "token":
                return Filed(res.kind, res.address, None, src)
            if res.address != address:
                old = await self.store.find_receipt(tip.ledger_id, src["id"], res.address, tip.tipped_at)
                if old:
                    return Filed("on_file", res.address, old, src)
            if not self.market.history_reaches(tip.tipped_at, self.plan):
                return Filed("too_old", res.address, None, src)
            price = await self.market.price_then(res.address, res.quote, tip.tipped_at, tip.via == "paste", self.plan)
        except DataUnavailable as e:
            if not keep_pending:
                raise
            log.warning("market data down, tip kept for a retry: %s", e)
            row = await self._add(tip, src, address, None, "pending")
            return Filed("pending", address, row, src) if row else await self._on_file(tip, src, address)
        if price is None:
            return Filed("no_price", res.address, None, src)
        row = await self._add(tip, src, res.address, price, "ok")
        if row is None:
            return await self._on_file(tip, src, res.address)
        row = await self._finish(row, src)
        await self._prefetch(res.address, res.quote)
        return Filed("receipt", res.address, row, src)

    async def _add(self, tip: Tip, src: dict, token: str, price, status: str) -> dict | None:
        return await self.store.add_receipt(
            ledger_id=tip.ledger_id, source_id=src["id"], token=token, via=tip.via, tipped_at=tip.tipped_at,
            added_by=tip.added_by, pool=price.pool if price else None, price_then=price.price if price else None,
            then_at=price.at if price else None, basis=price.basis if price else None, status=status, receipt_id=tip.receipt_id)

    async def _on_file(self, tip: Tip, src: dict, token: str) -> Filed:
        return Filed("on_file", token, await self.store.find_receipt(tip.ledger_id, src["id"], token, tip.tipped_at), src)

    async def _finish(self, row: dict, src: dict) -> dict:
        """Step 6: the fingerprint, and with SOLANA_SEAL_SECRET set the seal that carries it to Solana."""
        seal = F.fingerprint(row["no"], src["id"], row["token"], row["tipped_at"], row["price_then"], row["pool"])
        await self.store.set_seal_hash(row["id"], seal)
        if self.sealer:
            await self.sealer.queue(row["id"], seal)
        return dict(row, seal_hash=seal)

    async def _prefetch(self, address: str, quote: dict) -> None:
        """Token facts for the receipt page, read while the person reads the chat message."""
        try:
            await self.market.facts(address, quote)
        except DataUnavailable as e:
            log.warning("token facts not prefetched for %s: %s", address, e)

    # ---------- tips kept while the data was down ----------

    async def retry_pending(self) -> list[tuple[dict, Filed]]:
        """One pass over kept tips. Returns (receipt row, what happened) for each one that changed."""
        changed = []
        for r in await self.store.all("SELECT * FROM receipts WHERE status IN ('pending', 'late') ORDER BY added_at"):
            if r["status"] == "late" and time.monotonic() - self.late_tries.get(r["id"], 0) < LATE_EVERY:
                continue
            self.late_tries[r["id"]] = time.monotonic()
            src = await self.store.source_by_id(r["source_id"])
            try:
                res = await self.market.resolve(r["token"])
                if res.kind != "token":
                    await self.store.delete_receipt(r["id"])
                    changed.append((r, Filed(res.kind, res.address, None, src)))
                    continue
                if not self.market.history_reaches(r["tipped_at"], self.plan):
                    await self.store.delete_receipt(r["id"])
                    changed.append((r, Filed("too_old", res.address, None, src)))
                    continue
                price = await self.market.price_then(res.address, res.quote, r["tipped_at"], False, self.plan)
            except DataUnavailable as e:
                if r["status"] == "pending" and now() - r["added_at"] > PENDING_FOR:
                    await self.store.set_status(r["id"], "late")
                    changed.append((r, Filed("late", r["token"], r, src)))
                log.info("kept tip %s still waiting for market data: %s", r["id"], e)
                continue
            if price is None:
                await self.store.delete_receipt(r["id"])
                changed.append((r, Filed("no_price", res.address, None, src)))
                continue
            try:
                await self.store.complete_receipt(r["id"], token=res.address, pool=price.pool, price_then=price.price,
                                                  then_at=price.at, basis=price.basis)
            except sqlite3.IntegrityError:
                # It was a pool's address, and the same tip of that token is already on file.
                await self.store.delete_receipt(r["id"])
                continue
            row = await self._finish(await self.store.receipt(r["id"]), src)
            await self._prefetch(res.address, res.quote)
            self.late_tries.pop(r["id"], None)
            changed.append((r, Filed("receipt", res.address, row, src)))
        return changed

    # ---------- the automatic source ----------

    async def trending_due(self) -> bool:
        src = await self.store.source(EXAMPLE, *TRENDING)
        last = await self.store.last_auto_tip(src["id"])
        return last is None or now() - last >= TRENDING_EVERY

    async def trending_tip(self) -> Filed | None:
        """No. 7: the first trending pool whose token isn't SOL, USDC or USDT and wasn't picked in the last
        seven days becomes a tip from "Trending on Solana" in the example ledger, at the time of this run."""
        src = await self.store.source(EXAMPLE, *TRENDING)
        try:
            answer = await self.market.cg.trending()
        except ApiError as e:
            raise DataUnavailable(str(e)) from e
        recent = await self.store.recent_tokens_of_source(src["id"], now() - TRENDING_REPEAT_AFTER)
        at = now()
        for pool in answer.get("data") or []:
            token = pool["relationships"]["base_token"]["data"]["id"].removeprefix("solana_")
            if token in NOT_TIPS or token in recent:
                continue
            filed = await self.file(Tip(EXAMPLE, *TRENDING, tipped_at=at, via="auto"), token, keep_pending=False)
            if filed.kind in ("receipt", "on_file"):
                return filed
            log.info("trending pick %s skipped: %s", token, filed.kind)
        log.warning("no usable token in the trending list")
        return None
