# Receipts

Someone tells you to buy a Solana token. Receipts shows how that person's earlier tips turned out: the price when each tip was posted, the price now, and what $100 put in back then would be worth today.

By FW.

<img src="docs/receipt.png" width="300" alt="A receipt: the tip, the price then and now, what $100 became">

## Try it

The bot: [@TipReceiptsBot](https://t.me/TipReceiptsBot).

TODO: live demo link (the mini app) and demo video link go here.

1. Forward the bot any message that names a Solana token, from a channel, a group or a person.
2. Or paste a token address yourself. Three to try: BONK `DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263`, WIF `EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm`, USELESS `Dz9mQ9NzkBcCsuGPFJ3r1bS4wgqKMHBPiVuniW8Mbonk`.
3. Add the bot to a group and make it an admin: it answers the tips posted there, and `/board` shows who tips there and how it went.

## Screenshots

The mini app on live market data, 11 December 2026: your ledger, one source's record, a receipt, the same receipt in dark mode.

<img src="docs/ledger.png" width="200" alt="Ledger"> <img src="docs/source.png" width="200" alt="A source's record"> <img src="docs/receipt.png" width="200" alt="A receipt"> <img src="docs/receipt-dark.png" width="200" alt="A receipt, dark mode">

## What it does

- A forwarded tip becomes a receipt: the traded price in the minute the message was originally posted, the price now, and $100 then turned into dollars now, after the price drop your own sale would cause.
- It keeps score for everyone who gives you tips: a ledger of channels and people, each with the record of $100 on every tip.
- It works where tips are posted: add the bot to a group, where as an admin it catches every tip by itself and `/board` shows who tips there and how it went. Answers to `@bot` in any chat (Telegram's guest mode) are built too, but switched off for this bot: see Setup.
- Before you follow a tip: how long the token has traded, how many wallets hold it, how much the top ten hold, whether someone can still create more of it or freeze it in your wallet, and whether it can still be sold.
- Each receipt can be sealed on Solana, so nobody can change its price or time afterwards without it showing.

## How Coingecko API is used

All market data comes from Coingecko's onchain endpoints for the `solana` network. Paths are after `/api/v3/onchain/networks/solana`.

| On screen | Endpoint | Fields read |
|---|---|---|
| Price now, the largest pool, money in it, trades in 24 hours | `/tokens/{address}?include=top_pools&include_composition=true` | `price_usd`, `symbol`, `name`, `total_reserve_in_usd`, `launchpad_details`; for the pool `reserve_in_usd`, `base_token_liquidity_usd`, `quote_token_liquidity_usd`, `transactions.h24`, `pool_created_at` |
| Prices for a whole ledger | `/tokens/multi/{addresses}`, up to 30 at once | the same |
| Token facts | `/tokens/{address}/info` | `image.small`, `holders.count`, `holders.distribution_percentage.top_10`, `mint_authority`, `freeze_authority`, `developer_holding_percentage`, `gt_score`, `is_nsfw` |
| Price in the minute of the tip | `/pools/{pool}/ohlcv/minute?before_timestamp=…&limit=1&currency=usd&token=…` | the candle's `close` and time |
| Chart since the tip, best moment to sell | `/pools/{pool}/ohlcv/hour`, or minute candles by 15 for tips under three days old | `ohlcv_list` |
| Which pool existed at the tip, the token's age | `/tokens/{address}/pools?include=dex` | `pool_created_at`, `reserve_in_usd` |
| A pool's address pasted instead of the token's | `/pools/{address}` | the base token |
| The "Trending on Solana" source | `/trending_pools?duration=24h` | the base token of the first pool that isn't SOL, a stablecoin or the like |

A free Demo key covers all of it, with minute candles going back six months; the Analyst plan reaches back to September 2021. The client keeps to 80 calls a minute on Demo and 400 on Analyst, waits 5, 15 and 45 seconds after a 429, and keeps answers for as long as they stay true (a minute for prices, longer for facts and old candles). Every call is written to the `api_log` table with its path, status and time; `select count(*) from api_log where at > strftime('%s','now','-1 day')` gives the last day's count.

"Powered by Coingecko API", linked to Coingecko's API page, is at the bottom of every mini app screen with numbers and the last line of every bot message with numbers.

Without a key, for local development only, the same onchain data is read from the public GeckoTerminal API at 10 calls a minute.

## How Solana is used

- Every price, pool and candle is Solana onchain data, through the endpoints above.
- The token's own account is read from a Solana node (`getAccountInfo` with `jsonParsed`): who can create more of the token (`mintAuthority`), who can freeze it (`freezeAuthority`), and Token-2022 extensions such as a permanent delegate or a transfer fee. Coingecko's token info can have `null` for these, and they decide whether a token is safe to hold.
- Seals. When a receipt is made, its fingerprint is written to Solana with the Memo program (`MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr`), one transaction per receipt, about 5,000 lamports each. The memo reads `receipts:v1:` and the SHA-256 of the receipt's fixed fields (number, source id, token, time of the tip, price then, pool), keys sorted, no spaces; no names go on chain. "Check it now" in the mini app reads the transaction back (`getTransaction`) and compares its memo with the fingerprint recomputed from the receipt as it is now. `SOLANA_CLUSTER=devnet` seals on the test network and says so on the receipt.

## How the numbers are counted

- Money on the other side of the largest pool, `Y`: the pool's quote-side liquidity if the token is the base token, otherwise the base side.
- Selling `V` dollars of the token returns `V × Y / (Y + V)`: a constant-product pool with no fee. For concentrated-liquidity pools this is a rough estimate, and the app says so.
- $100 then is worth `spot = 100 × price now / price then` before selling, and `spot × Y / (Y + spot)` after. A token that can't be sold counts as $0.
- Selling $100 today: "easy" under 1% lost, "at a small loss" up to 10%, "hard" above that, "can't be sold" with less than $10 in the pool or no trades in 24 hours.
- A tip is "up" at $110 or more, "about even" from $90, "down" from $50, "lost" below that, "worth nothing" under $1; "new" for its first hour.
- Best moment: the highest candle after the tip, shown when it beat the tip price by more than 15%.
- A source's record: the sum of its receipts against $100 times their number; with fewer than three tips it reads "too few tips to judge".
- A token's age counts from its oldest pool; past 180 days it reads "at least".
- A tip posted before anyone had traded the token counts from the first trade in the 1000 minutes after it.

The prices are Coingecko's. The estimates and labels are ours, and every screen says so.

## Setup

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
cp .env.example .env      # BOT_TOKEN, PUBLIC_URL, COINGECKO_API_KEY
make run                  # the mini app and its API on http://127.0.0.1:8080, the bot, the background jobs
make test
```

`make run ENV_FILE=path/to/.env` reads the settings from another file.

- A test bot: create one with BotFather and put its token into `BOT_TOKEN`.
- The mini app has to be reachable over HTTPS at `PUBLIC_URL`; put a reverse proxy or a tunnel in front of port 8080. In BotFather, set the bot's main Mini App to `PUBLIC_URL`: the `Open receipt` links in chats open it. Until `PUBLIC_URL` is set, the bot sends every receipt as text, without buttons.
- Guest mode (answers to `@bot` in chats the bot isn't in) is built and tested, and the server asks Telegram to switch it on at every start (`setMySettings` with `supports_guest_queries`). For @TipReceiptsBot Telegram refused with `BOT_GUESTCHAT_FRAGMENT_USERNAME_REQUIRED`, which reads as: guest bots need a collectible username from Fragment. So guest mode is off for this bot, and `/start` and the bot's description don't offer it.
- Groups: add the bot to a group. As a member it answers `/board` and `/help`; as an admin it also catches every tip by itself.
- Seals: `uv run python -m receipts.keygen .env` makes the key that pays for them and prints only its address. Send it a little SOL (0.02 SOL pays for about four thousand seals).
- `node tests/e2e/run.mjs [folder] [--seal]` checks the mini app end to end: the real server on 127.0.0.1 with live market data, every screen in headless Chrome with a temporary profile, screenshots. With `--seal` it also waits for a receipt to be sealed on devnet and checks it. Needs Node 22+ and Google Chrome.
- A server: `deploy/` installs it on Debian 13 or Ubuntu 22.04/24.04 under its own user and two sandboxed systemd services, reachable through a Cloudflare quick tunnel, without changing anything else on the server. See `deploy/README.md`.

Opened outside Telegram, the mini app shows sample data captured from real API answers (`webapp/js/sample-data.js`), so it can be tried as a plain page.

## Built during the hackathon

Everything here was written by FW from 11 December 2026.

## Team members' X handles

- FW: [@FriedrichWR](https://x.com/FriedrichWR)

## What's not done

- The bot runs live as @TipReceiptsBot: its profile and commands are set and read back through the Bot API, and receipts are made from live Coingecko data. Guest mode is off for it (see Setup), so guest answers are tested only on updates built from the Bot API documentation (guest mode came with Bot API 10.0, `setMySettings` with 10.5).
- No seal has landed yet. Sending, confirming and checking are tested on answers recorded from devnet, and the receipt page shows "Sealing on Solana…" against the real devnet, but the devnet faucet no longer serves RPC requests, so the test payer has no SOL.
- Wallet results ("Did you buy any of these?") need the Analyst plan and are not built; the mini app hides them.
- Without the Analyst plan, tips older than six months can't be priced: the bot says so and files nothing.
- The optional "a day later" message is not built.

## Privacy

Receipts keeps, for each tip: who posted it, when, which token, and in which ledger (yours, or a chat's). It keeps your Telegram id and first name, the names of chats it was used in, and no message text. `/forget` deletes your own receipts; receipts in group chats stay, they belong to the chat. Only fingerprints go to Solana.

## Layout

- `receipts/`: the server. `tokens.py` finds addresses in a message, `market.py` and `coingecko.py` get prices, `formulas.py` does the counting, `pipeline.py` turns a tip into a receipt, `seal.py` seals it on Solana, `views.py` builds what the mini app shows, `bot.py` and `texts.py` are the chats, `api.py` and `app.py` the web side.
- `webapp/`: the mini app, plain HTML, CSS and JavaScript.
- `tests/`: tests on captured API answers. `tests/test_formulas.py` checks every number against the sample data the mini app was designed with.
- `deploy/`: running it on a server.

## Decisions

- A receipt is "new" for its first hour.
- While receipts are not sealed, the receipt page leaves out its Proof block. Seals that failed three times in a row keep "Sealing on Solana…" and the reason goes to the log; seals wait while the payer has no SOL.
- Seals on devnet always go to the public devnet node; `SOLANA_RPC_URL` is for reading tokens, which live on mainnet.
- A source with one tip reads "$100 on this tip would be" (the design had "on each of this tip").
- A long source name takes one line with an ellipsis in lists and is shown in full on the source's page.
- In a group, a token gets one answer a day: naming it again keeps it with whoever named it first. The bot answers at most once every 20 seconds per group, and files the other tips silently. Bots' messages are ignored.
- A guest answer waits for the receipt four seconds at most, since it can be sent only once; after that it links to the receipt, which is finished in the background. Before the mini app has its address there is no link, and the answer asks to be asked again in a minute.
- A token's picture is shown when Coingecko has one. Its letters are shown instead when there is none, when it fails to load, for tokens marked NSFW, and on sample data, so the plain page asks the network for nothing.

## Credits

Geist and Geist Mono fonts, SIL Open Font License 1.1 (`webapp/fonts/OFL.txt`). Market data: [Coingecko API](https://www.coingecko.com/en/api/?utm_source=receipts&utm_medium=referral).
