// End-to-end check of the mini app on the real server with live market data.
//   uv sync && node tests/e2e/run.mjs [folder for screenshots] [--seal]
// --seal: receipts are sealed on Solana devnet, paid by the devnet key in SOLANA_SEAL_SECRET.
// Starts tests/e2e/serve.py on 127.0.0.1, opens the app in headless Chrome with a temporary profile
// and a stand-in for Telegram.WebApp, checks each screen against the API, saves 390x844 screenshots,
// then stops both and deletes the profile and the database. Needs Node 22+ and Google Chrome.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const SEAL = process.argv.includes("--seal");
const OUT = process.argv.slice(2).find((a) => !a.startsWith("--")) || join(REPO, "data", "e2e");
const PORT = 8765;
const CDP_PORT = 9392;
const CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const BASE = `http://127.0.0.1:${PORT}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const work = mkdtempSync(join(tmpdir(), "receipts-e2e-"));
mkdirSync(OUT, { recursive: true });
let server, chrome, ws;
let failed = 0, n = 0;

async function check(name, fn) {
  n++;
  try { if (!(await fn())) throw new Error("condition not met"); console.log("  ok  ", name); }
  catch (e) { failed++; console.log("  FAIL", name, "-", e.message); }
}

async function cleanUp() {
  if (ws) ws.close();
  if (chrome) { chrome.kill(); await new Promise((r) => (chrome.exitCode !== null ? r() : chrome.once("exit", r))); }
  if (server && server.exitCode === null) {
    server.kill("SIGTERM");
    const done = await Promise.race([new Promise((r) => server.once("exit", () => r(true))), sleep(10000).then(() => false)]);
    if (!done) server.kill("SIGKILL");
  }
  rmSync(work, { recursive: true, force: true });
}

try {
  // ---------- the server ----------
  server = spawn(join(REPO, ".venv", "bin", "python"), ["-m", "tests.e2e.serve", "--port", String(PORT), "--db", join(work, "e2e.db"), ...(SEAL ? ["--seal"] : [])],
    { cwd: REPO, stdio: ["ignore", "pipe", "inherit"] });
  const firstLine = new Promise((res, rej) => {
    createInterface({ input: server.stdout }).once("line", res);
    server.once("exit", (code) => rej(new Error("server exited with " + code)));
  });
  const run = JSON.parse(await Promise.race([firstLine, sleep(240000).then(() => { throw new Error("server not ready in 4 minutes"); })]));
  console.log("server ready, tips filed from the live trending list");

  // ---------- Chrome ----------
  chrome = spawn(CHROME, ["--headless=new", `--user-data-dir=${join(work, "chrome")}`, `--remote-debugging-port=${CDP_PORT}`,
    "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-background-networking", "--disable-sync",
    "--mute-audio", "--hide-scrollbars", "--host-resolver-rules=MAP telegram.org 127.0.0.1", "about:blank"], { stdio: "ignore" });
  let target;
  for (let i = 0; i < 50 && !target; i++) {
    await sleep(200);
    try { target = (await (await fetch(`http://127.0.0.1:${CDP_PORT}/json`)).json()).find((t) => t.type === "page"); } catch { /* still starting */ }
  }
  if (!target) throw new Error("Chrome did not open its debugging port");
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0;
  const waits = new Map(), logs = [];
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && waits.has(msg.id)) { const { res, rej } = waits.get(msg.id); waits.delete(msg.id); msg.error ? rej(new Error(msg.error.message)) : res(msg.result); }
    if (msg.method === "Runtime.consoleAPICalled") logs.push(`console.${msg.params.type}: ` + msg.params.args.map((a) => a.value ?? a.description ?? "").join(" "));
    if (msg.method === "Runtime.exceptionThrown") logs.push("exception: " + (msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text));
    if (msg.method === "Log.entryAdded") logs.push(`log.${msg.params.entry.level}: ${msg.params.entry.text} ${msg.params.entry.url || ""}`);
  };
  const cdp = (method, params = {}) => new Promise((res, rej) => { waits.set(++id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
  const js = async (expression) => {
    const r = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const until = async (cond, ms = 90000) => { for (let t = 0; t < ms; t += 150) { if (await js(cond).catch(() => false)) return true; await sleep(150); } return false; };
  const shot = async (name, scroll = 0) => {
    await until(`[...document.images].every((i) => i.complete)`, 10000);
    await js(`window.scrollTo(0, ${scroll}); true`);
    await sleep(250);
    const r = await cdp("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(OUT, name + ".png"), Buffer.from(r.data, "base64"));
  };
  const open = async (query) => { await cdp("Page.navigate", { url: `${BASE}/?still=1${query}` }); await sleep(300); };
  const text = () => js("document.body.innerText");
  const api = (path) => js(`fetch("/api${path}", { headers: { authorization: "tma " + Telegram.WebApp.initData } }).then((r) => r.json())`);

  await cdp("Page.enable"); await cdp("Runtime.enable"); await cdp("Log.enable");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  // Telegram.WebApp as the mini app sees it inside Telegram: signed initData, the light or dark theme
  // (?theme=dark), the native main and back buttons recorded instead of drawn.
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: `(() => {
    const dark = new URLSearchParams(location.search).get("theme") === "dark";
    const theme = dark
      ? { "bg-color": "#000000", "secondary-bg-color": "#1c1c1d", "section-bg-color": "#2c2c2e", "text-color": "#ffffff", "hint-color": "#98989e",
          "subtitle-text-color": "#98989e", "section-header-text-color": "#8d8e93", "link-color": "#3e88f7", "button-color": "#3e88f7",
          "button-text-color": "#ffffff", "section-separator-color": "#545458", "bottom-bar-bg-color": "#1d1d1d" }
      : { "bg-color": "#ffffff", "secondary-bg-color": "#efeff4", "section-bg-color": "#ffffff", "text-color": "#000000", "hint-color": "#8e8e93",
          "subtitle-text-color": "#8e8e93", "section-header-text-color": "#6d6d72", "link-color": "#007aff", "button-color": "#007aff",
          "button-text-color": "#ffffff", "section-separator-color": "#c8c7cc", "bottom-bar-bg-color": "#ffffff" };
    const paint = () => { const r = document.documentElement; if (!r) return false; for (const k in theme) r.style.setProperty("--tg-theme-" + k, theme[k]); return true; };
    if (!paint()) new MutationObserver((m, o) => { if (paint()) o.disconnect(); }).observe(document, { childList: true });
    const handlers = {};
    window.__tg = { main: { text: "", visible: false }, back: false, fire: (name) => (handlers[name] || []).forEach((f) => f()) };
    window.Telegram = { WebApp: {
      initData: ${JSON.stringify(run.init_data)}, initDataUnsafe: { user: ${JSON.stringify(run.user)} },
      version: "9.0", platform: "ios", colorScheme: dark ? "dark" : "light",
      isVersionAtLeast: () => true, ready() {}, expand() {},
      onEvent(name, fn) { (handlers[name] = handlers[name] || []).push(fn); },
      setHeaderColor() {}, setBackgroundColor() {}, setBottomBarColor() {},
      MainButton: { setParams(p) { window.__tg.main = { text: p.text, visible: !!p.is_visible }; }, hide() { window.__tg.main.visible = false; }, show() { window.__tg.main.visible = true; } },
      BackButton: { show() { window.__tg.back = true; }, hide() { window.__tg.back = false; } },
      HapticFeedback: { impactOccurred() {}, notificationOccurred() {}, selectionChanged() {} },
      openLink(u) { window.__tg.opened = u; }, openTelegramLink(u) { window.__tg.opened = u; },
    } };
  })();` });

  // ---------- my ledger ----------
  await open("");
  await check("ledger: live data, the forwarded tip's channel is listed", async () => (await until(`document.querySelectorAll(".rows [data-act=source]").length === 1`)) && (await text()).includes("Test Channel"));
  const L = await api("/ledger?scope=me");
  await check("ledger: totals on screen are the API's", async () => {
    const t = await text();
    return L.totals.tips === 1 && t.includes(await js(`Fmt.usd(${L.totals.value_usd})`));
  });
  await check("ledger: the wallet row is hidden while wallet results are off", async () => !(await js(`!!document.querySelector("[data-act=wallet]")`)));
  await check("ledger: main button is Add a tip", async () => (await js("window.__tg.main")).text === "Add a tip");
  await check("ledger: a long name stays on one line and ends in an ellipsis", async () => js(`(() => {
    const n = document.querySelector(".rows [data-act=source] .name");
    return n.innerText === ${JSON.stringify(run.channel)} && n.scrollWidth > n.clientWidth && getComputedStyle(n).textOverflow === "ellipsis"; })()`));
  await shot("01-ledger");

  // ---------- the source ----------
  await open(`&open=${run.source}`);
  await check("source: its record and the receipt row", async () => until(`document.querySelectorAll("[data-act=receipt]").length === 1 && !!document.querySelector(".bars")`));
  await check("source: back button shown", async () => js("window.__tg.back === true"));
  await check("source: the whole long name, tags shown as text", async () => js(`(() => {
    const h = document.querySelector(".who h1");
    return h.innerText === ${JSON.stringify(run.channel)} && h.scrollWidth <= h.clientWidth && !h.querySelector("b"); })()`));
  await shot("03-source");

  // ---------- the forwarded receipt ----------
  await open(`&open=${run.forwarded}`);
  const R = await api(`/receipts/${run.forwarded}`);
  const loaded = `!!document.querySelector(".slip [data-act=copy]")`;
  await check("receipt: renders with live prices", async () => until(loaded));
  await check("receipt: the API's numbers are on screen", async () => {
    const t = await text();
    const want = await js(`[Fmt.price(${R.then.price_usd}), Fmt.price(${R.now.price_usd}), Fmt.usd(${R.stake.value_usd})]`);
    const missing = want.filter((w) => !t.includes(w));
    if (missing.length) throw new Error("missing " + missing.join(", "));
    return t.includes(R.token.symbol) && t.includes("Test Channel");
  });
  await check("receipt: price then is a minute candle two hours back", async () => R.then.basis === "minute_candle" && R.now.at - R.tipped_at >= 7200);
  await check("receipt: the chart is drawn from candles", async () => R.series.length > 2 && (await js(`!!document.querySelector(".spark svg")`)));
  if (!SEAL) await check("receipt: no Proof block while receipts aren't sealed", async () => !(await text()).includes("Proof"));
  else {
    await check("seal: the receipt opens with Sealing on Solana…", async () => (await text()).includes("Sealing on Solana…") && R.seal.state === "pending" && R.seal.cluster === "devnet");
    if (!run.seal_lamports) await check("seal: the devnet payer has SOL for the fee", async () => { throw new Error("its balance is 0, so nothing can be sealed"); });
    else {
      await check("seal: Sealed on Solana shows up without a reload", async () => until(`document.body.innerText.includes("Sealed on Solana")`, 150000));
      const sealed = (await api(`/receipts/${run.forwarded}`)).seal;
      await js(`document.querySelector("[data-act=seal]").click(); true`);
      await check("seal: the sheet says it's the test network", async () => until(`document.body.innerText.includes("Solana devnet (test network)")`));
      await js(`document.querySelector("[data-act=seal-verify]").click(); true`);
      await check("seal: Check it now reads the transaction back: It matches", async () => until(`document.body.innerText.includes("It matches.")`, 30000));
      await shot("14-sheet-seal-ok");
      await js(`document.querySelector("[data-act=seal-open]").click(); true`);
      await check("seal: the Solscan link is the devnet transaction", async () => (await js("window.__tg.opened")) === `https://solscan.io/tx/${sealed.signature}?cluster=devnet`);
      console.log(`sealed: https://solscan.io/tx/${sealed.signature}?cluster=devnet`);
      await js(`document.querySelector("[data-act=close]").click(); true`);
    }
  }
  await check("receipt: Powered by Coingecko API", async () => (await text()).includes("Powered by Coingecko API"));
  await shot("05-receipt");
  await shot("06-receipt-sell", 640);
  await shot("07-receipt-facts", 1240);
  await open(`&open=${run.forwarded}&theme=dark`);
  await check("receipt: dark theme", async () => (await until(loaded)) && (await js(`document.documentElement.dataset.scheme`)) === "dark");
  await shot("05-receipt.dark");

  // ---------- the live example and the trending pick ----------
  await open("&open=example");
  await check("example: Trending on Solana is there", async () => (await until(`document.querySelectorAll(".rows [data-act=source]").length >= 1`)) && (await text()).includes("Trending on Solana"));
  await shot("16-ledger-example");
  await open(`&open=${run.trending}`);
  await check("trending pick: a new receipt, tracked from now", async () => (await until(loaded)) && (await text()).includes("$100 put in now is being tracked"));
  await shot("11-receipt-new");

  // ---------- Add a tip ----------
  await open("");
  await until(`document.querySelectorAll(".rows [data-act=source]").length === 1`);
  await js(`window.__tg.fire("mainButtonClicked"); true`);
  await check("add a tip: the sheet opens", async () => until(`!!document.getElementById("add-input")`));
  await shot("12-sheet-add");
  await js(`document.getElementById("add-input").value = "0x6982508145454Ce325dDbE47a25d4ec3d2311933"; document.querySelector("[data-act=add-go]").click(); true`);
  await check("add a tip: another network's address is refused by the server", async () => until(`document.body.innerText.includes("address from another network")`));
  await shot("13-sheet-add-error");
  await js(`document.getElementById("add-input").value = "https://dexscreener.com/solana/${run.paste}"; document.querySelector("[data-act=add-go]").click(); true`);
  await check("add a tip: a pasted link opens its new receipt", async () => until(`${loaded} && document.body.innerText.includes("Price when added")`));
  await shot("12b-add-result");
  const L2 = await api("/ledger?scope=me");
  await check("add a tip: My own picks joins the ledger", async () => L2.totals.tips === 2 && L2.sources.some((s) => s.kind === "self"));

  // ---------- a dead link ----------
  await open("&open=r_doesnotexist01");
  await check("unknown receipt: the not-found state", async () => until(`document.body.innerText.length > 0 && !document.querySelector(".slip")`) && (await api("/receipts/r_doesnotexist01")).error.code === "not_found");
  await shot("24-notfound");

  // ---------- console ----------
  // Expected: the 400 for the other network's address and the 404 of the dead link, which the app shows as states.
  const expected = (l) => (/status of 400/.test(l) && l.includes("/api/tips")) || l.includes("r_doesnotexist01") || /screen failed:.*not_found/.test(l);
  const bad = logs.filter((l) => /^(console\.error|exception|log\.error)/.test(l) && !expected(l));
  await check("console: no errors", async () => bad.length === 0);
  console.log("console, all entries:\n" + (logs.length ? logs.map((l) => "  " + l).join("\n") : "  (none)"));
} catch (e) {
  failed++;
  console.log("e2e stopped:", e.message);
} finally {
  await cleanUp();
}
console.log(`${n - failed} of ${n} checks passed; screenshots in ${OUT}`);
process.exit(failed ? 1 : 0);
