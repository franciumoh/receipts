"""SQLite storage, one file in WAL mode. Prices are kept as the strings they came in.

Message texts are never stored: from a message Receipts keeps only the token, the source and the time.
"""
import json
import os
import secrets
import string
import time

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, first_name TEXT, wallet TEXT, wallet_at INTEGER, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ledgers(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, link_token TEXT UNIQUE, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ledger_views(
  ledger_id TEXT NOT NULL, user_id INTEGER NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(ledger_id, user_id));
CREATE TABLE IF NOT EXISTS sources(
  id TEXT PRIMARY KEY, ledger_id TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL, title TEXT NOT NULL, username TEXT,
  UNIQUE(ledger_id, key));
CREATE TABLE IF NOT EXISTS tokens(
  address TEXT PRIMARY KEY, symbol TEXT, name TEXT, image TEXT, nsfw INTEGER NOT NULL DEFAULT 0,
  info_json TEXT, info_at INTEGER, chain_json TEXT, chain_at INTEGER, first_seen_at INTEGER);
CREATE TABLE IF NOT EXISTS quotes(
  token TEXT PRIMARY KEY, price_usd TEXT NOT NULL, other_side_usd TEXT NOT NULL, pool TEXT NOT NULL, pool_name TEXT,
  dex TEXT, h24_json TEXT NOT NULL, launchpad_json TEXT, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS receipts(
  id TEXT PRIMARY KEY, ledger_id TEXT NOT NULL, no INTEGER NOT NULL, source_id TEXT NOT NULL, token TEXT NOT NULL,
  via TEXT NOT NULL, tipped_at INTEGER NOT NULL, added_at INTEGER NOT NULL, added_by INTEGER,
  pool TEXT, price_then TEXT, then_at INTEGER, basis TEXT, status TEXT NOT NULL, seal_hash TEXT,
  UNIQUE(ledger_id, source_id, token, tipped_at));
CREATE INDEX IF NOT EXISTS receipts_by_source ON receipts(source_id, tipped_at);
CREATE INDEX IF NOT EXISTS receipts_by_status ON receipts(status);
CREATE TABLE IF NOT EXISTS candles(
  pool TEXT NOT NULL, frame TEXT NOT NULL, ts INTEGER NOT NULL,
  open REAL, high REAL, low REAL, close REAL, volume REAL, PRIMARY KEY(pool, frame, ts));
CREATE TABLE IF NOT EXISTS seals(
  receipt_id TEXT PRIMARY KEY, memo TEXT NOT NULL, signature TEXT, slot INTEGER, cluster TEXT NOT NULL,
  status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, sent_at INTEGER, sealed_at INTEGER);
CREATE TABLE IF NOT EXISTS wallet_stats(
  user_id INTEGER NOT NULL, token TEXT NOT NULL, buy_usd REAL, back_usd REAL, at INTEGER NOT NULL, PRIMARY KEY(user_id, token));
CREATE TABLE IF NOT EXISTS api_log(at INTEGER NOT NULL, path TEXT NOT NULL, status INTEGER NOT NULL, ms INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS api_log_at ON api_log(at);
"""

ALPHABET = string.ascii_letters + string.digits
EXAMPLE = "example"


def new_id(prefix: str, n: int = 14) -> str:
    return prefix + "".join(secrets.choice(ALPHABET) for _ in range(n))


def user_ledger(user_id: int) -> str:
    return f"u:{user_id}"


_clock = time.time


def now() -> int:
    """Wall-clock seconds. Every part of the app reads the time here, so tests can set it."""
    return int(_clock())


class Store:
    def __init__(self, conn: aiosqlite.Connection):
        self.conn = conn

    @classmethod
    async def open(cls, path: str) -> "Store":
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        conn = await aiosqlite.connect(path, isolation_level=None)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.executescript(SCHEMA)
        store = cls(conn)
        await store.ensure_ledger(EXAMPLE, "example", "Live example")
        return store

    async def close(self) -> None:
        await self.conn.close()

    async def all(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in await self.conn.execute_fetchall(sql, args)]

    async def one(self, sql: str, *args) -> dict | None:
        rows = await self.all(sql, *args)
        return rows[0] if rows else None

    async def run(self, sql: str, *args) -> int:
        cur = await self.conn.execute(sql, args)
        return cur.rowcount

    # ---------- people, ledgers, sources ----------

    async def touch_user(self, user_id: int, first_name: str | None) -> None:
        await self.run("INSERT INTO users(id, first_name, created_at) VALUES(?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET first_name=excluded.first_name", user_id, first_name, now())
        await self.ensure_ledger(user_ledger(user_id), "user", "My tips")

    async def ensure_ledger(self, ledger_id: str, kind: str, title: str, link_token: str | None = None) -> None:
        await self.run("INSERT INTO ledgers(id, kind, title, link_token, created_at) VALUES(?,?,?,?,?) "
                       "ON CONFLICT(id) DO NOTHING", ledger_id, kind, title, link_token, now())

    async def ledger(self, ledger_id: str) -> dict | None:
        return await self.one("SELECT * FROM ledgers WHERE id=?", ledger_id)

    async def chat_ledger(self, chat_id: int, title: str) -> dict:
        """A chat's ledger, made on first use together with the token its board link carries. The title follows renames."""
        await self.run("INSERT INTO ledgers(id, kind, title, link_token, created_at) VALUES(?,?,?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET title=excluded.title", f"c:{chat_id}", "chat", title, new_id(""), now())
        return await self.ledger(f"c:{chat_id}")

    async def ledger_by_link(self, link_token: str) -> dict | None:
        return await self.one("SELECT * FROM ledgers WHERE link_token=?", link_token)

    async def note_view(self, ledger_id: str, user_id: int) -> None:
        await self.run("INSERT INTO ledger_views(ledger_id, user_id, at) VALUES(?,?,?) "
                       "ON CONFLICT(ledger_id, user_id) DO UPDATE SET at=excluded.at", ledger_id, user_id, now())

    async def viewed_chats(self, user_id: int) -> list[dict]:
        return await self.all("SELECT l.* FROM ledger_views v JOIN ledgers l ON l.id=v.ledger_id "
                              "WHERE v.user_id=? AND l.kind='chat' ORDER BY v.at DESC", user_id)

    async def source(self, ledger_id: str, kind: str, key: str, title: str, username: str | None = None) -> dict:
        """The source with this key in this ledger, created on first sight; its name follows renames."""
        await self.run("INSERT INTO sources(id, ledger_id, kind, key, title, username) VALUES(?,?,?,?,?,?) "
                       "ON CONFLICT(ledger_id, key) DO UPDATE SET title=excluded.title, username=excluded.username",
                       new_id("s_"), ledger_id, kind, key, title, username)
        return await self.one("SELECT * FROM sources WHERE ledger_id=? AND key=?", ledger_id, key)

    async def source_by_id(self, source_id: str) -> dict | None:
        return await self.one("SELECT * FROM sources WHERE id=?", source_id)

    # ---------- receipts ----------

    async def find_receipt(self, ledger_id: str, source_id: str, token: str, tipped_at: int) -> dict | None:
        return await self.one("SELECT * FROM receipts WHERE ledger_id=? AND source_id=? AND token=? AND tipped_at=?",
                              ledger_id, source_id, token, tipped_at)

    async def add_receipt(self, *, ledger_id: str, source_id: str, token: str, via: str, tipped_at: int, added_by: int | None,
                          pool: str | None, price_then: str | None, then_at: int | None, basis: str | None, status: str,
                          receipt_id: str | None = None) -> dict | None:
        """Files the receipt under the next number of its ledger. None if the same tip is already on file.
        One statement, so two identical tips arriving together can't both get in or share a number."""
        rows = await self.all(
            "INSERT INTO receipts(id, ledger_id, no, source_id, token, via, tipped_at, added_at, added_by, pool, price_then, then_at, basis, status) "
            "SELECT ?, ?, COALESCE(MAX(no), 0) + 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? FROM receipts WHERE ledger_id=? "
            "ON CONFLICT(ledger_id, source_id, token, tipped_at) DO NOTHING RETURNING *",
            receipt_id or new_id("r_"), ledger_id, source_id, token, via, tipped_at, now(), added_by, pool, price_then, then_at, basis,
            status, ledger_id)
        return rows[0] if rows else None

    async def named_lately(self, ledger_id: str, address: str, since: int) -> bool:
        """Whether a tip of this token (or of this pool) was filed in the ledger since then."""
        return await self.one("SELECT id FROM receipts WHERE ledger_id=? AND (token=? OR pool=?) AND added_at>=? LIMIT 1",
                              ledger_id, address, address, since) is not None

    async def complete_receipt(self, receipt_id: str, *, token: str, pool: str, price_then: str, then_at: int, basis: str) -> None:
        await self.run("UPDATE receipts SET token=?, pool=?, price_then=?, then_at=?, basis=?, status='ok' WHERE id=?",
                       token, pool, price_then, then_at, basis, receipt_id)

    async def set_status(self, receipt_id: str, status: str) -> None:
        await self.run("UPDATE receipts SET status=? WHERE id=?", status, receipt_id)

    async def set_seal_hash(self, receipt_id: str, seal_hash: str) -> None:
        await self.run("UPDATE receipts SET seal_hash=? WHERE id=?", seal_hash, receipt_id)

    async def delete_receipt(self, receipt_id: str) -> None:
        await self.run("DELETE FROM seals WHERE receipt_id=?", receipt_id)
        await self.run("DELETE FROM receipts WHERE id=?", receipt_id)

    # ---------- seals (status: pending, sent, sealed, failed) ----------

    async def queue_seal(self, receipt_id: str, memo: str, cluster: str) -> None:
        await self.run("INSERT INTO seals(receipt_id, memo, cluster, status) VALUES (?, ?, ?, 'pending') ON CONFLICT DO NOTHING",
                       receipt_id, memo, cluster)

    async def seal_of(self, receipt_id: str) -> dict | None:
        return await self.one("SELECT * FROM seals WHERE receipt_id=?", receipt_id)

    async def seals_due(self, limit: int) -> list[dict]:
        return await self.all("SELECT * FROM seals WHERE status IN ('pending', 'sent') ORDER BY rowid LIMIT ?", limit)

    async def seal_sent(self, receipt_id: str, signature: str, at: int) -> None:
        await self.run("UPDATE seals SET status='sent', signature=?, sent_at=? WHERE receipt_id=?", signature, at, receipt_id)

    async def seal_done(self, receipt_id: str, slot: int, at: int) -> None:
        await self.run("UPDATE seals SET status='sealed', slot=?, sealed_at=? WHERE receipt_id=?", slot, at, receipt_id)

    async def seal_failed(self, receipt_id: str, attempts: int, given_up: bool) -> None:
        await self.run("UPDATE seals SET status=?, attempts=?, signature=NULL, sent_at=NULL WHERE receipt_id=?",
                       "failed" if given_up else "pending", attempts, receipt_id)

    async def receipt(self, receipt_id: str) -> dict | None:
        return await self.one("SELECT * FROM receipts WHERE id=?", receipt_id)

    async def receipts_of_ledger(self, ledger_id: str) -> list[dict]:
        return await self.all("SELECT * FROM receipts WHERE ledger_id=? AND status='ok' ORDER BY tipped_at", ledger_id)

    async def receipts_of_source(self, source_id: str) -> list[dict]:
        return await self.all("SELECT * FROM receipts WHERE source_id=? AND status='ok' ORDER BY tipped_at", source_id)

    async def sources_of_ledger(self, ledger_id: str) -> list[dict]:
        return await self.all("SELECT * FROM sources WHERE ledger_id=?", ledger_id)

    async def pending(self) -> list[dict]:
        return await self.all("SELECT * FROM receipts WHERE status='pending' ORDER BY added_at")

    async def count_receipts(self, ledger_id: str) -> int:
        row = await self.one("SELECT COUNT(*) AS n FROM receipts WHERE ledger_id=?", ledger_id)
        return row["n"]

    async def forget_user(self, user_id: int) -> int:
        """Deletes a person's own receipts, sources and wallet. Chat ledgers stay: they belong to the chat."""
        ledger_id = user_ledger(user_id)
        await self.run("DELETE FROM seals WHERE receipt_id IN (SELECT id FROM receipts WHERE ledger_id=?)", ledger_id)
        n = await self.run("DELETE FROM receipts WHERE ledger_id=?", ledger_id)
        await self.run("DELETE FROM sources WHERE ledger_id=?", ledger_id)
        await self.run("DELETE FROM wallet_stats WHERE user_id=?", user_id)
        await self.run("UPDATE users SET wallet=NULL, wallet_at=NULL WHERE id=?", user_id)
        return n

    async def last_auto_tip(self, source_id: str) -> int | None:
        row = await self.one("SELECT MAX(tipped_at) AS t FROM receipts WHERE source_id=?", source_id)
        return row["t"]

    async def recent_tokens_of_source(self, source_id: str, since: int) -> set[str]:
        rows = await self.all("SELECT token FROM receipts WHERE source_id=? AND tipped_at>=?", source_id, since)
        return {r["token"] for r in rows}

    async def tokens_due(self) -> list[dict]:
        """Tokens of filed receipts with the time of their quote and of their youngest tip."""
        return await self.all("SELECT r.token, MAX(r.tipped_at) AS last_tip, q.at AS quoted_at FROM receipts r "
                              "LEFT JOIN quotes q ON q.token=r.token WHERE r.status='ok' GROUP BY r.token")

    # ---------- market data kept between requests ----------

    async def save_quote(self, q: dict, at: int) -> None:
        await self.run("INSERT INTO quotes(token, price_usd, other_side_usd, pool, pool_name, dex, h24_json, launchpad_json, at) "
                       "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(token) DO UPDATE SET price_usd=excluded.price_usd, "
                       "other_side_usd=excluded.other_side_usd, pool=excluded.pool, pool_name=excluded.pool_name, dex=excluded.dex, "
                       "h24_json=excluded.h24_json, launchpad_json=excluded.launchpad_json, at=excluded.at",
                       q["token"], q["price_usd"], q["other_side_usd"], q["pool"], q["pool_name"], q["dex"],
                       json.dumps(q["h24"]), json.dumps(q["launchpad"]) if q["launchpad"] else None, at)
        await self.run("INSERT INTO tokens(address, symbol, name) VALUES(?,?,?) "
                       "ON CONFLICT(address) DO UPDATE SET symbol=excluded.symbol, name=excluded.name", q["token"], q["symbol"], q["name"])

    async def quotes(self, tokens: list[str]) -> dict[str, dict]:
        if not tokens:
            return {}
        marks = ",".join("?" * len(tokens))
        rows = await self.all(f"SELECT q.*, t.symbol, t.name FROM quotes q JOIN tokens t ON t.address=q.token WHERE q.token IN ({marks})", *tokens)
        out = {}
        for r in rows:
            out[r["token"]] = {
                "token": r["token"], "symbol": r["symbol"], "name": r["name"], "price_usd": r["price_usd"],
                "other_side_usd": r["other_side_usd"], "pool": r["pool"], "pool_name": r["pool_name"], "dex": r["dex"],
                "h24": json.loads(r["h24_json"]), "launchpad": json.loads(r["launchpad_json"]) if r["launchpad_json"] else None,
                "at": r["at"],
            }
        return out

    async def token(self, address: str) -> dict | None:
        return await self.one("SELECT * FROM tokens WHERE address=?", address)

    async def tokens(self, addresses: list[str]) -> dict[str, dict]:
        if not addresses:
            return {}
        marks = ",".join("?" * len(addresses))
        return {r["address"]: r for r in await self.all(f"SELECT * FROM tokens WHERE address IN ({marks})", *addresses)}

    async def save_info(self, address: str, info: dict, at: int) -> None:
        image = (info.get("image") or {}).get("small")
        await self.run("INSERT INTO tokens(address, symbol, name, image, nsfw, info_json, info_at) VALUES(?,?,?,?,?,?,?) "
                       "ON CONFLICT(address) DO UPDATE SET image=excluded.image, nsfw=excluded.nsfw, info_json=excluded.info_json, info_at=excluded.info_at",
                       address, info.get("symbol"), info.get("name"), image, 1 if info.get("is_nsfw") else 0, json.dumps(info), at)

    async def save_chain(self, address: str, value: dict | None, at: int) -> None:
        await self.run("INSERT INTO tokens(address, chain_json, chain_at) VALUES(?,?,?) "
                       "ON CONFLICT(address) DO UPDATE SET chain_json=excluded.chain_json, chain_at=excluded.chain_at",
                       address, json.dumps(value), at)

    async def save_first_seen(self, address: str, at: int) -> None:
        await self.run("INSERT INTO tokens(address, first_seen_at) VALUES(?,?) "
                       "ON CONFLICT(address) DO UPDATE SET first_seen_at=excluded.first_seen_at", address, at)

    async def save_candles(self, pool: str, frame: str, candles: list) -> None:
        await self.conn.executemany(
            "INSERT INTO candles(pool, frame, ts, open, high, low, close, volume) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(pool, frame, ts) DO UPDATE SET open=excluded.open, high=excluded.high, low=excluded.low, "
            "close=excluded.close, volume=excluded.volume",
            [(pool, frame, int(c[0]), c[1], c[2], c[3], c[4], c[5]) for c in candles])

    async def candles(self, pool: str, frame: str, after: int) -> list:
        rows = await self.all("SELECT ts, open, high, low, close, volume FROM candles WHERE pool=? AND frame=? AND ts>? ORDER BY ts",
                              pool, frame, after)
        return [[r["ts"], r["open"], r["high"], r["low"], r["close"], r["volume"]] for r in rows]

    async def log_call(self, path: str, status: int, ms: int) -> None:
        await self.run("INSERT INTO api_log(at, path, status, ms) VALUES(?,?,?,?)", now(), path, status, ms)

    async def calls_since(self, since: int) -> int:
        row = await self.one("SELECT COUNT(*) AS n FROM api_log WHERE at>=?", since)
        return row["n"]
