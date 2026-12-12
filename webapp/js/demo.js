/*
  Receipts: opening any screen or state directly, for design review and screenshots.
  Works only on sample data:  index.html?demo=<name>&theme=light|dark&still=1&scroll=<px>

  Names: ledger, ledger-wallet, ledger-chat, ledger-empty, ledger-loading,
         source, source-good, source-wallet,
         receipt-lost, receipt-dead, receipt-up, receipt-new, receipt-wallet, receipt-loading,
         sheet-add, sheet-add-error, sheet-wallet, sheet-seal, sheet-seal-ok, sheet-how, sheet-scopes,
         error, notfound, notsolana, wallet-not-token
*/
(function () {
  const qs = new URLSearchParams(location.search);
  const name = qs.get("demo");
  const settle = () => new Promise((r) => setTimeout(r, 60));

  async function open(route, before) {
    const A = window.App;
    A.stack.length = 0;
    (before || []).forEach((r) => A.stack.push(r));
    A.stack.push(route);
    await A.show(route);
    await settle();
  }

  async function run() {
    const A = window.App, D = window.SAMPLE.demo, S = window.Screens, app = document.getElementById("app");
    const L = { name: "ledger" };
    const src = (id) => ({ name: "source", id });
    const rec = (id) => ({ name: "receipt", id });
    switch (name) {
      case "ledger": await open(L); break;
      case "ledger-wallet": window.Api.wallet = true; await open(L); break;
      case "ledger-chat": await open({ name: "ledger", scope: "c_weekend" }); break;
      case "ledger-empty": await open({ name: "ledger", scope: "empty" }); break;
      case "ledger-loading": window.Tg.surface(false); app.innerHTML = S.loadingList(); break;
      case "source": await open(src(D.source_bad), [L]); break;
      case "source-good": await open(src(D.source_good), [L]); break;
      case "source-wallet": window.Api.wallet = true; await open(src(D.source_wallet), [L]); break;
      case "receipt-lost": await open(rec(D.lost), [L, src(D.source_bad)]); break;
      case "receipt-dead": await open(rec(D.dead), [L, src(D.source_bad)]); break;
      case "receipt-up": await open(rec(D.up), [L, src(D.source_bad)]); break;
      case "receipt-new": await open(rec(D.fresh), [L]); break;
      case "receipt-wallet": window.Api.wallet = true; await open(rec(D.wallet), [L, src(D.source_wallet)]); break;
      case "receipt-loading": A.stack.push(L, rec(D.lost)); window.Tg.surface(true); window.Tg.back(A.back); app.innerHTML = S.loadingReceipt(); break;
      case "sheet-add": await open(L); A.openSheet("add"); break;
      case "sheet-add-error": await open(L); A.openSheet("add", { value: "0x6982508145454Ce325dDbE47a25d4ec3d2311933", error: "That's an address from another network. Receipts works with Solana tokens." }); break;
      case "sheet-wallet": await open(L); A.openSheet("wallet"); break;
      case "sheet-seal": window.Api.seals = true; await open(rec(D.lost), [L]); A.openSheet("seal"); break;
      case "sheet-seal-ok": window.Api.seals = true; await open(rec(D.lost), [L]); A.openSheet("seal", { verify: "ok" }); break;
      case "sheet-how": await open(L); A.openSheet("how"); break;
      case "sheet-scopes": await open(L); A.openSheet("scopes"); break;
      case "error": await open({ name: "state", state: "error" }, [L]); break;
      case "notfound": await open({ name: "state", state: "notfound", input: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" }, [L]); break;
      case "notsolana": await open({ name: "state", state: "notsolana", input: "0x6982508145454Ce325dDbE47a25d4ec3d2311933" }, [L]); break;
      case "wallet-not-token": await open({ name: "state", state: "wallet_not_token", input: "7VqapKveFwLGkup5hycheaLLkmkrfS83yLp5r8L4A7ET" }, [L]); break;
      default: await open(L);
    }
    const y = Number(qs.get("scroll") || 0);
    if (y) window.scrollTo(0, y);
    document.documentElement.dataset.ready = "1";
  }

  window.Demo = { wants: () => !!name && !window.Tg.inTelegram, run };
})();
