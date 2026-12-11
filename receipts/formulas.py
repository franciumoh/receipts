"""Every number Receipts shows: price then and now, what is left of $100, the sell estimate,
the peak, the states, a source's score.

These are the prototype's formulas, carried over unchanged. They take the API answers in the
shape CoinGecko returns them, so the tests can feed them the same captured answers the
prototype was built from and must get the same figures, to the cent.
"""
import calendar
import hashlib
import json
import time

STAKE_USD = 100.0
SERIES_POINTS = 90
NEW_FOR = 3600            # a receipt that started at today's price reads "tracking" for its first hour
STATES = ("up", "even", "down", "lost", "dead")


def iso_ts(iso: str) -> int:
    return calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))


def sell_estimate(other_side_usd: float, amount_usd: float) -> float:
    """Dollars back for selling amount_usd worth of the token at today's price.
    Constant-product pool without fees: out = V * Y / (Y + V), Y being the money on the other side."""
    if other_side_usd <= 0:
        return 0.0
    return amount_usd * other_side_usd / (other_side_usd + amount_usd)


def sell_state(other_side_usd: float, trades_h24: int) -> str:
    if other_side_usd < 10 or trades_h24 == 0:
        return "none"
    loss = 1 - sell_estimate(other_side_usd, 100) / 100
    if loss < 0.01:
        return "easy"
    if loss < 0.10:
        return "discount"
    return "hard"


def outcome_state(value_usd: float, sell: str) -> str:
    if sell == "none" or value_usd < 1:
        return "dead"
    if value_usd >= 110:
        return "up"
    if value_usd >= 90:
        return "even"
    if value_usd >= 50:
        return "down"
    return "lost"


# ---------- reading API answers ----------

def quote_from(token: dict, included: dict) -> dict | None:
    """Price now and the largest pool of one token, from answer No. 1 or No. 2.
    included maps pool ids to pool objects. Prices stay strings, as they came."""
    a = token["attributes"]
    mint = a["address"]
    ids = [x["id"] for x in (((token.get("relationships") or {}).get("top_pools") or {}).get("data") or [])]
    pool = next((included[i] for i in ids if i in included), None)
    if pool is None or a.get("price_usd") is None:
        return None
    pa = pool["attributes"]
    is_base = pool["relationships"]["base_token"]["data"]["id"] == "solana_" + mint
    other = pa["quote_token_liquidity_usd"] if is_base else pa["base_token_liquidity_usd"]
    h24 = pa["transactions"]["h24"]
    lp = a.get("launchpad_details")
    return {
        "token": mint, "symbol": a["symbol"], "name": a["name"],
        "price_usd": a["price_usd"], "other_side_usd": other if other is not None else "0",
        "pool": pa["address"], "pool_name": pa["name"], "dex": pool["relationships"]["dex"]["data"]["id"],
        "pool_created_at": pa.get("pool_created_at"),
        "h24": {k: int(h24.get(k) or 0) for k in ("buys", "sells", "buyers", "sellers")},
        "launchpad": {"graduation_percentage": lp["graduation_percentage"], "completed": lp["completed"]} if lp else None,
    }


def quotes_from_answer(answer: dict) -> dict:
    """{address: quote} from answer No. 1 (one token) or No. 2 (several)."""
    included = {p["id"]: p for p in answer.get("included") or []}
    data = answer.get("data")
    tokens = data if isinstance(data, list) else [data] if data else []
    out = {}
    for t in tokens:
        q = quote_from(t, included)
        if q:
            out[q["token"]] = q
    return out


def first_seen(pools_answer: dict) -> int | None:
    """Earliest pool_created_at among the token's pools (answer No. 6)."""
    times = [iso_ts(p["attributes"]["pool_created_at"]) for p in pools_answer.get("data") or [] if p["attributes"].get("pool_created_at")]
    return min(times) if times else None


def chain_from(account_value: dict | None) -> dict | None:
    """Mint account read from Solana (getAccountInfo, jsonParsed): authorities and Token-2022 flags."""
    if not account_value:
        return None
    data = account_value.get("data")
    if not isinstance(data, dict) or (data.get("parsed") or {}).get("type") != "mint":
        return None
    ci = data["parsed"]["info"]
    flags = []
    for ext in ci.get("extensions", []):
        st = ext.get("state") or {}
        if ext["extension"] == "permanentDelegate" and st.get("delegate"):
            flags.append({"kind": "permanent_delegate"})
        if ext["extension"] == "transferFeeConfig" and (st.get("newerTransferFee") or {}).get("transferFeeBasisPoints", 0) > 0:
            flags.append({"kind": "transfer_fee", "percent": st["newerTransferFee"]["transferFeeBasisPoints"] / 100})
        if ext["extension"] == "transferHook" and st.get("programId"):
            flags.append({"kind": "transfer_hook"})
    return {"program": data["program"], "mint_authority": ci.get("mintAuthority"), "freeze_authority": ci.get("freezeAuthority"),
            "supply": ci.get("supply"), "decimals": ci.get("decimals"), "flags": flags}


def sell_block(quote: dict) -> dict:
    other = float(quote["other_side_usd"])
    h24 = quote["h24"]
    return {
        "state": sell_state(other, h24["buys"] + h24["sells"]),
        "quotes": [{"sell_usd": s, "get_usd": round(sell_estimate(other, s), 2)} for s in (100, 1000)],
        "other_side_usd": round(other, 2),
        "max_5pct_usd": round(other * 0.05 / 0.95, 2),
        "pool": {"address": quote["pool"], "name": quote["pool_name"], "dex": quote["dex"]},
        "h24": {k: h24[k] for k in ("buys", "sells", "buyers", "sellers")},
    }


def facts_block(info: dict | None, first_seen_at: int, chain: dict | None, chain_checked_at: int | None, launchpad: dict | None) -> dict:
    """info: attributes of answer No. 3 or None; chain: chain_from() or None.
    Authorities come from Solana itself; where it didn't answer, from Coingecko's "yes"/"no"/null."""
    info = info or {}
    dist = (info.get("holders") or {}).get("distribution_percentage") or {}
    dev = info.get("developer_holding_percentage")
    if chain:
        mint_auth = "yes" if chain["mint_authority"] else "no"
        freeze_auth = "yes" if chain["freeze_authority"] else "no"
    else:
        mint_auth, freeze_auth = info.get("mint_authority"), info.get("freeze_authority")
    return {
        "first_seen_at": first_seen_at,
        "holders": (info.get("holders") or {}).get("count"),
        "top10_pct": float(dist["top_10"]) if dist.get("top_10") is not None else None,
        "dev_pct": float(dev) if dev is not None else None,
        "mint_authority": mint_auth,
        "freeze_authority": freeze_auth,
        "honeypot": info.get("is_honeypot"),
        "gt_score": info.get("gt_score"),
        "gt_verified": info.get("gt_verified"),
        "launchpad": launchpad,
        "chain": dict(checked_at=chain_checked_at, **chain) if chain else None,
        "coingecko": {"mint_authority": info.get("mint_authority"), "freeze_authority": info.get("freeze_authority")},
    }


def token_card(quote: dict, info: dict | None) -> dict:
    small = ((info or {}).get("image") or {}).get("small") or ""
    # Tokens without a picture get a placeholder file name instead of an address; those keep their letters.
    return {"address": quote["token"], "symbol": quote["symbol"], "name": quote["name"],
            "image": small if small.startswith("https://") else None, "nsfw": bool((info or {}).get("is_nsfw"))}


# ---------- one receipt ----------

def outcome(price_then: float, price_now: float, sell: dict) -> dict:
    """What became of $100 put in at the tip: the value after your own sale, its state, the change."""
    spot = STAKE_USD * price_now / price_then
    value = 0.0 if sell["state"] == "none" else sell_estimate(sell["other_side_usd"], spot)
    return {"spot": spot, "value": value, "state": outcome_state(value, sell["state"]),
            "change_pct": round((price_now / price_then - 1) * 100, 4)}


def is_new(basis: str, tipped_at: int, as_of: int) -> bool:
    return basis == "now" and as_of - tipped_at < NEW_FOR


def stake(price_then: float, price_now: float, sell: dict, basis: str, tipped_at: int, as_of: int) -> dict:
    """The receipt's $100: {state, change_pct, stake{usd, value_usd, value_spot_usd}}."""
    o = outcome(price_then, price_now, sell)
    if is_new(basis, tipped_at, as_of):
        return {"state": "new", "change_pct": o["change_pct"],
                "stake": {"usd": STAKE_USD, "value_usd": STAKE_USD, "value_spot_usd": STAKE_USD}}
    return {"state": o["state"], "change_pct": o["change_pct"],
            "stake": {"usd": STAKE_USD, "value_usd": round(o["value"], 2), "value_spot_usd": round(o["spot"], 2)}}


def series_since(candles: list, t_then: int, price_then: float, price_now: float, as_of: int):
    """Chart points from the tip to now and the peak. candles: [ts, open, high, low, close, volume]."""
    candles = sorted(candles)
    after = [c for c in candles if c[0] > t_then]
    peak = max(after, key=lambda c: c[2]) if after else None
    pts = [[t_then, price_then]] + [[c[0], c[4]] for c in after]
    step = max(1, len(pts) // SERIES_POINTS)
    thin = pts[::step]
    if peak and all(p[0] != peak[0] for p in thin):
        thin.append([peak[0], peak[2]])
        thin.sort()
    elif peak:
        thin = [[p[0], peak[2]] if p[0] == peak[0] else p for p in thin]
    thin = [p for p in thin if p[0] < as_of] + [[as_of, price_now]]
    return thin, peak


def chart(candles: list, t_then: int, price_then: float, price_now: float, as_of: int) -> dict:
    """{series, peak} for the receipt page."""
    series, peak = series_since(candles, t_then, price_then, price_now, as_of)
    return {
        "series": [[p[0], float(f"{p[1]:.6g}")] for p in series],
        "peak": {"price_usd": peak[2], "at": peak[0], "value_usd": round(STAKE_USD * peak[2] / price_then, 2)} if peak else None,
    }


def fingerprint(no: int, source_id: str, token: str, tipped_at: int, price_then_usd: str, pool: str) -> str:
    """SHA-256 of the receipt's fixed fields, keys sorted, no spaces. Goes into the Solana memo."""
    body = {"v": 1, "no": no, "source": source_id, "token": token, "tipped_at": tipped_at, "price_then_usd": price_then_usd, "pool": pool}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def price_string(x) -> str:
    """How a price is kept in a receipt and in its fingerprint: repr of the float, never recomputed."""
    return repr(float(x))


# ---------- a source, a ledger ----------

def source_summary(src: dict, rows: list[dict]) -> dict:
    """rows: the source's receipts with id, tipped_at, state and stake. src: id, kind, title."""
    rs = sorted(rows, key=lambda r: r["tipped_at"])
    counts = {k: 0 for k in STATES}
    for r in rs:
        if r["state"] in counts:
            counts[r["state"]] += 1
    return {
        "id": src["id"], "kind": src["kind"], "title": src["title"], "tips": len(rs),
        "staked_usd": STAKE_USD * len(rs), "value_usd": round(sum(r["stake"]["value_usd"] for r in rs), 2),
        "bars": [{"r": r["id"], "v": r["stake"]["value_usd"], "state": r["state"]} for r in rs],
        "first_at": rs[0]["tipped_at"], "last_at": rs[-1]["tipped_at"], "counts": counts,
        "wallet": None,
    }


def ledger_body(summaries: list[dict]) -> dict:
    """totals and source rows of a ledger, sources with most tips first."""
    srcs = sorted(summaries, key=lambda s: (-s["tips"], s["title"]))
    tips = sum(s["tips"] for s in srcs)
    return {
        "totals": {"tips": tips, "sources": len(srcs), "staked_usd": STAKE_USD * tips,
                   "value_usd": round(sum(s["value_usd"] for s in srcs), 2)},
        "sources": [{k: s[k] for k in ("id", "kind", "title", "tips", "staked_usd", "value_usd", "bars", "last_at")} for s in srcs],
    }
