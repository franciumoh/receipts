"""Reading Solana directly over JSON-RPC: who can mint or freeze a token, is an address a wallet."""
import asyncio
import time

import httpx

from .coingecko import RateLimiter
from .db import now

TTL_ACCOUNT = 600
SYSTEM_PROGRAM = "11111111111111111111111111111111"


class RpcError(Exception):
    """The node didn't give a usable answer."""


class SolanaRpc:
    def __init__(self, url: str, http: httpx.AsyncClient, clock=time.monotonic, sleep=asyncio.sleep):
        self.url = url
        self.http = http
        self.clock = clock
        self.limiter = RateLimiter(60, clock, sleep)   # the public node throttles; keep well under it
        self.cache: dict = {}

    async def call(self, method: str, params: list):
        await self.limiter.wait()
        try:
            r = await self.http.post(self.url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        except httpx.HTTPError as e:
            raise RpcError(f"{method}: {type(e).__name__}") from e
        if r.status_code != 200:
            try:
                detail = " " + r.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                detail = ""
            raise RpcError(f"{method}: HTTP {r.status_code}{detail}")
        try:
            body = r.json()
        except ValueError as e:
            raise RpcError(f"{method}: unreadable answer") from e
        if "error" in body:
            raise RpcError(f"{method}: {body['error']}")
        return body.get("result")

    async def account(self, address: str) -> tuple[dict | None, int]:
        """getAccountInfo (jsonParsed, finalized): result.value, None for an empty account, and when it was read."""
        hit = self.cache.get(address)
        if hit and hit[0] > self.clock():
            return hit[1], hit[2]
        result = await self.call("getAccountInfo", [address, {"encoding": "jsonParsed", "commitment": "finalized"}])
        value = (result or {}).get("value")
        read_at = now()
        self.cache[address] = (self.clock() + TTL_ACCOUNT, value, read_at)
        return value, read_at


def account_kind(value: dict | None) -> str:
    """wallet, mint or other. An empty account reads as other: nothing tells it from a typo."""
    if not value:
        return "other"
    if value.get("owner") == SYSTEM_PROGRAM:
        return "wallet"
    data = value.get("data")
    if isinstance(data, dict) and (data.get("parsed") or {}).get("type") == "mint":
        return "mint"
    return "other"
