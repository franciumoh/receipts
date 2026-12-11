"""Stand-ins for the outside world, answering from captured responses: the public GeckoTerminal API
(same answers as Coingecko's onchain endpoints), the Solana RPC nodes and the Telegram Bot API."""
import base64
import copy
import datetime as dt
import json
import re
from urllib.parse import parse_qs

import httpx
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerGuestQuery, GetMe, SendMessage
from aiogram.types import BotFullInfo, Chat, Message, SentGuestMessage
from solders.transaction import VersionedTransaction

from receipts.seal import MEMO_PROGRAM
from tests.helpers import TIPS, raw

SYMS = sorted({t["token"] for t in TIPS["tips"]} | {TIPS["fresh"]["token"]})
MINT = {s: raw(f"token.{s}")["data"]["attributes"]["address"] for s in SYMS}
SYM_OF = {m: s for s, m in MINT.items()}
POOL = {s: raw(f"token.{s}")["included"][0]["attributes"]["address"] for s in SYMS}
SYM_OF_POOL = {p: s for s, p in POOL.items()}
WALLET = "7VqapKveFwLGkup5hycheaLLkmkrfS83yLp5r8L4A7ET"
UNTRADED = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"   # a mint account with no pools anywhere
NOT_FOUND = raw("gt.token-data.404-not-found", samples=True)
GT = "/api/v2/networks/solana"


def answer(status: int, body) -> httpx.Response:
    return httpx.Response(status, json=body)


class FakeMarket:
    def __init__(self):
        self.calls: list[str] = []          # GeckoTerminal paths, as requested
        self.rpc_calls: list[str] = []
        self.down = False                   # every request fails at the network level
        self.queue: list[tuple[str, httpx.Response]] = []   # (part of the URL, answer): served once, before normal answers
        self.launched_at: dict[str, int] = {}    # pool -> first trade; candles before it are not served
        self.more_pools: dict[str, str] = {}     # another pool -> symbol whose captured candles it serves
        self.devnet = FakeDevnet()

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("network is down", request=request)
        if request.url.host == "api.mainnet-beta.solana.com":
            return self.rpc(request)
        if request.url.host == "api.devnet.solana.com":
            return self.devnet.handle(request)
        path = request.url.path
        full = path + ("?" + request.url.query.decode() if request.url.query else "")
        self.calls.append(full)
        for i, (part, response) in enumerate(self.queue):
            if part in full:
                return self.queue.pop(i)[1]
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        assert path.startswith(GT), path
        p = path[len(GT):]
        if m := re.fullmatch(r"/tokens/multi/([^/]+)", p):
            found = [raw(f"token.{SYM_OF[a]}") for a in m.group(1).split(",") if a in SYM_OF]
            included = {i["id"]: i for f in found for i in f.get("included", [])}
            return answer(200, {"data": [f["data"] for f in found], "included": list(included.values())})
        if m := re.fullmatch(r"/tokens/([^/]+)", p):
            sym = SYM_OF.get(m.group(1))
            return answer(200, raw(f"token.{sym}")) if sym else answer(404, NOT_FOUND)
        if m := re.fullmatch(r"/tokens/([^/]+)/info", p):
            sym = SYM_OF.get(m.group(1))
            return answer(200, raw(f"info.{sym}")) if sym else answer(404, NOT_FOUND)
        if m := re.fullmatch(r"/tokens/([^/]+)/pools", p):
            sym = SYM_OF.get(m.group(1))
            return answer(200, raw(f"pools.{sym}")) if sym else answer(404, NOT_FOUND)
        if m := re.fullmatch(r"/pools/([^/]+)", p):
            if m.group(1) == POOL["JIMMY"]:
                return answer(200, raw("gt.pool.JIMMY-main-pool", samples=True))
            return answer(404, NOT_FOUND)
        if m := re.fullmatch(r"/pools/([^/]+)/ohlcv/(minute|hour)", p):
            sym = SYM_OF_POOL.get(m.group(1)) or self.more_pools.get(m.group(1))
            if not sym:
                return answer(404, NOT_FOUND)
            if "before_timestamp" in q:
                start = self.launched_at.get(m.group(1), 0)
                listed = raw(f"then.{sym}")["data"]["attributes"]["ohlcv_list"]
                got = sorted((c for c in listed if start <= c[0] <= int(q["before_timestamp"])), reverse=True)[: int(q["limit"])]
                return answer(200, {"data": {"attributes": {"ohlcv_list": got}}})
            return answer(200, raw(f"since.{sym}"))
        if p == "/trending_pools":
            return answer(200, raw("gt.trending-pools.solana.24h", samples=True))
        raise AssertionError(f"unexpected request {path}")

    def rpc(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["method"] == "getAccountInfo"
        address = body["params"][0]
        self.rpc_calls.append(address)
        if address == WALLET:
            value = {"data": ["", "base64"], "executable": False, "lamports": 5000000, "owner": "11111111111111111111111111111111", "space": 0}
        elif address == UNTRADED:
            value = raw("chain.JIMMY")["result"]["value"]
        elif address in SYM_OF:
            value = raw(f"chain.{SYM_OF[address]}")["result"]["value"]
        else:
            value = None
        return answer(200, {"jsonrpc": "2.0", "result": {"context": {"slot": 1}, "value": value}, "id": 1})


def devnet(name: str) -> dict:
    return raw(f"devnet.{name}", samples=True)


class FakeDevnet:
    """The public devnet node, answering in the shapes captured from it on 11.12.2026. A sent transaction is
    decoded and checked like the node would, then reported confirmed and, on the next look, finalized."""

    def __init__(self):
        self.calls: list[str] = []
        self.lamports = 10**9
        self.memos: dict[str, str] = {}          # signature -> memo, for every transaction that went through
        self.statuses: dict[str, list[str]] = {}
        self.refuse_sends = 0                   # this many sends get the captured simulation failure

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        method, params = body["method"], body["params"]
        self.calls.append(method)
        if method == "getBalance":
            return answer(200, dict(devnet("getBalance.empty"), result={"context": {"slot": 1}, "value": self.lamports}))
        if method == "requestAirdrop":
            return answer(410, devnet("requestAirdrop.410-faucet-closed"))
        if method == "getLatestBlockhash":
            return answer(200, devnet("getLatestBlockhash"))
        if method == "sendTransaction":
            return self.send(params)
        if method == "getSignatureStatuses":
            [signature] = params[0]
            assert params[1] == {"searchTransactionHistory": True}
            steps = self.statuses.get(signature)
            value = None
            if steps:
                step = steps.pop(0) if len(steps) > 1 else steps[0]
                value = dict(devnet("getSignatureStatuses.finalized")["result"]["value"][0], confirmationStatus=step,
                             confirmations=None if step == "finalized" else 3)
            return answer(200, {"jsonrpc": "2.0", "result": {"context": {"slot": 1}, "value": [value]}, "id": 1})
        if method == "getTransaction":
            assert params[1] == {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1, "commitment": "finalized"}
            if params[0] not in self.memos:
                return answer(200, {"jsonrpc": "2.0", "result": None, "id": 1})
            tx = copy.deepcopy(devnet("getTransaction.memo"))
            tx["result"]["transaction"]["signatures"] = [params[0]]
            tx["result"]["transaction"]["message"]["instructions"][0]["parsed"] = self.memos[params[0]]
            return answer(200, tx)
        raise AssertionError(f"unexpected devnet call {method}")

    def send(self, params) -> httpx.Response:
        assert params[1] == {"encoding": "base64"}
        if self.refuse_sends:
            self.refuse_sends -= 1
            return answer(200, devnet("sendTransaction.unfunded"))
        tx = VersionedTransaction.from_bytes(base64.b64decode(params[0]))
        assert all(tx.verify_with_results())
        [ix] = tx.message.instructions
        keys = tx.message.account_keys
        assert str(keys[ix.program_id_index]) == MEMO_PROGRAM and list(ix.accounts) == [0]
        assert str(tx.message.recent_blockhash) == devnet("getLatestBlockhash")["result"]["value"]["blockhash"]
        signature = str(tx.signatures[0])
        self.memos[signature] = bytes(ix.data).decode()
        self.statuses[signature] = ["confirmed", "finalized"]
        return answer(200, {"jsonrpc": "2.0", "result": signature, "id": 1})


class FakeTelegram(BaseSession):
    """Records every Bot API call instead of sending it."""

    def __init__(self):
        super().__init__()
        self.calls = []
        self.errors = {}          # method class -> the exception the Bot API answers it with

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if type(method) in self.errors:
            raise self.errors[type(method)]
        if isinstance(method, SendMessage):
            return Message(message_id=len(self.calls), date=dt.datetime.now(dt.timezone.utc),
                           chat=Chat(id=method.chat_id, type="private"), text=method.text)
        if isinstance(method, GetMe):         # aiogram 3.34 reads getMe as BotFullInfo
            return BotFullInfo(id=123456789, is_bot=True, first_name="Receipts", username="TipReceiptsBot", can_join_groups=True,
                               can_read_all_group_messages=False, supports_guest_queries=True, supports_inline_queries=False,
                               needs_inline_query_location=False, can_connect_to_business=False, has_main_web_app=True,
                               has_topics_enabled=False, allows_users_to_create_topics=False, has_topic_sidebar=False,
                               can_manage_bots=False, supports_join_request_queries=False)
        if isinstance(method, AnswerGuestQuery):
            return SentGuestMessage(inline_message_id="AQAAAGuest")
        return True

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        raise AssertionError("no downloads in tests")
        yield b""

    async def close(self):
        return None

    def sent(self) -> list[SendMessage]:
        return [c for c in self.calls if isinstance(c, SendMessage)]

    def texts(self) -> list[str]:
        return [c.text for c in self.sent()]
