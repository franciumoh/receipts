"""The real app on 127.0.0.1 with live market data and no Telegram, for tests/e2e/run.mjs.

Serves the web side only (the bot itself needs a real token), files a forwarded tip from two hours
ago and the "Trending on Solana" pick for tokens from the live trending list, then prints one JSON
line: initData signed for a made-up user, and what to open. With --seal the receipts are sealed on
devnet, paid by the key in SOLANA_SEAL_SECRET."""
import argparse
import asyncio
import json
import logging
import os
import secrets

import uvicorn

from receipts.app import create_app, every, seals
from receipts.config import Settings
from receipts.db import now, user_ledger
from receipts.pipeline import Tip
from receipts.tg_auth import sign_init_data
from receipts.tokens import NOT_TIPS

USER = {"id": 100000001, "first_name": "Sam", "language_code": "en"}
CHANNEL = "Test Channel 🚀 <b>Alpha</b> Calls & Signals Daily"   # long, with an emoji and tags that must stay text
log = logging.getLogger("e2e")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", required=True)
    ap.add_argument("--seal", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="server %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    token = f"1:{secrets.token_urlsafe(24)}"      # signs this run's initData; there is no bot behind it
    secret = os.environ.get("SOLANA_SEAL_SECRET", "") if args.seal else ""
    if args.seal and not secret:
        raise SystemExit("--seal needs SOLANA_SEAL_SECRET: a devnet key")
    settings = Settings(bot_token=token, db_path=args.db, solana_cluster="devnet", solana_seal_secret=secret)
    app = create_app(settings, start_bot=False, run_jobs=False)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False))
    serving = asyncio.create_task(server.serve())
    while not server.started:
        if serving.done():
            serving.result()
            return
        await asyncio.sleep(0.05)

    ctx = app.state.ctx
    await ctx.store.touch_user(USER["id"], USER["first_name"])
    trending = [p["relationships"]["base_token"]["data"]["id"].removeprefix("solana_") for p in (await ctx.cg.trending())["data"]]
    candidates = list(dict.fromkeys(t for t in trending if t not in NOT_TIPS))
    forwarded = None
    for address in candidates:
        tip = Tip(user_ledger(USER["id"]), "channel", "channel:-1000000000001", CHANNEL, now() - 2 * 3600, "forward", USER["id"])
        filed = await ctx.pipeline.file(tip, address, keep_pending=False)
        log.info("forwarded tip of %s: %s", address, filed.kind)
        if filed.kind == "receipt" and filed.receipt["basis"] == "minute_candle":
            forwarded = filed
            break
    if forwarded is None:
        raise SystemExit("no trending token could be priced two hours back")
    picked = await ctx.pipeline.trending_tip()
    if picked is None:
        raise SystemExit("the trending pick failed")
    to_paste = next(a for a in candidates if a not in (forwarded.address, picked.address))
    init_data = sign_init_data({"query_id": "AAE2E", "user": USER, "auth_date": now(), "signature": "e2e"}, token)
    print(json.dumps({"init_data": init_data, "user": USER, "forwarded": forwarded.receipt["id"], "source": forwarded.source["id"],
                      "trending": picked.receipt["id"], "paste": to_paste, "channel": CHANNEL,
                      "seal_lamports": await ctx.sealer.balance() if ctx.sealer else None}), flush=True)
    if ctx.sealer:
        await asyncio.sleep(10)            # the receipt is open by then, so it can be seen going from Sealing to Sealed
        asyncio.create_task(every(10, "seals", seals, ctx))
    await serving


if __name__ == "__main__":
    asyncio.run(main())
