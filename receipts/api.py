"""The six calls the mini app makes (webapp/js/api.js). Every request carries "Authorization: tma <initData>".

Errors come back as {"error": {"code": ..., "input": ...}} with codes the app knows:
no_address, not_solana, no_pool, wallet_not_token, bad_wallet, not_found, unavailable."""
import logging

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import seal
from .db import now, user_ledger
from .market import DataUnavailable
from .pipeline import Tip
from .solana_rpc import RpcError
from .tg_auth import AuthError, check_init_data
from .tokens import find_tokens
from .views import NotFound

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


class Failure(Exception):
    def __init__(self, status: int, code: str, input: str | None = None):
        super().__init__(code)
        self.status, self.code, self.input = status, code, input


def failure_response(status: int, code: str, input: str | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "input": input}}, status_code=status, headers={"cache-control": "no-store"})


def install_error_handlers(app) -> None:
    @app.exception_handler(Failure)
    async def _failure(_request: Request, e: Failure):
        return failure_response(e.status, e.code, e.input)

    @app.exception_handler(NotFound)
    async def _not_found(_request: Request, e: NotFound):
        return failure_response(404, "not_found")

    @app.exception_handler(DataUnavailable)
    async def _unavailable(request: Request, e: DataUnavailable):
        log.warning("%s %s: market data unavailable: %s", request.method, request.url.path, e)
        return failure_response(503, "unavailable")

    @app.exception_handler(Exception)
    async def _crash(request: Request, e: Exception):
        log.error("%s %s failed", request.method, request.url.path, exc_info=e)
        return failure_response(500, "unavailable")


def ctx_of(request: Request):
    return request.app.state.ctx


async def user(request: Request, authorization: str = Header(default="")) -> dict:
    """The Telegram user behind a request, from initData signed by Telegram for this bot."""
    ctx = ctx_of(request)
    if not authorization.startswith("tma "):
        raise Failure(401, "unauthorized")
    try:
        data = check_init_data(authorization[4:], ctx.settings.bot_token)
    except AuthError as e:
        log.info("rejected initData: %s", e)
        raise Failure(401, "unauthorized") from e
    who = data.get("user")
    if not isinstance(who, dict) or not isinstance(who.get("id"), int):
        raise Failure(401, "unauthorized")
    await ctx.store.touch_user(who["id"], who.get("first_name"))
    return who


@router.get("/ledger")
async def get_ledger(request: Request, scope: str = "me", who: dict = Depends(user)):
    return await ctx_of(request).views.ledger(who["id"], scope)


@router.get("/sources/{source_id}")
async def get_source(request: Request, source_id: str, who: dict = Depends(user)):
    return await ctx_of(request).views.source(source_id)


@router.get("/receipts/{receipt_id}")
async def get_receipt(request: Request, receipt_id: str, who: dict = Depends(user)):
    return await ctx_of(request).views.receipt(receipt_id)


class TipIn(BaseModel):
    text: str = Field(max_length=4096)


@router.post("/tips")
async def post_tip(request: Request, body: TipIn, who: dict = Depends(user)):
    """An address or link pasted in "Add a tip": a receipt in the person's own ledger, from "My own picks", from now."""
    ctx = ctx_of(request)
    text = body.text.strip()
    found = find_tokens(text)
    if not found.tokens:
        raise Failure(400, "not_solana" if found.other_network else "no_address", text[:120])
    address = found.tokens[0]
    tip = Tip(user_ledger(who["id"]), "self", "self", "My own picks", now(), "paste", who["id"])
    filed = await ctx.pipeline.file(tip, address, keep_pending=False)
    if filed.kind in ("receipt", "on_file"):
        return {"receipt_id": filed.receipt["id"]}
    code = {"wallet": "wallet_not_token", "no_pool": "no_pool", "not_found": "no_address"}.get(filed.kind, "unavailable")
    raise Failure(400 if code != "unavailable" else 503, code, filed.address)


@router.put("/wallet")
async def put_wallet(request: Request, who: dict = Depends(user)):
    # Wallet results need the Analyst plan's Wallet PnL endpoint; until it's on, the app hides the wallet row.
    raise Failure(503, "unavailable")


@router.delete("/wallet")
async def delete_wallet(request: Request, who: dict = Depends(user)):
    raise Failure(503, "unavailable")


@router.get("/receipts/{receipt_id}/seal-check")
async def seal_check(request: Request, receipt_id: str, who: dict = Depends(user)):
    """Reads the seal back from the network it was written to and compares it with the receipt as it is now."""
    ctx = ctx_of(request)
    r = await ctx.store.receipt(receipt_id)
    s = await ctx.store.seal_of(receipt_id)
    if not r or r["status"] != "ok" or not s or s["status"] != "sealed":
        raise Failure(404, "not_found")
    try:
        return {"ok": await seal.check(ctx.chain(s["cluster"]), r, s)}
    except RpcError as e:
        log.warning("seal check of %s: %s", receipt_id, e)
        raise Failure(503, "unavailable")
