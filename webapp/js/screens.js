/*
  Receipts: markup of every screen and every word of interface text.
  Each function takes data in the shape the server returns (see receipts/api.py)
  and returns an HTML string. No data is fetched here.
*/
(function () {
  const F = window.Fmt, I = window.Icons, C = window.Charts;
  const e = F.esc;
  const BOT = window.RECEIPTS_BOT || "TipReceiptsBot";
  const CG_URL = "https://www.coingecko.com/en/api/?utm_source=receipts&utm_medium=referral";

  const TONE = { up: "gain", even: "", down: "loss", lost: "loss", dead: "loss", new: "" };
  const KIND = { channel: "Channel", user: "Person", hidden_user: "Person", chat: "Group", self: "Your own picks", list: "Automatic list" };

  function avatar(src, big) {
    const sq = src.kind === "channel" || src.kind === "chat" || src.kind === "list" ? " sq" : "";
    return `<span class="ava${sq}${big ? " big" : ""}">${e(src.kind === "self" ? "ME" : F.initials(src.title))}</span>`;
  }
  function tokenAvatar(tok) {
    /* With live data, the token's picture when Coingecko has one. The monogram when it hasn't, when the
       picture fails to load (app.js swaps it back), for tokens marked NSFW, and on sample data, where
       the page asks the network for nothing. */
    const mono = e(String(tok.symbol).replace(/[^A-Za-z0-9]/g, "").slice(0, 3).toUpperCase() || "?");
    if (tok.image && !tok.nsfw && !window.Api.isSample) return `<span class="ava mono"><img src="${e(tok.image)}" alt="" data-mono="${mono}"></span>`;
    return `<span class="ava mono">${mono}</span>`;
  }
  function credit() {
    return `<span class="credit"><a href="${CG_URL}" data-ext>Powered by Coingecko API${I.ext}</a></span>`;
  }
  function foot(extra) {
    return `<div class="foot">${credit()}Prices, pools and token facts come from Coingecko API. The estimates and labels are calculated by Receipts. ${extra || ""}<a href="#" data-act="how">How this is counted</a></div>`;
  }

  /* ---------- ledger: who you listen to ---------- */
  function ledger(L) {
    const t = L.totals;
    const srcWord = L.scope.kind === "chat" ? F.plural(t.sources, "member", "members") : t.sources === 1 ? "1 person or channel" : t.sources + " people and channels";
    const tone = t.value_usd >= t.staked_usd * 1.1 ? "gain" : t.value_usd <= t.staked_usd * 0.9 ? "loss" : "";
    const own = L.wallet
      ? `<div class="own">You bought ${L.wallet.bought_tips} of these ${t.tips} with your own money: <span class="num">${F.usd(L.wallet.in_usd)}</span> in, <span class="num ${L.wallet.back_usd < L.wallet.in_usd ? "loss" : "gain"}">${F.usd(L.wallet.back_usd)}</span> back so far.</div>`
      : "";
    const rows = L.sources.map((s) => {
      const few = s.tips < 3;
      const st = s.value_usd >= s.staked_usd * 1.1 ? "gain" : s.value_usd <= s.staked_usd * 0.9 ? "loss" : "";
      const right = few
        ? `<div class="few">too few tips to judge</div>`
        : `<div class="amt num ${st}">${F.usd(s.value_usd)}</div><div class="of num">of ${F.usd(s.staked_usd)}</div>`;
      return `<li><button class="row" data-act="source" data-id="${e(s.id)}">
        ${avatar(s)}
        <span><span class="name">${e(s.title)}</span><span class="sub">${F.plural(s.tips, "tip", "tips")} · last ${F.ago(s.last_at, L.as_of)}</span>${C.strip(s.bars)}</span>
        <span class="right">${right}</span>
      </button></li>`;
    }).join("");
    return `
      <div class="top">
        <div class="brand">${I.mark}<span>Receipts</span></div>
        <button class="scope" data-act="scopes">${e(L.scope.title)}${I.chevDown}</button>
      </div>
      <div class="lead">
        <div class="count">${F.plural(t.tips, "tip", "tips")} from ${srcWord}</div>
        <p class="big">$100 on each would be <b class="num ${tone}">${F.usd(t.value_usd)}</b> today, out of <span class="num">${F.usd(t.staked_usd)}</span> put in.</p>
        <div class="note">Counted at today's prices. A token that can't be sold counts as $0.</div>
        ${own}
      </div>
      <div class="band"></div>
      <div class="h">${L.scope.kind === "chat" ? "Who tips in this chat" : "Who you listen to"}</div>
      <ul class="rows">${rows}</ul>
      ${!L.wallet && L.scope.kind !== "chat" && L.wallet_available !== false ? `<div class="band"></div><button class="row solo" data-act="wallet">
        <span><span class="name">Did you buy any of these?</span><span class="sub">Add your wallet address to see your real result next to each tip.</span></span>
        ${I.chevRight}</button>` : ""}
      <div class="band"></div>
      ${foot()}`;
  }

  function ledgerEmpty() {
    return `
      <div class="top"><div class="brand">${I.mark}<span>Receipts</span></div></div>
      <div class="state-page" style="padding-top:26px">
        <h1>No receipts yet</h1>
        <p>A receipt records a token tip: who gave it, the price at that moment, and what happened to the money after.</p>
        <ol class="ways">
          <li><div class="t">Forward a tip to this bot</div><div class="d">From any chat or channel. The receipt keeps the sender's name and the original time.</div></li>
          <li><div class="t">Reply <b>@${e(BOT)}</b> to a tip</div><div class="d">In any group or private chat. The bot answers right there, no need to add it.</div></li>
          <li><div class="t">Paste a token address</div><div class="d">For your own picks. Tracking starts from now.</div></li>
        </ol>
        <a class="textlink" href="#" data-act="example">See a live example</a>
      </div>
      ${foot()}`;
  }

  /* ---------- one source ---------- */
  function source(S) {
    const s = S.source, c = s.counts;
    const change = (s.value_usd / s.staked_usd - 1) * 100;
    const tone = change >= 10 ? "gain" : change <= -10 ? "loss" : "";
    const kind = KIND[s.kind] || "Source";
    const via = s.kind === "self" ? "added by you" : s.kind === "list" ? "added by the bot, one every 6 hours," : S.scope_kind === "chat" ? "in this chat" : "collected by you";
    const cells = [];
    if (c.lost + c.dead) cells.push([c.lost + c.dead, "lost more than half"]);
    if (c.dead) cells.push([c.dead, "worth nothing now"]);
    if (c.up) cells.push([c.up, c.up === 1 ? "is up" : "are up"]);
    if (cells.length < 3 && c.down) cells.push([c.down, c.down === 1 ? "is down" : "are down"]);
    if (cells.length < 3 && c.even) cells.push([c.even, "about even"]);
    const stats = cells.slice(0, 3).map((x) => `<div><div class="n num">${x[0]}</div><div class="l">${x[1]}</div></div>`).join("");
    const own = s.wallet
      ? `<div class="own-card"><div class="t">Your own money</div>You bought ${s.wallet.bought} of these ${s.tips} tips. You put in <span class="num">${F.usd(s.wallet.in_usd)}</span> and have <span class="num ${s.wallet.back_usd < s.wallet.in_usd ? "loss" : "gain"}">${F.usd(s.wallet.back_usd)}</span> back, sold or still held.</div>`
      : "";
    const rows = S.receipts.map((r) => {
      const st = TONE[r.state];
      const second = r.sell === "none" ? `<span class="chip loss">can't be sold</span>` : r.state === "new" ? `<span class="chip">tracking</span>` : `<div class="of num">${F.pct(r.change_pct)}</div>`;
      return `<li><button class="row" data-act="receipt" data-id="${e(r.id)}">
        ${tokenAvatar(r.token)}
        <span><span class="name">${e(r.token.symbol)}</span><span class="sub">${F.when(r.tipped_at)} · ${F.ago(r.tipped_at, S.as_of)}</span></span>
        <span class="right"><div class="amt num ${st}">${F.usd(r.value_usd)}</div>${second}</span>
      </button></li>`;
    }).join("");
    return `
      <div class="who">${avatar(s, true)}<div><h1>${e(s.title)}</h1><div class="sub">${kind} · ${F.plural(s.tips, "tip", "tips")} ${via} since ${F.day(s.first_at)}</div></div></div>
      <div class="verdict">
        <div class="q">$100 on ${s.tips === 1 ? "this tip" : "each of these " + s.tips + " tips"} would be</div>
        <div class="a"><span class="now num ${tone}">${F.usd(s.value_usd)}</span><span class="of num">of ${F.usd(s.staked_usd)}</span><span class="chip ${tone}">${F.pct(change)}</span></div>
      </div>
      <div class="bars">${C.bars(s.bars)}<div class="cap">One bar per tip, oldest first: what its $100 is worth today. The dashed line is the $100 you started with.</div></div>
      <div class="stats">${stats}</div>
      ${own}
      <div class="band"></div>
      <div class="h">Receipts</div>
      <ul class="rows">${rows}</ul>
      <div class="band"></div>
      ${foot()}`;
  }

  /* ---------- one receipt ---------- */
  const SELL = {
    easy: ["ok", "Yes, easily", "Selling $100 of it would barely move the price."],
    discount: ["warn", "Yes, at a small loss", "The pot of money behind it is small, so your own sale pushes the price down."],
    hard: ["warn", "Only at a heavy loss", "There is very little money behind it. Selling even $100 drops the price sharply."],
    none: ["bad", "No, not really", "Almost no money is left on the other side of the trade."],
    quiet: ["bad", "Not right now", "Nobody has traded it in the last 24 hours. Until someone does, it counts as $0."],
  };
  const VIA = { forward: "forwarded by you", guest: "checked in chat", group: "caught in the group", paste: "added by you", auto: "top of Coingecko's trending list at that hour" };

  function fact(icon, title, note) {
    return `<div class="fact"><span class="ic-${icon}">${icon === "none" ? I.dot : I[icon]}</span><div><div class="t">${title}</div>${note ? `<div class="d">${note}</div>` : ""}</div></div>`;
  }

  function facts(R) {
    const f = R.facts, out = [];
    const age = R.now.at - f.first_seen_at;
    if (f.launchpad && !f.launchpad.completed) out.push(fact("warn", `Still on its launchpad, ${Math.round(f.launchpad.graduation_percentage)}% of the way to open trading`, "A launchpad is where brand-new tokens start. Price and sell estimates are rough at this stage."));
    out.push(fact(age < 3 * 86400 ? "warn" : "none", `Trading for ${age > 180 * 86400 ? "at least " : ""}${F.span(age)}`, age < 3 * 86400 ? "Brand-new tokens fail far more often than older ones." : ""));
    if (f.holders !== null) out.push(fact(f.holders < 200 ? "warn" : "none", `${F.plural(f.holders, "wallet holds", "wallets hold")} it`, ""));
    if (f.top10_pct !== null) out.push(fact(f.top10_pct >= 50 ? "warn" : "none", `The 10 biggest wallets hold ${Math.round(f.top10_pct)}%`, f.top10_pct >= 50 ? "If a few of them sell, the price falls hard. The count includes exchange and pool wallets." : "The count includes exchange and pool wallets."));
    if (f.dev_pct !== null) out.push(fact(f.dev_pct >= 10 ? "warn" : "none", f.dev_pct >= 0.05 ? `Its creator still holds ${F.pct(f.dev_pct).replace("+", "")}` : "Its creator holds none of it now", ""));
    const chain = f.chain ? `Read from Solana ${F.ago(f.chain.checked_at, R.now.at)}.` : "";
    if (f.mint_authority === "no") out.push(fact("ok", "No one can create more of it", chain));
    else if (f.mint_authority === "yes") out.push(fact("bad", "Its creator can create more at any time", "New tokens would make yours worth less. " + chain));
    if (f.freeze_authority === "no") out.push(fact("ok", "No one can freeze it in your wallet", ""));
    else if (f.freeze_authority === "yes") out.push(fact("bad", "It can be frozen in your wallet", "A frozen token can't be sold or moved."));
    (f.chain && f.chain.flags || []).forEach((x) => {
      if (x.kind === "permanent_delegate") out.push(fact("bad", "Its issuer can move or burn it in any wallet", "This is built into the token itself."));
      if (x.kind === "transfer_fee") out.push(fact("warn", `A fee of ${x.percent}% is taken on every transfer`, "It comes out of what you send or sell."));
      if (x.kind === "transfer_hook") out.push(fact("warn", "Every transfer runs extra code set by the issuer", "That code can block a sale."));
    });
    if (f.gt_score !== null) out.push(fact("none", `GeckoTerminal score: ${Math.round(f.gt_score)} of 100`, "GeckoTerminal's own rating of the pool, trading, age, info and holders."));
    return out.join("");
  }

  /* How close to the tip its price is: the close of the last full minute before the tip's own minute.
     Receipts filed before that rule carry the price of the tip's minute. */
  function thenNote(R) {
    if (R.then.basis !== "minute_candle") return "";
    const minute = R.tipped_at - (R.tipped_at % 60);
    if (R.then.at >= minute) return "The price in the minute of the post.";
    if (R.then.at === minute - 60) return "The last trade before the post, in the minute before it.";
    return `The last trade before the post, ${F.span(R.tipped_at - R.then.at)} before it.`;
  }

  function receipt(R) {
    const tone = TONE[R.state];
    const isNew = R.state === "new";
    const quiet = R.sell.state === "none" && R.sell.other_side_usd >= 10;   /* no trades in 24 hours, money still in the pool */
    const sell = SELL[quiet ? "quiet" : R.sell.state];
    const banners = [];
    if (isNew) banners.push(["info", "Tracking starts now. Come back in a day to see how this pick is doing."]);
    if (R.then.basis === "first_trade") banners.push(["info", R.then.at <= R.tipped_at
      ? "Trading in this token began in the minute the tip was posted. Counted from its first trade."
      : `Nobody had traded this token yet when the tip was posted. Counted from the first trade, ${F.span(R.then.at - R.tipped_at)} later.`]);
    if (R.facts.launchpad && !R.facts.launchpad.completed) banners.push(["warn", "This token hasn't left its launchpad yet. Most never do."]);
    const quotes = R.sell.quotes.map((q) => `<div class="quote"><span class="k">Sell ${F.usd(q.sell_usd)} of it</span><span class="v">get about ${F.usd(q.get_usd)}</span></div>`).join("");
    const peak = R.peak && R.peak.value_usd > R.stake.usd * 1.15
      ? `<div class="peak">Best moment to sell: <b class="num">${F.usd(R.peak.value_usd)}</b>, about ${F.span(R.peak.at - R.tipped_at)} after the tip.${R.stake.value_usd < R.peak.value_usd * 0.5 ? " It didn't last." : ""}</div>`
      : R.series && R.series.length > 2 && !isNew ? `<div class="peak">It never traded more than 15% above the tip price.</div>` : `<div style="height:14px"></div>`;
    const why = R.state === "dead" && quiet
      ? "Nobody has traded it in the last 24 hours, so it counts as $0 until someone does."
      : R.state === "dead"
      ? "There is almost no money left to sell into, so the tokens can't be turned back into dollars."
      : "What you would get by selling today, after the price drop your own sale would cause.";
    const wallet = R.wallet
      ? `<div class="banner info" style="margin:0 16px 12px">${I.info}<div>You bought this one: <span class="num">${F.usd(R.wallet.in_usd)}</span> in, <span class="num">${F.usd(R.wallet.back_usd)}</span> back so far, sold or still held.</div></div>`
      : "";
    return `
      ${banners.map((b) => `<div class="banner ${b[0] === "info" ? "info" : ""}">${b[0] === "info" ? I.info : I.warn}<div>${b[1]}</div></div>`).join("")}
      <article class="slip">
        <div class="slip-head"><span>Receipt</span><span>No. ${String(R.no).padStart(4, "0")}</span></div>
        <div class="from">
          <div class="l">${R.source.kind === "self" ? "Your own pick" : R.source.kind === "list" ? "Picked from" : "Tip from"}</div>
          <button class="who-name" data-act="source" data-id="${e(R.source.id)}">${e(R.source.kind === "self" ? "You" : R.source.title)}</button>
          <div class="when">${F.whenLong(R.tipped_at)} · ${VIA[R.via] || ""}</div>
        </div>
        <div class="cut"></div>
        <div class="tok">
          ${tokenAvatar(R.token)}
          <div><div class="sym">${e(R.token.symbol)}</div>${R.token.nsfw ? "" : `<div class="nm">${e(R.token.name)}</div>`}</div>
          <button class="addr" data-act="copy" data-text="${e(R.token.address)}">${e(F.shortAddr(R.token.address))}${I.copy}</button>
        </div>
        <div class="cut"></div>
        <div class="kvs">
          <div class="kv"><span class="k">${isNew ? "Price when added" : "Price when tipped"}</span><span class="v">${F.price(R.then.price_usd)}</span></div>
          <div class="kv"><span class="k">Price now</span><span class="v">${F.price(R.now.price_usd)}</span></div>
          ${isNew ? "" : `<div class="kv"><span class="k">Change</span><span class="v ${tone}">${F.pct(R.change_pct)}</span></div>`}
          ${thenNote(R) ? `<div class="kv-note">${thenNote(R)}</div>` : ""}
        </div>
        <div class="cut"></div>
        ${isNew ? `<div class="outcome"><div class="l">$100 put in now is being tracked</div><div class="why">The receipt will show what it's worth each time you open it.</div></div><div style="height:12px"></div>` : `
        <div class="outcome">
          <div class="l">$100 put in at the tip</div>
          <div class="line"><span class="then">$100</span>${I.arrow.replace("<svg", '<svg class="arrow"')}<span class="now ${tone}">${F.usd(R.stake.value_usd)}</span></div>
          <div class="why">${why}</div>
        </div>
        <div class="spark">${C.spark(R.series, R.then.price_usd, R.state)}<div class="cap"><span>tip, ${F.day(R.tipped_at)}</span><span>now</span></div></div>
        ${peak}`}
      </article>
      ${wallet}
      <div class="h on-band">Can you sell it today?</div>
      <section class="card">
        <div class="state"><span class="ic-${sell[0]}">${I[sell[0]]}</span><div><div class="t">${sell[1]}</div><div class="d">${sell[2]}</div></div></div>
        ${quotes}
        <div class="quote"><span class="k">Money on the other side</span><span class="v">${F.usdRound(R.sell.other_side_usd)}</span></div>
        <div class="quote"><span class="k">Last 24 hours</span><span class="v">${F.count(R.sell.h24.buys)} buys · ${F.count(R.sell.h24.sells)} sells</span></div>
        <div class="explain">You sell into a shared pot of money called a pool. The smaller the pot, the more your own sale drops the price. Estimate by Receipts from the balances of the largest pool${R.sell.pool ? " (" + e(R.sell.pool.name) + ")" : ""}; trading fees not included.</div>
      </section>
      <div class="h on-band">What to know about this token</div>
      <section class="card">${facts(R)}</section>
      ${R.seal.state === "off" ? "" : `<div class="h on-band">Proof</div>
      <section class="card">${proof(R)}</section>`}
      ${foot("This shows what happened. It can't tell you what will. ")}`;
  }

  /* ---------- loading, errors ---------- */
  function loadingReceipt(text) {
    return `
      <article class="slip">
        <div class="slip-head"><span>Receipt</span><span>&nbsp;</span></div>
        <div class="from"><span class="sk h12 w30"></span><span class="sk h22 w60" style="margin-top:8px"></span><span class="sk h12 w45" style="margin-top:9px"></span></div>
        <div class="cut"></div>
        <div class="tok"><span class="ava sk" style="border-radius:50%"></span><div><span class="sk h16 w30"></span><span class="sk h12 w60" style="margin-top:6px"></span></div><span></span></div>
        <div class="cut"></div>
        <div class="kvs"><div class="kv"><span class="sk h16 w45"></span><span class="sk h16 w30"></span></div><div class="kv"><span class="sk h16 w30"></span><span class="sk h16 w30"></span></div><div class="kv"><span class="sk h16 w30"></span><span class="sk h16 w30" style="width:18%"></span></div></div>
        <div class="cut"></div>
        <div class="outcome"><span class="sk h12 w45"></span><span class="sk h34 w60" style="margin-top:8px"></span></div>
        <div class="spark"><span class="sk h64"></span></div><div style="height:16px"></div>
      </article>
      <div class="loading-note">${e(text || "Looking up the price at the moment of the tip…")}</div>`;
  }
  function loadingList() {
    const row = `<li><div class="row"><span class="ava sk"></span><span><span class="sk h16 w45"></span><span class="sk h12 w60" style="margin-top:7px"></span></span><span class="right"><span class="sk h16" style="width:54px"></span></span></div></li>`;
    return `<div class="top"><div class="brand">${I.mark}<span>Receipts</span></div></div>
      <div class="lead"><span class="sk h12 w45"></span><span class="sk h22 w80" style="margin-top:10px"></span><span class="sk h22 w60" style="margin-top:6px"></span></div>
      <div class="band"></div><div class="h">Who you listen to</div><ul class="rows">${row}${row}${row}${row}</ul>`;
  }
  function statePage(o) {
    return `<div class="state-page"><div class="mark">${I.mark}</div><h1>${o.title}</h1><p>${o.text}</p>${o.box ? `<div class="mono-box">${e(o.box)}</div>` : ""}${o.more ? `<p>${o.more}</p>` : ""}</div>`;
  }
  const STATES = {
    error: () => statePage({ title: "Couldn't load the prices", text: "The price data didn't answer in time. Your receipts are saved and nothing is lost.", more: "Check your connection and try again in a moment." }),
    notfound: (input) => statePage({ title: "No trades found for this token", text: "It's a valid Solana address, but no exchange pool trades it yet, so there is no price to record.", box: input, more: "If the token has only just launched, try again in a few minutes." }),
    notsolana: (input) => statePage({ title: "That's not a Solana token", text: "This looks like an address from another network. Receipts works with Solana tokens for now.", box: input, more: "A Solana address is 32 to 44 letters and digits and doesn't start with 0x." }),
    wallet_not_token: (input) => statePage({ title: "That's a wallet, not a token", text: "This address belongs to a person's wallet. A tip needs the address of the token itself.", box: input, more: "To see what you bought yourself, add it under “Did you buy any of these?” instead." }),
    stale: () => statePage({ title: "This link has expired", text: "Open Receipts again from the bot to see the current page." }),
  };

  /* ---------- sheets ---------- */
  function sheetAdd(st) {
    st = st || {};
    return `<div class="grab"></div><h2>Add a tip</h2>
      <p>Paste a Solana token address or a link to the token.</p>
      <input class="field${st.error ? " bad" : ""}" id="add-input" inputmode="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Token address or link" value="${e(st.value || "")}">
      ${st.error ? `<div class="field-note bad">${e(st.error)}</div>` : `<div class="field-note">Links from pump.fun, DEX Screener, GeckoTerminal, Birdeye, Jupiter and Solscan work too.</div>`}
      <button class="btn" data-act="add-go"${st.busy ? " disabled" : ""}>${st.busy ? "Checking…" : "Make a receipt"}</button>
      <p style="font-size:13px;margin-top:14px">Did the tip come from someone else? <b>Forward their message to the bot</b> instead, and the receipt will carry their name and the original time.</p>`;
  }
  function sheetWallet(st) {
    st = st || {};
    return `<div class="grab"></div><h2>Did you buy any of these?</h2>
      <p>Add your Solana wallet address and Receipts will show, next to each tip, how much you put in and what you have back.</p>
      <input class="field${st.error ? " bad" : ""}" id="wallet-input" inputmode="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Your wallet address" value="${e(st.value || "")}">
      ${st.error ? `<div class="field-note bad">${e(st.error)}</div>` : `<div class="field-note">Only the public address, the one you'd give someone to receive tokens. Receipts can look, it can never move anything. <b style="color:var(--text);font-weight:600">Never type a seed phrase here or anywhere else.</b></div>`}
      <button class="btn" data-act="wallet-go"${st.busy ? " disabled" : ""}>${st.busy ? "Reading your trades…" : "Show my result"}</button>
      ${st.has ? `<button class="btn quiet" data-act="wallet-remove">Remove my wallet</button>` : ""}`;
  }
  function proof(R) {
    return R.seal.state === "sealed"
      ? `<button class="proof" data-act="seal">${I.seal.replace("<svg", '<svg class="seal"')}<span><div class="t">Sealed on Solana</div><div class="d">${F.when(R.seal.at)} · can't be changed since</div></span>${I.chevRight.replace("<svg", '<svg class="go"')}</button>`
      : `<div class="proof">${I.seal.replace("<svg", '<svg class="seal" style="color:var(--hint)"')}<span><div class="t">Sealing on Solana…</div><div class="d">Usually takes under a minute</div></span><span></span></div>`;
  }
  function sheetSeal(R, verify) {
    const s = R.seal;
    const net = s.cluster === "devnet" ? "Solana devnet (test network)" : "Solana mainnet";
    const res = verify === "ok"
      ? `<div class="result">${I.ok}<div><b>It matches.</b> This receipt is exactly as it was on ${F.whenLong(s.at)}.</div></div>`
      : verify === "busy" ? `<div class="field-note" style="margin-top:14px">Reading the transaction from Solana…</div>`
      : verify === "bad" ? `<div class="result" style="background:var(--loss-fill)">${I.bad.replace("<svg", '<svg style="color:var(--loss)"')}<div><b>It doesn't match.</b> The receipt on screen differs from the sealed one. Please tell us through the bot.</div></div>` : "";
    return `<div class="grab"></div><h2>Sealed on Solana</h2>
      <p>When this receipt was made, its fingerprint was written into a Solana transaction. Nobody can edit the price or the time afterwards without the fingerprint giving it away, not the person who gave the tip and not us.</p>
      <div class="defs">
        <div class="def"><span class="k">Sealed</span><span class="v">${F.whenLong(s.at)}</span></div>
        <div class="def"><span class="k">Network</span><span class="v">${net}</span></div>
        <div class="def"><span class="k">Transaction</span><span class="v">${e(F.shortAddr(s.signature))}</span></div>
        <div class="def"><span class="k">Fingerprint</span><span class="v">${e(s.hash.slice(0, 16))}…${e(s.hash.slice(-8))}</span></div>
      </div>
      ${res}
      <button class="btn" data-act="seal-verify"${verify === "busy" ? " disabled" : ""}>${verify === "ok" ? "Check again" : "Check it now"}</button>
      <button class="btn quiet" data-act="seal-open">Open the transaction in Solscan</button>`;
  }
  function sheetHow() {
    return `<div class="grab"></div><h2>How this is counted</h2>
      <ul class="howlist">
        <li><div class="t">Price when tipped</div><div class="d">The last traded price before the tip was posted: the close of the last full minute before it, from the token's largest pool, so no trade made after the tip counts. For forwarded messages that's the original posting time, not the time you forwarded it.</div></li>
        <li><div class="t">$100 then, how much now</div><div class="d">We imagine $100 put in at that price and sold today. The result includes the price drop your own sale would cause. A token that can't be sold counts as $0.</div></li>
        <li><div class="t">Can you sell it</div><div class="d">An estimate from how much money sits in the largest pool. Real trades also pay a small fee and can go through several pools.</div></li>
        <li><div class="t">Best moment</div><div class="d">The highest price since the tip, from hourly candles (15-minute ones in the first three days), so its time is approximate. Nobody sells exactly there, it only shows how far the price ran before today.</div></li>
        <li><div class="t">Where the numbers come from</div><div class="d">Prices, pools, holders and token facts: Coingecko API. Who can create more of a token or freeze it: read straight from Solana. Labels like “easily” and “lost more than half” are ours.</div></li>
        <li><div class="t">What this is not</div><div class="d">A record of the past, not advice. A good track record doesn't make the next tip safe.</div></li>
      </ul>
      <button class="btn quiet" data-act="close">Close</button>`;
  }
  function sheetScopes(L) {
    const items = L.scopes.map((s) => `<button class="pick" data-act="scope" data-id="${e(s.id)}"><span>${e(s.title)}<span class="s">${s.kind === "chat" ? "Tips checked in this chat, visible to its members" : "Tips you forwarded or added yourself, visible only to you"}</span></span>${s.id === L.scope.id ? I.radio : I.radioOff.replace("<svg", '<svg style="color:var(--hint)"')}</button>`).join("");
    return `<div class="grab"></div><h2>Which tips to show</h2><div style="margin-top:10px">${items}</div>`;
  }

  window.Screens = { ledger, ledgerEmpty, source, receipt, proof, loadingReceipt, loadingList, STATES, sheetAdd, sheetWallet, sheetSeal, sheetHow, sheetScopes };
})();
