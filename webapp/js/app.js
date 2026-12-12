/*
  Receipts: which screen is shown when. Routing, taps, sheets.
  Screens are in screens.js, data in api.js, Telegram in tg.js.
*/
(function () {
  const S = window.Screens, Api = window.Api, Tg = window.Tg, F = window.Fmt;
  const app = document.getElementById("app");
  const qs = new URLSearchParams(location.search);
  const stack = [];           /* visited routes, for the back button */
  let sheet = null;           /* { name, state } */
  let current = null;         /* data of the screen on show */

  const ADD_ERRORS = {
    no_address: "No Solana token address found in that text.",
    not_solana: "That's an address from another network. Receipts works with Solana tokens.",
    no_pool: "No exchange trades this token yet, so there's no price to record.",
    wallet_not_token: "That's a wallet address. Paste the address of the token itself.",
    unavailable: "Couldn't reach the price data. Try again in a moment.",
  };

  function go(route, replace) {
    if (replace) stack.pop();
    stack.push(route);
    show(route);
  }
  function back() {
    if (sheet) return closeSheet();
    if (stack.length > 1) { stack.pop(); show(stack[stack.length - 1]); }
  }

  async function show(route) {
    closeSheet(true);
    Tg.back(stack.length > 1 ? back : null);
    window.scrollTo(0, 0);
    try {
      if (route.name === "ledger") {
        Tg.surface(false); Tg.main("", null);
        app.innerHTML = S.loadingList();
        const L = await Api.ledger(route.scope);
        if (stack[stack.length - 1] !== route) return;
        current = L;
        if (!L.sources.length) { app.innerHTML = S.ledgerEmpty(); }
        else app.innerHTML = S.ledger(L);
        Tg.main("Add a tip", () => openSheet("add"));
      } else if (route.name === "source") {
        Tg.surface(false); Tg.main("", null);
        app.innerHTML = S.loadingList().replace(/<div class="top">.*?<\/div><\/div>/, "");
        const P = await Api.source(route.id);
        if (stack[stack.length - 1] !== route) return;
        current = P;
        app.innerHTML = S.source(P);
      } else if (route.name === "receipt") {
        Tg.surface(true); Tg.main("", null);
        app.innerHTML = S.loadingReceipt(route.fresh ? "Looking up the token and its price right now…" : "");
        const R = await Api.receipt(route.id);
        if (stack[stack.length - 1] !== route) return;
        current = R;
        app.innerHTML = S.receipt(R);
        if (R.seal.state === "pending") watchSeal(route, R);
      } else if (route.name === "state") {
        Tg.surface(false);
        app.innerHTML = S.STATES[route.state](route.input);
        if (route.state === "error") Tg.main("Try again", () => { stack.pop(); show(stack[stack.length - 1] || { name: "ledger" }); });
        else if (stack.length > 1) Tg.main("Back to my receipts", back);
        else Tg.main("", null);
      }
    } catch (err) {
      console.error("screen failed:", route, err);
      Tg.surface(false);
      app.innerHTML = S.STATES[err.code === "not_found" ? "stale" : "error"]();
      Tg.main("Try again", () => show(route));
    }
    Tg.back(stack.length > 1 ? back : null);
  }

  /* ---------- sheets ---------- */
  function openSheet(name, state) {
    closeSheet(true);
    sheet = { name, state: state || {} };
    const scrim = document.createElement("div"); scrim.className = "scrim"; scrim.dataset.act = "close";
    const el = document.createElement("div"); el.className = "sheet"; el.id = "sheet";
    document.body.append(scrim, el);
    drawSheet();
    const input = el.querySelector("input");
    if (input && !qs.has("still")) input.focus();
  }
  function drawSheet() {
    const el = document.getElementById("sheet");
    if (!el || !sheet) return;
    const st = sheet.state;
    if (sheet.name === "add") el.innerHTML = S.sheetAdd(st);
    else if (sheet.name === "wallet") el.innerHTML = S.sheetWallet(st);
    else if (sheet.name === "seal") el.innerHTML = S.sheetSeal(current, st.verify);
    else if (sheet.name === "how") el.innerHTML = S.sheetHow();
    else if (sheet.name === "scopes") el.innerHTML = S.sheetScopes(current);
  }
  function closeSheet(quiet) {
    document.querySelectorAll(".scrim, .sheet").forEach((n) => n.remove());
    sheet = null;
    if (!quiet) Tg.haptic("tap");
  }

  /* ---------- actions ---------- */
  async function addTip() {
    const value = (document.getElementById("add-input") || {}).value || "";
    if (!value.trim()) return;
    sheet.state = { value, busy: true }; drawSheet();
    try {
      const res = await Api.addTip(value);
      Tg.haptic("ok");
      closeSheet(true);
      go({ name: "receipt", id: res.receipt_id, fresh: true });
    } catch (err) {
      /* A rejected input is an expected answer and is shown under the field; anything else is a real failure. */
      if (!ADD_ERRORS[err.code] || err.code === "unavailable") console.error("add tip failed:", err);
      Tg.haptic("bad");
      if (!sheet) return;
      sheet.state = { value, error: ADD_ERRORS[err.code] || ADD_ERRORS.unavailable }; drawSheet();
    }
  }
  async function setWallet() {
    const value = (document.getElementById("wallet-input") || {}).value || "";
    if (!value.trim()) return;
    sheet.state = { value, busy: true }; drawSheet();
    try {
      await Api.setWallet(value.trim());
      Tg.haptic("ok");
      closeSheet(true);
      show(stack[stack.length - 1]);
    } catch (err) {
      if (err.code !== "bad_wallet") console.error("wallet failed:", err);
      Tg.haptic("bad");
      if (!sheet) return;
      sheet.state = { value, error: err.code === "bad_wallet" ? "That doesn't look like a Solana wallet address." : "Couldn't read this wallet's trades. Try again in a moment." }; drawSheet();
    }
  }
  async function verifySeal() {
    sheet.state = { verify: "busy" }; drawSheet();
    try {
      const res = await Api.verifySeal(current.id);
      if (!sheet) return;
      sheet.state = { verify: res.ok ? "ok" : "bad" }; Tg.haptic(res.ok ? "ok" : "bad");
    } catch (err) {
      console.error("seal check failed:", err);
      if (!sheet) return;
      sheet.state = {};
    }
    drawSheet();
  }
  /* A seal lands within a minute or so: ask for the receipt again now and then, and swap in the Proof card once it's sealed. */
  function watchSeal(route, R, tries = 0) {
    setTimeout(async () => {
      if (stack[stack.length - 1] !== route || current !== R) return;
      try {
        const fresh = await Api.receipt(route.id);
        if (stack[stack.length - 1] !== route || current !== R) return;
        if (fresh.seal.state === "sealed") {
          R.seal = fresh.seal;
          const card = app.querySelector(".proof");
          if (card) card.outerHTML = S.proof(R);
          return;
        }
        if (fresh.seal.state !== "pending") return;
      } catch (err) {
        console.error("seal refresh failed:", err);
      }
      if (tries < 36) watchSeal(route, R, tries + 1);
    }, 5000);
  }
  function solscan(sig, cluster) { return "https://solscan.io/tx/" + sig + (cluster === "devnet" ? "?cluster=devnet" : ""); }

  document.addEventListener("click", (ev) => {
    const ext = ev.target.closest("a[data-ext]");
    if (ext) { ev.preventDefault(); Tg.openLink(ext.href); return; }
    const t = ev.target.closest("[data-act]");
    if (!t) return;
    ev.preventDefault();
    const act = t.dataset.act;
    if (act === "source") { Tg.haptic("tap"); go({ name: "source", id: t.dataset.id }); }
    else if (act === "receipt") { Tg.haptic("tap"); go({ name: "receipt", id: t.dataset.id }); }
    else if (act === "scopes") openSheet("scopes");
    else if (act === "scope") { closeSheet(true); stack.length = 0; go({ name: "ledger", scope: t.dataset.id }); }
    else if (act === "how") openSheet("how");
    else if (act === "wallet") openSheet("wallet", { has: !!(current && current.wallet) });
    else if (act === "wallet-go") setWallet();
    else if (act === "wallet-remove") Api.removeWallet().then(() => { closeSheet(true); show(stack[stack.length - 1]); });
    else if (act === "add-go") addTip();
    else if (act === "seal") openSheet("seal");
    else if (act === "seal-verify") verifySeal();
    else if (act === "seal-open") Tg.openLink(solscan(current.seal.signature, current.seal.cluster));
    else if (act === "example") { stack.length = 0; go({ name: "ledger", scope: "example" }); }
    else if (act === "close") closeSheet();
    else if (act === "copy") {
      const text = t.dataset.text;
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(() => Tg.haptic("ok"), (err) => console.error("copy failed:", err));
    }
  });
  document.addEventListener("click", (ev) => {
    const bar = ev.target.closest("rect[data-r]");
    if (bar) go({ name: "receipt", id: bar.dataset.r });
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter" || !sheet) return;
    if (sheet.name === "add") addTip();
    if (sheet.name === "wallet") setWallet();
  });
  /* A token picture that doesn't load turns back into its monogram. Load errors don't bubble, hence capture. */
  document.addEventListener("error", (ev) => {
    const img = ev.target;
    if (img instanceof HTMLImageElement && img.dataset.mono !== undefined) img.parentNode.textContent = img.dataset.mono;
  }, true);

  /* ---------- start ---------- */
  function firstRoute() {
    /* Links from the bot: r_<receipt>, s_<source>, c_<chat ledger>, example. */
    const p = Tg.startParam;
    if (/^r_/.test(p)) return [{ name: "ledger" }, { name: "receipt", id: p }];
    if (/^s_/.test(p)) return [{ name: "ledger" }, { name: "source", id: p }];
    if (/^c_/.test(p)) return [{ name: "ledger", scope: p }];
    if (p === "example") return [{ name: "ledger", scope: "example" }];
    return [{ name: "ledger" }];
  }

  Tg.start();
  /* Outside Telegram the page runs on sample data: every screen says so. */
  if (Api.isSample) {
    const at = window.SAMPLE.ledgers.me.as_of;
    app.insertAdjacentHTML("beforebegin", `<div class="sample-note">Sample data: real prices captured on ${F.day(at)} ${new Date(at * 1000).getFullYear()}, `
      + `made-up channels and people. Live receipts: <a href="https://t.me/${encodeURIComponent(window.RECEIPTS_BOT)}">@${F.esc(window.RECEIPTS_BOT)}</a> in Telegram.</div>`);
  }
  window.App = { go, back, openSheet, show, stack, firstRoute, setSheetState(st) { if (sheet) { sheet.state = st; drawSheet(); } } };
  if (window.Demo && window.Demo.wants()) window.Demo.run();
  else { const r = firstRoute(); r.slice(0, -1).forEach((x) => stack.push(x)); go(r[r.length - 1]); }
})();
