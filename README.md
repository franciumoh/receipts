# Receipts

**Would you follow the next token tip from this channel?**

Forward a Solana token tip to the Receipts bot in Telegram and get a receipt: the price just before the tip was posted, the price now, and what $100 put in back then is worth today if you sold it. Every receipt joins the record of whoever gave the tip, so their next tip comes with how their earlier ones went. No wallet, nothing to sign.

[Open @TipReceiptsBot](https://t.me/TipReceiptsBot) · by FW

Live demo: [@TipReceiptsBot](https://t.me/TipReceiptsBot) in Telegram, the mini app opens from the bot. Demo video (2:20): https://youtu.be/DxHirwNpB8o

<img src="docs/receipt.png" width="300" alt="A receipt: a tip from Max, JIMMY, $100 put in at the tip is $8.76 today">

## Try it

1. Forward the bot an old post that names a Solana token: its address, or a link to it on pump.fun, DEX Screener, GeckoTerminal, Birdeye, Jupiter or Solscan. The receipt counts from the time of the original post, not from when you forwarded it.
2. Forward a few more tips from the same channel. From the third one on, each receipt adds a line like "Your other 8 tips from Early Gems Club: 1 in profit, $100 on each → $38.68 on average". `/receipts` adds everything up; the mini app shows every channel and person you listen to.
3. In a group, make the bot an admin: it answers the tips posted there, and `/board` shows who tips there and how it went.
4. In any chat, type `@TipReceiptsBot` and paste a token's address: a card with its price now and whether it can be sold today, sent into the chat with a "Track it in Receipts" link that opens the bot and starts tracking it.

Pasting an address works too; that receipt starts at today's price and tracks from now. A record covers the tips you saved, not everything a channel ever posted.

## Screenshots

The mini app on its sample data: real prices and pools captured on 11 December 2026, made-up channels and people. It is what the app shows when opened in a browser outside Telegram.

<img src="docs/ledger.png" width="200" alt="Everyone you listen to, with $100 on each of their tips"> <img src="docs/source.png" width="200" alt="One channel's nine tips, one bar each"> <img src="docs/receipt.png" width="200" alt="A receipt"> <img src="docs/receipt-dark.png" width="200" alt="The same receipt, dark mode">

## What a receipt says

- **Price when tipped**: the close of the last full minute before the minute the post went out, so no trade made after the tip counts. The receipt says how far before the post that trade was. A token nobody had traded yet counts from its first trade, and the receipt says how much later that came.
- **$100 then, today**: $100 at that price, sold today into the token's largest pool, after the price drop the sale itself causes. A token that can't be sold counts as $0.
- **The source's record**: the other tips you saved from the same channel or person, how many are in profit, and what $100 on each is worth now.
- **Before you follow it**: how long the token has traded, how many wallets hold it and how much the top ten hold, whether someone can still create more of it or freeze it in your wallet, and what selling $100 of it would return.

## How Coingecko API is used

Telegram gives the moment a tip was posted. Coingecko's onchain API gives the token's price in the minute before it, for the token's side of a Solana pool, and if the largest pool was quiet then, the other pools. It also gives the price now and the money in the pool, which the sale estimate needs, plus holders, the top ten's share and the chart since the tip. Receipts does the arithmetic on top. "Powered by Coingecko API", linked to Coingecko's API page, is at the bottom of every mini app screen with numbers and the last line of every bot message with numbers.

<details>
<summary>Every endpoint and the fields read</summary>

Paths are after `/api/v3/onchain/networks/solana`.

| On screen | Endpoint | Fields read |
|---|---|---|
| Price now, the largest pool, money in it, trades in 24 hours | `/tokens/{address}?include=top_pools&include_composition=true` | `price_usd`, `symbol`, `name`, `total_reserve_in_usd`, `launchpad_details`; for the pool `reserve_in_usd`, `base_token_liquidity_usd`, `quote_token_liquidity_usd`, `transactions.h24`, `pool_created_at` |
| Prices for a whole ledger | `/tokens/multi/{addresses}`, up to 30 at once | the same |
| Token facts | `/tokens/{address}/info` | `image.small`, `holders.count`, `holders.distribution_percentage.top_10`, `mint_authority`, `freeze_authority`, `developer_holding_percentage`, `gt_score`, `is_nsfw` |
| Price just before the tip | `/pools/{pool}/ohlcv/minute?before_timestamp=…&limit=1&currency=usd&token=…`, the timestamp being the last second before the tip's minute | the candle's `close` and time |
| A token first traded after the tip | the same with `limit=1000` over the 1000 minutes after it | the first candle's `open` and time |
| Chart since the tip, best moment to sell | `/pools/{pool}/ohlcv/hour`, or minute candles by 15 for tips under three days old | `ohlcv_list` |
| Which pool existed at the tip, the token's age | `/tokens/{address}/pools?include=dex` | `pool_created_at`, `reserve_in_usd` |
| A pool's address pasted instead of the token's | `/pools/{address}` | the base token |
| The "Trending on Solana" source | `/trending_pools?duration=24h` | the base token of the first pool that isn't SOL, a stablecoin or the like |

A free Demo key covers all of it, with minute candles going back six months; the Analyst plan reaches back to September 2021. The client keeps to 80 calls a minute on Demo and 400 on Analyst, waits 5, 15 and 45 seconds after a 429, and keeps answers for as long as they stay true. Every call is written to the `api_log` table with its path, status and time. Without a key, for local development only, the same data comes from the public GeckoTerminal API at 10 calls a minute.

</details>

## How Solana is used

- Every price, pool and candle is Solana onchain data, through the endpoints above.
- The token's own mint account is read from a Solana mainnet node (`getAccountInfo` with `jsonParsed`): who can create more of the token (`mintAuthority`), who can freeze it (`freezeAuthority`), and Token-2022 extensions such as a permanent delegate or a transfer fee. Coingecko's token info can have `null` for these.
- Seals, built but not live yet: a receipt's fingerprint (SHA-256 of its number, source id, token, time of the tip, price then and pool) goes into a Memo program transaction, and "Check it now" in the mini app reads it back with `getTransaction`. A match shows those fields haven't changed since the seal; it says nothing about whether the tip itself was right.

<details>
<summary>How the numbers are counted</summary>

- Money on the other side of the largest pool, `Y`: the pool's quote-side liquidity if the token is the base token, otherwise the base side.
- Selling `V` dollars of the token returns `V × Y / (Y + V)`: a constant-product pool with no fee. For concentrated-liquidity pools this is a rough estimate, and the app says so.
- $100 then is worth `spot = 100 × price now / price then` before selling, and `spot × Y / (Y + spot)` after. A token that can't be sold counts as $0.
- Selling $100 today: "easy" under 1% lost, "at a small loss" up to 10%, "hard" above that, "can't be sold" with less than $10 in the pool or no trades in 24 hours.
- A tip is "up" at $110 or more, "about even" from $90, "down" from $50, "lost" below that, "worth nothing" under $1; "new" for its first hour.
- Best moment: the highest candle after the tip, shown when it beat the tip price by more than 15%. Its time is that of the candle, so it is approximate.
- A source's record: the sum of its receipts against $100 times their number; with fewer than three tips it reads "too few tips to judge". "In profit" in the bot means worth more than the $100 put in.
- A token's age counts from its oldest pool; past 180 days it reads "at least".

The prices are Coingecko's. The estimates and labels are ours, and every screen says so.

</details>

## Run it yourself

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
cp .env.example .env      # BOT_TOKEN, COINGECKO_API_KEY, and PUBLIC_URL once the mini app has an HTTPS address
make run                  # the bot, the mini app and its API on http://127.0.0.1:8080, the background jobs
make test
```

- `make run ENV_FILE=path/to/.env` reads the settings from another file. Until `PUBLIC_URL` is set, the bot sends receipts as text without buttons; once it is, set the same address as the bot's Main Mini App in BotFather.
- Inline mode (`@bot <address>` in any chat) needs `/setinline` for the bot in BotFather; until then Telegram doesn't send the bot inline queries.
- `node tests/e2e/run.mjs` checks the mini app end to end: the real server on 127.0.0.1 with live market data, every screen in headless Chrome with a temporary profile. Needs Node 22+ and Google Chrome.
- A server: `deploy/` installs it on Debian 13 or Ubuntu 22.04/24.04 under its own user and two sandboxed systemd services, behind a Cloudflare quick tunnel, without changing anything else on the server. See `deploy/README.md`.
- Layout of the code and the smaller design decisions: `docs/details.md`.

## Limits

- Answers to `@bot` in chats the bot isn't in (Telegram's guest mode) are built and tested on updates shaped like the Bot API's, but switched off for @TipReceiptsBot, so the bot doesn't offer them.
- Seals are tested on answers recorded from devnet; none has landed yet, because the test payer has no devnet SOL.
- Wallet results ("Did you buy any of these?") need the Analyst plan and are not built.
- On the Demo plan, tips older than six months can't be priced: the bot says so and files nothing.

## Privacy

Receipts keeps, for each tip: who posted it, when, which token, and in which ledger (yours, or a chat's). It keeps your Telegram id and first name, the names of chats it was used in, and no message text. `/forget` deletes your own receipts; receipts in group chats stay, they belong to the chat.

## Team members' X handles

- FW: [@FriedrichWR](https://x.com/FriedrichWR)

## Credits

Written by FW from 11 December 2026 for the Long Tail hackathon, Consumer Apps track. Geist and Geist Mono fonts, SIL Open Font License 1.1 (`webapp/fonts/OFL.txt`). Market data: [Coingecko API](https://www.coingecko.com/en/api/?utm_source=receipts&utm_medium=referral).
