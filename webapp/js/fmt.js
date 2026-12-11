/* Receipts: how numbers, dates and names are written. Every figure on screen goes through here. */
(function () {
  const MINUS = "−";
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function group(n, digits) {
    return n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }

  /* Money a person holds: "$1,032", "$412", "$19.07", "$0.02". Cents only below $100. */
  function usd(n) {
    if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
    const v = Number(n);
    const a = Math.abs(v);
    const sign = v < 0 ? MINUS : "";
    if (a >= 100) return sign + "$" + group(Math.round(a), 0);
    return sign + "$" + group(a, 2);
  }

  /* Large round sums in sentences: "$91,000", "$1.6 million". */
  function usdRound(n) {
    if (n === null || n === undefined) return "—";
    const v = Number(n);
    if (v >= 1e9) return "$" + trim(v / 1e9, 1) + " billion";
    if (v >= 1e6) return "$" + trim(v / 1e6, 1) + " million";
    if (v >= 10000) return "$" + group(Math.round(v / 1000) * 1000, 0);
    if (v >= 1000) return "$" + group(Math.round(v / 100) * 100, 0);
    if (v >= 100) return "$" + group(Math.round(v / 10) * 10, 0);
    return usd(v);
  }
  function trim(v, d) { return String(Number(v.toFixed(d))); }

  /* Price of one token. Three meaningful digits, written out in full: "$0.00000081", never "8.1e-7". */
  function price(n) {
    if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
    const v = Number(n);
    if (v === 0) return "$0";
    if (v >= 1000) return "$" + group(v, 0);
    if (v >= 1) return "$" + group(v, 2);
    const lead = Math.max(0, -Math.floor(Math.log10(v)) - 1); /* zeros after the point */
    const digits = Math.min(12, lead + 3);
    return "$" + v.toFixed(digits).replace(/0+$/, "").replace(/\.$/, "");
  }

  /* Change in percent: "+12%", "−54%", "−99.98%", "+1,240%". */
  function pct(n) {
    if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
    const v = Number(n);
    const a = Math.abs(v);
    let s;
    if (a >= 99.5 && a < 100) s = a >= 99.995 ? "99.99" : a.toFixed(2);
    else if (a >= 10) s = group(Math.round(a), 0);
    else s = trim(a, 1);
    if (Number(s.replace(/,/g, "")) === 0) return "0%";
    return (v > 0 ? "+" : MINUS) + s + "%";
  }

  function count(n) { return group(Number(n), 0); }
  function plural(n, one, many) { return count(n) + " " + (Number(n) === 1 ? one : many); }

  function two(n) { return String(n).padStart(2, "0"); }
  /* "9 Dec, 15:20" in the phone's own time zone. */
  function when(ts) {
    const d = new Date(ts * 1000);
    return d.getDate() + " " + MONTHS[d.getMonth()] + ", " + two(d.getHours()) + ":" + two(d.getMinutes());
  }
  function whenLong(ts) {
    const d = new Date(ts * 1000);
    return d.getDate() + " " + MONTHS[d.getMonth()] + " " + d.getFullYear() + ", " + two(d.getHours()) + ":" + two(d.getMinutes());
  }
  function day(ts) {
    const d = new Date(ts * 1000);
    return d.getDate() + " " + MONTHS[d.getMonth()];
  }
  /* "3 hours", "2 days", "5 weeks": a span of time in words. */
  function span(sec) {
    const s = Math.max(0, Math.round(sec));
    if (s < 90) return "a minute";
    if (s < 3600 * 1.5) return plural(Math.round(s / 60), "minute", "minutes");
    if (s < 86400 * 1.5) return plural(Math.round(s / 3600), "hour", "hours");
    if (s < 86400 * 21) return plural(Math.round(s / 86400), "day", "days");
    if (s < 86400 * 75) return plural(Math.round(s / (86400 * 7)), "week", "weeks");
    if (s < 86400 * 365 * 1.5) return plural(Math.round(s / (86400 * 30.4)), "month", "months");
    return plural(Math.round(s / (86400 * 365)), "year", "years");
  }
  function ago(ts, now) { return span(now - ts) + " ago"; }

  function shortAddr(a) { return a && a.length > 12 ? a.slice(0, 4) + "…" + a.slice(-4) : a || ""; }
  function initials(title) {
    const words = String(title || "?").replace(/[^\p{L}\p{N} ]/gu, " ").trim().split(/\s+/).filter(Boolean);
    if (!words.length) return "?";
    return (words.length === 1 ? words[0].slice(0, 2) : words[0][0] + words[1][0]).toUpperCase();
  }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  window.Fmt = { usd, usdRound, price, pct, count, plural, when, whenLong, day, span, ago, shortAddr, initials, esc, MINUS };
})();
