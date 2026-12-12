"""One process: the mini app's web server, the bot (long polling) and the background jobs share one
event loop, so the pipeline and the caches are shared and nothing has to be locked between processes."""
import asyncio
import json
import logging
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from aiogram import Bot
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .api import install_error_handlers, router as api_router
from .bot import ALLOWED_UPDATES, make_bot, make_dispatcher, set_up_profile, tell
from .coingecko import CoinGecko
from .config import Settings
from .db import Store, now
from .market import DataUnavailable, Market
from .pipeline import Pipeline
from .seal import DEVNET_RPC, Sealer, load_payer
from .solana_rpc import RpcError, SolanaRpc
from .views import Views

log = logging.getLogger(__name__)

WEBAPP = Path(__file__).resolve().parent.parent / "webapp"
DEFAULT_BOT = "TipReceiptsBot"
HOT_FOR = 900


@dataclass
class Ctx:
    settings: Settings
    store: Store
    http: httpx.AsyncClient
    cg: CoinGecko
    rpc: SolanaRpc                 # SOLANA_RPC_URL: token accounts live on mainnet, whatever SOLANA_CLUSTER says
    devnet: SolanaRpc
    market: Market
    pipeline: Pipeline
    views: Views
    sealer: Sealer | None = None
    bot: Bot | None = None
    bot_username: str = DEFAULT_BOT
    group_replies: dict[int, int] = field(default_factory=dict)    # chat id -> when the bot last answered there
    background: set = field(default_factory=set)                   # guest receipts still being made after the answer
    inline_cache: dict = field(default_factory=dict)               # token -> (until, lookup task), for inline answers

    def chain(self, cluster: str) -> SolanaRpc:
        """The node for a cluster that seals go to. Seals on devnet always go to the public devnet node."""
        return self.devnet if cluster == "devnet" else self.rpc


async def build_ctx(settings: Settings, http: httpx.AsyncClient | None = None) -> Ctx:
    store = await Store.open(settings.db_path)
    http = http or httpx.AsyncClient(timeout=httpx.Timeout(15.0), headers={"user-agent": "receipts/0.1"})
    cg = CoinGecko(settings.data_plan, settings.coingecko_api_key, http, on_call=store.log_call)
    rpc = SolanaRpc(settings.solana_rpc_url, http)
    devnet = SolanaRpc(DEVNET_RPC, http)
    market = Market(cg, rpc, store)
    ctx = Ctx(settings=settings, store=store, http=http, cg=cg, rpc=rpc, devnet=devnet, market=market,
              pipeline=Pipeline(store, market, settings.data_plan),
              views=Views(store, market, sealing=False, wallet_available=False))
    if settings.solana_seal_secret:
        ctx.sealer = Sealer(store, ctx.chain(settings.solana_cluster), load_payer(settings.solana_seal_secret), settings.solana_cluster)
        ctx.pipeline.sealer = ctx.sealer
        ctx.views.sealing = True
    return ctx


# ---------- background jobs ----------

async def refresh_prices(ctx: Ctx) -> None:
    """Prices of tokens with receipts: opened in the last 15 minutes every minute, tips younger than
    30 days every 10 minutes, the rest every hour. No. 2 in batches of 30."""
    t = now()
    hot_since = t - HOT_FOR
    due = []
    for row in await ctx.store.tokens_due():
        if ctx.market.hot.get(row["token"], 0) > hot_since:
            limit = 60
        elif t - row["last_tip"] < 30 * 86400:
            limit = 600
        else:
            limit = 3600
        if t - (row["quoted_at"] or 0) >= limit:
            due.append(row["token"])
    if due:
        await ctx.market.refresh(due)


async def retry_kept_tips(ctx: Ctx) -> None:
    for r, filed in await ctx.pipeline.retry_pending():
        log.info("kept tip %s: %s", r["id"], filed.kind)
        if ctx.bot:
            await tell(ctx, ctx.bot, r, filed)


async def trending(ctx: Ctx) -> None:
    if await ctx.pipeline.trending_due():
        filed = await ctx.pipeline.trending_tip()
        if filed:
            log.info("trending pick filed: receipt %s", filed.receipt["id"])


async def seals(ctx: Ctx) -> None:
    await ctx.sealer.run()


async def every(seconds: int, name: str, job, ctx: Ctx) -> None:
    while True:
        try:
            await job(ctx)
        except DataUnavailable as e:
            log.warning("job %s: market data unavailable: %s", name, e)
        except Exception:
            log.exception("job %s failed", name)
        await asyncio.sleep(seconds)


JOBS = [(60, "prices", refresh_prices), (60, "kept tips", retry_kept_tips), (600, "trending", trending)]


# ---------- the app ----------

def create_app(settings: Settings, start_bot: bool = True, run_jobs: bool = True, ctx_factory=build_ctx) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ctx = await ctx_factory(settings)
        app.state.ctx = ctx
        log.info("market data: %s; seals on Solana: %s; wallet results: off",
                 {"keyless": "public GeckoTerminal API, no key"}.get(settings.data_plan, f"Coingecko API, {settings.data_plan} plan"),
                 settings.solana_cluster if ctx.sealer else "off")
        if ctx.sealer:
            try:
                await ctx.sealer.prepare()
            except RpcError as e:
                log.warning("no balance for the seal payer %s yet: %s", ctx.sealer.address, e)
        tasks = []
        dp = None
        if start_bot and settings.bot_token:
            ctx.bot = make_bot(settings.bot_token)
            me = await ctx.bot.get_me()
            ctx.bot_username = me.username
            if not me.has_main_web_app:
                log.warning("the bot has no main mini app: set it in BotFather, or the Open receipt links in chats won't open")
            await set_up_profile(ctx.bot)
            dp = make_dispatcher(ctx)
            tasks.append(asyncio.create_task(dp.start_polling(ctx.bot, allowed_updates=ALLOWED_UPDATES, handle_signals=False,
                                                              close_bot_session=False)))
        elif start_bot:
            log.warning("BOT_TOKEN is not set: the bot is off; the mini app and its API run, but no request can be signed")
        if run_jobs:
            jobs = JOBS + ([(10, "seals", seals)] if ctx.sealer else [])
            tasks += [asyncio.create_task(every(sec, name, job, ctx)) for sec, name, job in jobs]
        try:
            yield
        finally:
            if dp and not tasks[0].done():
                # Cancelling start_polling alone leaves its inner polling task running; stop_polling ends both
                # and lets updates being handled finish. Before polling has begun it refuses, and the cancel below does.
                with suppress(RuntimeError):
                    await dp.stop_polling()
            for t in tasks:
                t.cancel()
            for t, result in zip(tasks, await asyncio.gather(*tasks, return_exceptions=True)):
                if isinstance(result, Exception) and not isinstance(result, asyncio.CancelledError):
                    log.error("task %s ended with an error", t.get_name(), exc_info=result)
            if ctx.bot:
                await ctx.bot.session.close()
            await ctx.http.aclose()
            await ctx.store.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    install_error_handlers(app)
    app.include_router(api_router)

    @app.middleware("http")
    async def cache_headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/fonts/"):
            response.headers["cache-control"] = "public, max-age=31536000, immutable"
        elif path.startswith("/api/"):
            response.headers["cache-control"] = "no-store"
        else:
            response.headers["cache-control"] = "no-cache"
        return response

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    async def index(request: Request):
        page = (WEBAPP / "index.html").read_text(encoding="utf-8")
        name = request.app.state.ctx.bot_username
        page = page.replace(f'window.RECEIPTS_BOT = "{DEFAULT_BOT}";', f"window.RECEIPTS_BOT = {json.dumps(name)};")
        return HTMLResponse(page)

    app.mount("/", StaticFiles(directory=WEBAPP), name="webapp")
    return app
