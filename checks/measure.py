"""Recomputes the numbers in the post from the saved API answers in data/. Standard library only.

    python measure.py
"""
import json
import math
import time
from bisect import bisect_left, bisect_right
from pathlib import Path

DATA = Path(__file__).parent / "data"


def load(name):
    return json.loads((DATA / name).read_text())


def mean(values):
    values = list(values)
    return sum(values) / len(values)


def example():
    data = load("example.json")

    def candle(name):
        return data[name]["answer"]["data"]["attributes"]["ohlcv_list"][0]

    post = 1797917947
    old, new = candle("minute_before_timestamp_1797917947"), candle("minute_before_timestamp_1797917939")
    one = candle("second_before_timestamp_1797917946")
    print(f"minute with the post in it: close {old[4]:.8f}; minute before: close {new[4]:.8f}; second before: {one[4]:.8f}")
    seconds = sorted(data["one_second_candles_around_the_post"]["answer"]["data"]["attributes"]["ohlcv_list"])
    drop, i = min((b[4] / a[4] - 1, i) for i, (a, b) in enumerate(zip(seconds, seconds[1:]), 1))
    last = max(c[0] for c in seconds if c[0] < old[0] + 60)
    print(f"biggest one-second move: {drop:.1%}, {seconds[i][0] - post} seconds after the post; "
          f"last trade of the minute: {last - post} seconds after the post")
    for version, run in data["both_versions_of_the_app"].items():
        line = next(x for x in run["filed"][0]["text"].splitlines() if x.startswith("$100"))
        print(f"  {version} version: {line}")


def slope(rows, i):
    """Slope of the straight line through (row[0], row[i])."""
    mx, my = mean(r[0] for r in rows), mean(r[i] for r in rows)
    return sum((r[0] - mx) * (r[i] - my) for r in rows) / sum((r[0] - mx) ** 2 for r in rows)


def busy_minutes():
    """How far apart the two answers are for a post made in a given minute: its close against the close before it."""
    every, busiest, top = [], [], []
    for pool in load("minutes.json")["pools"].values():
        gaps = [(b[2], abs(b[1] / a[1] - 1)) for a, b in zip(pool["minutes"], pool["minutes"][1:])]
        every += [g for _, g in gaps]
        busiest.append(max(gaps)[1])
        if len(gaps) >= 100:
            top += [g for _, g in sorted(gaps, reverse=True)[:len(gaps) // 100]]
    every.sort()
    print(f"{len(busiest)} pools, {len(every):,} traded minutes: the two answers are {every[len(every) // 2]:.2%} apart in the median minute, "
          f"more than 5% apart in {mean(g > .05 for g in every):.1%} of them")
    print(f"the busiest 1% of minutes in each pool, by volume: more than 5% apart in {mean(g > .05 for g in top):.0%} of {len(top)}")
    print(f"the busiest minute of each pool: more than 5% apart in {sum(g > .05 for g in busiest)} of {len(busiest)}")


def price_then():
    """Every second t of the last 1,000 traded seconds of 60 pools is treated as a post.

    truth  the last trade before t
    old    the close of the minute that contains t
    new    the close of the last minute that ended before t
    after  the last trade in the 60 seconds that start at t

    A miss is the absolute difference from the truth, in percent. The share of the next minute's move is the slope
    of a straight line through all moments: log(price / truth) against log(after / truth).
    """
    pools = load("seconds.json")["pools"]
    buckets = {"under 1%": (0, .01), "1% to 5%": (.01, .05), "5% to 10%": (.05, .10), "over 10%": (.10, 1e9)}
    found = {name: [] for name in buckets}
    pools_with = {name: set() for name in buckets}
    old_errors, new_errors, pairs, jumps, about_ten, by_pool = [], [], [], {}, [], {}
    for address, pool in pools.items():
        times = [c[0] for c in pool["candles"]]
        close = [c[1] for c in pool["candles"]]
        for t in range(times[0] + 120, times[-1] - 60):
            minute = t - t % 60
            truth = bisect_left(times, t) - 1
            old = bisect_left(times, minute + 60) - 1
            new = bisect_left(times, minute) - 1
            after = bisect_right(times, t + 59) - 1
            if new < 0:
                continue
            base = close[truth]
            miss_old, miss_new = abs(close[old] / base - 1), abs(close[new] / base - 1)
            move = close[after] / base - 1
            old_errors.append(miss_old)
            new_errors.append(miss_new)
            by_pool.setdefault(address, []).append((miss_old, miss_new))
            pairs.append((math.log(close[after] / base), math.log(close[old] / base), math.log(close[new] / base)))
            if .08 <= move <= .12:
                about_ten.append((move, close[old] / base - 1, close[new] / base - 1))
            if abs(move) >= .05:
                jumps.setdefault(address, []).append((miss_old, miss_new))
            for name, (low, high) in buckets.items():
                if low <= abs(move) < high:
                    found[name].append((miss_old, miss_new))
                    pools_with[name].add(address)
    n = len(pairs)
    print(f"{len(pools)} pools, {n:,} moments")
    print(f"average miss: old {mean(old_errors):.3%}, new {mean(new_errors):.3%}")
    for label, rows in (("all moments", pairs), ("next minute moves 1% or more", [p for p in pairs if abs(math.exp(p[0]) - 1) >= .01])):
        print(f"share of the next minute's move already in the price, {label}: old {slope(rows, 1):.0%}, new {slope(rows, 2):.0%}")
    for name, rows in found.items():
        print(f"  next minute moves {name:>9}: {len(rows) / n:7.2%} of moments, {len(pools_with[name]):2} pools, "
              f"average miss old {mean(r[0] for r in rows):.2%}, new {mean(r[1] for r in rows):.2%}")
    print(f"next minute gains 8% to 12%: {len(about_ten):,} moments, {mean(r[0] for r in about_ten):.1%} on average, "
          f"old price too high by {mean(r[1] for r in about_ten):.1%}, new by {mean(r[2] for r in about_ten):.1%}")
    closer = lambda pools: sum(mean(r[1] for r in rows) < mean(r[0] for r in rows) for rows in pools.values())
    print(f"pool by pool: the new price is closer in {closer(by_pool)} of {len(by_pool)} over all moments, "
          f"and in {closer(jumps)} of the {len(jumps)} that had moves of 5% or more")


def open_field():
    rows = load("open_field.json")["checks"]["rows"]
    same = [abs(r["open_limit1"] / r["prev_close"] - 1) < 1e-9 for r in rows]
    traded = [s for r, s in zip(rows, same) if r["gap_to_prev_traded_minute"] == 1]
    empty = [(r, s) for r, s in zip(rows, same) if r["gap_to_prev_traded_minute"] > 1]
    first = sum(abs(r["open_limit1"] / r["first_second_close"] - 1) < 1e-9 for r, _ in empty)
    print(f"{len(rows)} candles with limit=1")
    print(f"  previous minute had trades: open is its close in {sum(traded)} of {len(traded)}")
    print(f"  previous minute was empty:  open is the old price in {sum(s for _, s in empty)} of {len(empty)}, "
          f"the first traded second of the new minute in {first}")


def price_now():
    data = load("price_now.json")
    ages = sorted((r["age_s"] / 86400 for r in data["latest_candle_of_25_tokens"]["rows"]), reverse=True)
    print(f"{len(ages)} tokens, latest candle older than 5 days: {sum(a > 5 for a in ages)}, oldest {ages[0]:.1f} days")
    flag = [r for r in data["with_and_without_include_inactive_source"]["rows"] if r["tag"].startswith("multi")]
    for tag in ("multi plain", "multi+inactive"):
        rows = [r for r in flag if r["tag"] == tag]
        print(f"  {tag:14}: last_trade_timestamp on {sum(r['last_trade'] is not None for r in rows)} of {len(rows)} tokens")
    for name in ("first_run", "second_run_two_minutes_later"):
        rows = [r for r in data["graduated_in_the_last_3_hours"][name]["rows"] if "without_flag" in r and "with_flag" in r]
        curve = [r for r in rows if r["without_flag"]["top_pool_dex"] in ("pump-fun", "meteora-dbc", "raydium-launchlab")]
        print(f"{name}: {len(rows)} tokens graduated in the last 3 hours, {len(curve)} still priced from the launch curve")
        for r in curve:
            plain, flag = float(r["without_flag"]["price_usd"]), float(r["with_flag"]["price_usd"])
            candle = r.get("new_pool_latest_minute_candle")
            asked = time.strftime("%H:%M:%S", time.gmtime(r["without_flag"]["asked_at_unix"]))
            pool = f"new pool {candle[4]:.3g}" if candle else "no trades in the new pool yet"
            note = "" if not candle or abs(flag / candle[4] - 1) < .1 else "  <- the flag did not help"
            print(f"  {r['symbol']:9} {r['mint'][:4]}  {asked}  without the flag {plain:.3g}, with it {flag:.3g}, {pool}{note}")
    for r in data["silent_tokens_with_two_prices"]:
        ages = {f"{p['price']:.3g}": p["age_min"] / 1440 for p in r["pools"]}
        plain, flag = f"{float(r['plain']):.3g}", f"{float(r['flag']):.3g}"
        print(f"  silent {r['token']}: without the flag {plain} ({ages.get(plain, 0):.1f} days old), with it {flag} ({ages.get(flag, 0):.1f} days old)")


# Total PumpSwap fee in percent by market cap in SOL, from docs/fees.png in github.com/pump-fun/pump-public-docs
FEES = [(0, 1.25), (420, 1.20), (1470, 1.15), (2460, 1.10), (3440, 1.05), (4420, 1.00), (9820, .95), (14740, .90), (19650, .85),
        (24560, .80), (29470, .75), (34380, .70), (39300, .65), (44210, .60), (49120, .55), (54030, .525), (58940, .50), (63860, .475),
        (68770, .45), (73681, .425), (78590, .40), (83500, .375), (88400, .35), (93330, .325), (98240, .30)]


def cash(position, reserve):
    return position * reserve / (position + reserve)


def price_out():
    """A $1,000 sale: the formula with the real SOL, with the virtual SOL added, and Jupiter's quote for the same amount."""
    data = load("price_out.json")
    usd = data["sol_usd"] / 1e9
    worst = 0
    for r in data["rows"]:
        reserve = r["sol_vault_lamports"] + r["virtual_quote_reserves"]
        cap = reserve * r["mint_supply_raw"] / r["base_vault_raw"] / 1e9
        fee = [percent for start, percent in FEES if cap >= start][-1] / 100
        out = r["sale_raw"] * reserve / (r["base_vault_raw"] + r["sale_raw"]) * (1 - fee)
        worst = max(worst, abs(out / r["jupiter_out_lamports"] - 1))
        if r["pool"].startswith("SOLCASH"):
            real, full = r["sol_vault_lamports"] * usd, reserve * usd
            print(f"SOLCASH: real SOL ${real:,.0f}, sale ${cash(1000, real):.0f}, after the {fee:.2%} fee ${cash(1000, real) * (1 - fee):.0f}; "
                  f"with virtual SOL ${full:,.0f}, ${cash(1000, full):.0f}, ${cash(1000, full) * (1 - fee):.2f}; Jupiter ${r['jupiter_out_lamports'] * usd:.2f}")
    print(f"{len(data['rows'])} pools: with virtual SOL and the published fee the formula is at most {worst:.7%} away from Jupiter")


def virtual_reserves():
    """boost is what the pool counts and doesn't have. Fees waiting in the vault are subtracted from the same field, so add them back."""
    rows = load("virtual_reserves.json")["pools"]
    pools = [(p["created"], round((p["virtual_quote_reserves"] + p["waiting_fees_lamports"]) / 1e9, 1)) for p in rows]
    before = [boost for created, boost in pools if created < "2026-07"]
    since = [boost for created, boost in pools if created >= "2026-07"]
    print(f"{len(pools)} PumpSwap pools; created before July: {len(before)}, with virtual SOL {sum(b != 0 for b in before)}; "
          f"since July: {len(since)}, with virtual SOL {sum(b != 0 for b in since)}, of them 17.6 SOL: {sum(b == 17.6 for b in since)}")
    more = sum(p["virtual_quote_reserves"] + p["waiting_fees_lamports"] > p["sol_vault_lamports"] - p["waiting_fees_lamports"] for p in rows)
    print(f"more virtual SOL than real SOL in {more} of them")


def pool_sides():
    """CoinGecko's two sides of the pool as the reserve for a $1,000 sale, against the pool's real SOL plus virtual SOL, all before fees.
    Pools with less than $4,000 of real SOL, every snapshot counted."""
    snapshots = load("pool_sides.json")
    sol_side, token_side, sizes = [], [], []
    for snapshot in snapshots:
        for r in snapshot["rows"]:
            real = r["sol_vault_lamports"] / 1e9 * r["sol_usd"]
            full = real + r["virtual_quote_reserves"] / 1e9 * r["sol_usd"]
            if real < 4000:
                exact = cash(1000, full)
                sol_side.append(abs(cash(1000, r["sol_side_usd"]) / exact - 1))
                token_side.append(abs(cash(1000, r["token_side_usd"]) / exact - 1))
                sizes.append(r["address"])
    print(f"{len(snapshots)} snapshots, {len(set(sizes))} pools under $4,000: token side off by {mean(token_side):.1%} on average, {max(token_side):.0%} at worst; "
          f"SOL side by {mean(sol_side):.0%} and {max(sol_side):.0%}")


def more_than_real():
    """Quotes from Jupiter in the 12 emptiest pools with virtual SOL, for sales the formula prices below and above the real SOL."""
    rows = load("more_than_real.json")
    below = [r["jupiter_sol"] is not None for r in rows if r["formula_sol"] < r["real_sol"]]
    above = [r["jupiter_sol"] is not None for r in rows if r["formula_sol"] > r["real_sol"]]
    print(f"{len({r['address'] for r in rows})} pools: Jupiter quoted {sum(below)} of {len(below)} sales below the real SOL "
          f"and {sum(above)} of {len(above)} above it")


def authorities():
    rows = load("authorities.json")["rows"]
    null = [r for r in rows if r["cg_mint"] is None or r["cg_freeze"] is None]
    print(f"{len(null)} of {len(rows)} tokens with a null authority, the chain answered for {sum(r['chain_ok'] for r in null)}")


if __name__ == "__main__":
    for part in (example, price_then, busy_minutes, open_field, price_now, price_out, virtual_reserves, pool_sides, more_than_real, authorities):
        print(f"\n[{part.__name__}]")
        part()
