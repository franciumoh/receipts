/*
  Receipts: the data layer. Screens never fetch anything themselves, they call window.Api.

  Two back ends behind the same six calls:
  - live: the Receipts server (receipts/api.py). Every request carries the Telegram
    initData string, the server checks its signature and knows who is asking.
  - sample: js/sample-data.js, the same JSON shapes captured from real API answers.
    Used when the page is opened outside Telegram, so the demo and the screenshots work
    from a plain file with no server.
*/
(function () {
  const live = window.Tg.inTelegram && !new URLSearchParams(location.search).has("demo");
  const BASE = window.RECEIPTS_API || "/api";

  async function call(method, path, body) {
    const res = await fetch(BASE + path, {
      method,
      headers: { "content-type": "application/json", authorization: "tma " + window.Tg.initData },
      body: body ? JSON.stringify(body) : undefined,
    });
    let data = null;
    try { data = await res.json(); } catch (err) { /* an empty or broken body is handled as an error just below */ }
    if (!res.ok || !data) {
      const e = new Error((data && data.error && data.error.code) || "http_" + res.status);
      e.code = (data && data.error && data.error.code) || "unavailable";
      e.input = data && data.error && data.error.input;
      throw e;
    }
    return data;
  }

  const Live = {
    ledger: (scope) => call("GET", "/ledger?scope=" + encodeURIComponent(scope || "me")),
    source: (id) => call("GET", "/sources/" + encodeURIComponent(id)),
    receipt: (id) => call("GET", "/receipts/" + encodeURIComponent(id)),
    addTip: (text) => call("POST", "/tips", { text }),
    setWallet: (address) => call("PUT", "/wallet", { address }),
    removeWallet: () => call("DELETE", "/wallet"),
    verifySeal: (id) => call("GET", "/receipts/" + encodeURIComponent(id) + "/seal-check"),
  };

  /* ---- sample back end ---- */
  const wait = (ms) => new Promise((r) => setTimeout(r, document.documentElement.classList.contains("still") ? 0 : ms));
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const BASE58 = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
  function fail(code, input) { const e = new Error(code); e.code = code; e.input = input; return e; }

  /* Wallet results and seals aren't live, so the sample shows them only on the demo screens made for them. */
  const Sample = {
    wallet: false,
    seals: false,
    async ledger(scope) {
      await wait(350);
      const S = window.SAMPLE;
      const L = clone(S.ledgers[scope || "me"] || S.ledgers.me);
      if (!this.wallet) { L.wallet = null; L.wallet_available = false; }
      return L;
    },
    async source(id) {
      await wait(300);
      const s = window.SAMPLE.sources[id];
      if (!s) throw fail("not_found");
      const out = clone(s);
      if (!this.wallet) out.source.wallet = null;
      return out;
    },
    async receipt(id) {
      await wait(450);
      const r = window.SAMPLE.receipts[id];
      if (!r) throw fail("not_found");
      const out = clone(r);
      if (!this.wallet) out.wallet = null;
      if (!this.seals) out.seal = { state: "off" };
      return out;
    },
    async addTip(text) {
      await wait(900);
      const t = String(text || "").trim();
      const m = t.match(/[1-9A-HJ-NP-Za-km-z]{32,44}/);
      if (/^0x[0-9a-fA-F]{40}$/.test(t)) throw fail("not_solana", t);
      if (!m) throw fail("no_address", t);
      const hit = Object.values(window.SAMPLE.receipts).find((r) => r.token.address === m[0]);
      if (hit) return { receipt_id: hit.id };
      throw fail("no_pool", m[0]);
    },
    async setWallet(address) {
      await wait(1100);
      if (!BASE58.test(String(address || "").trim())) throw fail("bad_wallet", address);
      this.wallet = true;
      return { ok: true };
    },
    async removeWallet() { await wait(200); this.wallet = false; return { ok: true }; },
    async verifySeal() { await wait(1200); return { ok: true }; },
  };

  window.Api = live ? Live : Sample;
  window.Api.isSample = !live;
})();
