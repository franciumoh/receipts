# Checks behind the post

`python measure.py` prints the numbers used in the post from the raw API answers in `data/`. It needs Python 3.9 or newer and nothing else. No key, no network.

| File | What it holds |
|---|---|
| `data/example.json` | The tip from the post: three OHLCV requests, one-second candles around it, what both versions of the app answered |
| `data/seconds.json` | The last 1,000 traded one-second candles of 60 Solana pools |
| `data/minutes.json` | The last 1,000 traded one-minute candles of the same kind of list, 60 trending pools |
| `data/open_field.json` | 236 one-minute candles fetched with `limit=1`, next to the previous close and the first traded second |
| `data/price_now.json` | Latest candle of 25 tokens; `price_usd` with and without `include_inactive_source` for those tokens and for everything that graduated from a launchpad in the last three hours, taken twice |
| `data/price_out.json` | 50 PumpSwap pools: vault balances and `virtual_quote_reserves` read from Solana before and after a Jupiter quote for a $1,000 sale. A pool is kept only if nothing changed between the two reads |
| `data/virtual_reserves.json` | `virtual_quote_reserves`, waiting fees and the SOL in the vault for every PumpSwap pool quoted in SOL from the 454 pools below, 104 in all |
| `data/pool_sides.json` | CoinGecko's two sides of the same 50 pools next to their balances on Solana, nine snapshots over 17 minutes |
| `data/more_than_real.json` | Jupiter's answers for the 12 emptiest pools with virtual SOL, for sales worth 50%, 98%, 105% and 300% of the real SOL |
| `data/authorities.json` | `mint_authority` and `freeze_authority` from CoinGecko next to the mint account on Solana |

Everything was taken on 22 December 2026 (UTC). The tip in `example.json` is made up; the token, the times and the trades are real.

## How the 2.7 million moments were scored

- Pools: the first three pages of `trending_pools` for Solana, `duration=24h`, 60 pools.
- Data: the last 1,000 traded one-second candles of each. Seconds without trades have no candle, so the price of a quiet second is the close of the last candle before it. In a busy pool 1,000 traded seconds cover less than an hour, in a slow one several days.
- Every second `t` between two minutes after the first candle and one minute before the last counts as a post. Slow pools give more moments than busy ones. Neighbouring seconds share the same trades, so the moments are not independent.
- Truth: the last trade before `t`. Old price: the close of the minute that contains `t`. New price: the close of the last minute that ended before `t`.
- Miss: the absolute difference from the truth, in percent.
- Pool by pool: the average miss of both prices within one pool, over the moments when the price moved by 5% or more in the next minute.
- Share of the next minute's move inside a price: the slope of `log(price / truth)` against `log(price 60 seconds later / truth)` over all moments.

## How the example was picked

454 Solana pools (trending, new, and a filter for small active pools), the last 1,000 traded minutes of each. For every minute: the close against the close of the traded minute before it. The example is one of the largest drops in a pool that had real money in it before the drop.
