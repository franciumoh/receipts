"""What the mini app gets: a ledger, a source, a receipt. Same fields, names and types as
webapp/js/sample-data.js. The bot reads its numbers from here too."""
from . import formulas as F
from .db import EXAMPLE, Store, now, user_ledger
from .market import Market

ME = {"id": "me", "kind": "user", "title": "My tips"}
LIVE_EXAMPLE = {"id": EXAMPLE, "kind": "user", "title": "Live example"}
LIST_AGE = 600                 # prices in lists may be up to ten minutes old
RECEIPT_AGE = 60


class NotFound(Exception):
    """No such ledger, source or receipt, or not this person's."""


class Views:
    def __init__(self, store: Store, market: Market, sealing: bool = False, wallet_available: bool = False):
        self.store = store
        self.market = market
        self.sealing = sealing          # SOLANA_SEAL_SECRET is set
        self.wallet_available = wallet_available

    async def scored(self, receipts: list[dict], max_age: int = LIST_AGE) -> list[dict]:
        """Receipt rows with their outcome today: state, stake, change, sell state, quote."""
        quotes = await self.market.quotes([r["token"] for r in receipts], max_age)
        as_of = now()
        out = []
        for r in receipts:
            q = quotes[r["token"]]
            sell = F.sell_block(q)
            st = F.stake(float(r["price_then"]), float(q["price_usd"]), sell, r["basis"], r["tipped_at"], as_of)
            out.append(dict(r, **st, sell=sell, quote=q))
        return out

    async def score(self, source_id: str) -> dict:
        """A source's tips so far: {tips, staked_usd, value_usd}."""
        rows = await self.scored(await self.store.receipts_of_source(source_id))
        return {"tips": len(rows), "staked_usd": F.STAKE_USD * len(rows),
                "value_usd": round(sum(r["stake"]["value_usd"] for r in rows), 2)}

    async def others(self, source_id: str, receipt_id: str) -> dict:
        """The source's tips on file besides receipt_id that have an outcome already, so not the ones still tracking
        from today's price: {tips, up, average_usd}. up: worth more than the $100 put in."""
        rows = [r for r in await self.scored(await self.store.receipts_of_source(source_id))
                if r["id"] != receipt_id and r["state"] != "new"]
        values = [r["stake"]["value_usd"] for r in rows]
        return {"tips": len(values), "up": sum(1 for v in values if v > F.STAKE_USD),
                "average_usd": round(sum(values) / len(values), 2) if values else 0.0}

    # ---------- GET /api/ledger ----------

    async def ledger(self, user_id: int, scope: str) -> dict:
        if scope == "me":
            ledger_id, head = user_ledger(user_id), ME
        elif scope == EXAMPLE:
            ledger_id, head = EXAMPLE, LIVE_EXAMPLE
        elif scope.startswith("c_"):
            led = await self.store.ledger_by_link(scope[2:])
            if not led:
                raise NotFound(scope)
            await self.store.note_view(led["id"], user_id)
            ledger_id, head = led["id"], {"id": scope, "kind": "chat", "title": led["title"]}
        else:
            raise NotFound(scope)
        rows = await self.scored(await self.store.receipts_of_ledger(ledger_id))
        sources = {s["id"]: s for s in await self.store.sources_of_ledger(ledger_id)}
        by_source: dict[str, list] = {}
        for r in rows:
            by_source.setdefault(r["source_id"], []).append(r)
        body = F.ledger_body([F.source_summary(sources[sid], rs) for sid, rs in by_source.items()])
        chats = [{"id": "c_" + c["link_token"], "kind": "chat", "title": c["title"]} for c in await self.store.viewed_chats(user_id)]
        return {"scope": head, "scopes": [ME] + chats, "as_of": now(), "stake_usd": F.STAKE_USD, "totals": body["totals"],
                "wallet": None, "wallet_available": self.wallet_available, "sources": body["sources"]}

    # ---------- GET /api/sources/{id} ----------

    async def source(self, source_id: str) -> dict:
        src = await self.store.source_by_id(source_id)
        rows = await self.scored(await self.store.receipts_of_source(source_id)) if src else []
        if not rows:
            raise NotFound(source_id)
        led = await self.store.ledger(src["ledger_id"])
        cards = await self.market.cards({r["token"]: r["quote"] for r in rows})
        rows.sort(key=lambda r: -r["tipped_at"])
        return {
            "source": F.source_summary(src, rows), "as_of": now(),
            "scope_kind": "chat" if led and led["kind"] == "chat" else "user",
            "receipts": [{"id": r["id"], "no": r["no"], "token": cards[r["token"]], "tipped_at": r["tipped_at"],
                          "value_usd": r["stake"]["value_usd"], "change_pct": r["change_pct"], "state": r["state"],
                          "sell": r["sell"]["state"]} for r in rows],
        }

    # ---------- GET /api/receipts/{id} ----------

    async def receipt(self, receipt_id: str) -> dict:
        r = await self.store.receipt(receipt_id)
        if not r or r["status"] != "ok":
            raise NotFound(receipt_id)
        src = await self.store.source_by_id(r["source_id"])
        self.market.opened(r["token"])
        row = (await self.scored([r], RECEIPT_AGE))[0]
        q = row["quote"]
        card, facts = await self.market.facts(r["token"], q)
        price_then, price_now = float(r["price_then"]), float(q["price_usd"])
        as_of = now()
        drawn = {"series": [], "peak": None} if row["state"] == "new" else await self.market.chart(r, q, price_then, price_now, as_of)
        return {
            "id": r["id"], "no": r["no"],
            "source": {"id": src["id"], "kind": src["kind"], "title": src["title"]},
            "via": r["via"], "tipped_at": r["tipped_at"], "added_at": r["added_at"],
            "token": card,
            "then": {"price_usd": price_then, "at": r["then_at"], "basis": r["basis"]},
            "now": {"price_usd": price_now, "at": q["at"]},
            "change_pct": row["change_pct"], "stake": row["stake"], "state": row["state"],
            "peak": drawn["peak"], "series": drawn["series"],
            "sell": row["sell"], "facts": facts,
            "seal": await self.seal(r),
            "wallet": None,
        }

    async def seal(self, r: dict) -> dict:
        """off: never queued, or queued once but sealing has been switched off since; the receipt page then
        leaves out its Proof block. pending and failed both show "Sealing on Solana…"."""
        s = await self.store.seal_of(r["id"])
        if s and s["status"] == "sealed":
            return {"state": "sealed", "cluster": s["cluster"], "at": s["sealed_at"], "hash": r["seal_hash"], "signature": s["signature"]}
        if not s or not self.sealing:
            return {"state": "off", "hash": r["seal_hash"]}
        return {"state": "failed" if s["status"] == "failed" else "pending", "cluster": s["cluster"], "hash": r["seal_hash"]}
