/* Receipts: the three small charts. Plain inline SVG, colours from theme.css through currentColor and CSS variables. */
(function () {
  const COLOR = { up: "var(--gain)", even: "var(--hint)", down: "var(--loss)", lost: "var(--loss)", dead: "var(--loss)", new: "var(--hint)" };

  /* One thin bar per tip, oldest on the left: the "signature" of a source in the list. */
  function strip(bars) {
    const H = 14, bw = 4, gap = 2;
    const shown = bars.slice(-36);
    const w = shown.length * (bw + gap) - gap;
    const rects = shown.map((b, i) => {
      const h = b.state === "dead" ? 2 : Math.max(2, Math.round(Math.min(b.v, 200) / 200 * H));
      const op = b.state === "dead" ? ' opacity="0.45"' : "";
      return `<rect x="${i * (bw + gap)}" y="${H - h}" width="${bw}" height="${h}" rx="1" fill="${COLOR[b.state]}"${op}/>`;
    }).join("");
    return `<svg class="strip" width="${w}" height="${H}" viewBox="0 0 ${w} ${H}" aria-hidden="true">${rects}</svg>`;
  }

  /* Source page: what each $100 is worth today, against the $100 line. */
  function bars(list) {
    const W = 358, H = 132, base = H - 4, top = 14;
    const n = list.length;
    const gap = n > 14 ? 4 : 8;
    const bw = Math.max(6, Math.min(24, Math.floor((W - 34 - (n - 1) * gap) / n)));
    const max = Math.max(200, Math.min(400, Math.max.apply(null, list.map((b) => b.v))));
    const y = (v) => base - (Math.min(v, max) / max) * (base - top);
    const y100 = y(100);
    let out = "";
    list.forEach((b, i) => {
      const x = 34 + i * (bw + gap);
      const yy = b.state === "dead" ? base - 2 : Math.min(base - 2, y(b.v));
      out += `<rect data-r="${b.r}" x="${x}" y="${yy}" width="${bw}" height="${base - yy}" rx="2" fill="${COLOR[b.state]}"${b.state === "dead" ? ' opacity="0.45"' : ""}/>`;
      if (b.v > max) out += `<text x="${x + bw / 2}" y="${top - 4}" text-anchor="middle">${window.Fmt.usd(b.v)}</text>`;
    });
    out += `<line x1="0" x2="${W}" y1="${y100}" y2="${y100}" stroke="var(--text)" stroke-width="1" stroke-dasharray="3 3" opacity="0.55"/>`;
    out += `<text x="0" y="${y100 - 5}">$100</text>`;
    out += `<line x1="0" x2="${W}" y1="${base}" y2="${base}" stroke="var(--line)" stroke-width="1"/>`;
    out += `<text x="0" y="${base - 5}">$0</text>`;
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="What $100 on each tip is worth today">${out}</svg>`;
  }

  /* Receipt: price from the moment of the tip until now. */
  function spark(series, thenPrice, state) {
    const W = 326, H = 92, padT = 16, padB = 16;
    if (!series || series.length < 2) return "";
    const xs = series.map((p) => p[0]), ys = series.map((p) => p[1]);
    const x0 = xs[0], x1 = xs[xs.length - 1];
    const lo = Math.min(thenPrice, Math.min.apply(null, ys)), hi = Math.max(thenPrice, Math.max.apply(null, ys));
    const X = (t) => 4 + ((t - x0) / (x1 - x0 || 1)) * (W - 8);
    const Y = (v) => H - padB - ((v - lo) / (hi - lo || 1)) * (H - padT - padB);
    const d = series.map((p, i) => (i ? "L" : "M") + X(p[0]).toFixed(1) + " " + Y(p[1]).toFixed(1)).join("");
    const col = COLOR[state] || "var(--hint)";
    const yT = Y(thenPrice), last = series[series.length - 1];
    let peakI = 0; ys.forEach((v, i) => { if (v > ys[peakI]) peakI = i; });
    const showPeak = ys[peakI] > thenPrice * 1.15 && peakI > 0 && peakI < series.length - 1;
    const px = X(xs[peakI]), py = Y(ys[peakI]);
    const peakAnchor = px > W - 70 ? "end" : px < 70 ? "start" : "middle";
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Price since the tip">
      <line x1="0" x2="${W}" y1="${yT.toFixed(1)}" y2="${yT.toFixed(1)}" stroke="var(--text)" stroke-width="1" stroke-dasharray="3 3" opacity="0.4"/>
      <path d="${d}" fill="none" stroke="${col}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>
      <circle cx="${X(x0).toFixed(1)}" cy="${Y(ys[0]).toFixed(1)}" r="3.5" fill="var(--paper)" stroke="var(--text)" stroke-width="1.6"/>
      <circle cx="${X(last[0]).toFixed(1)}" cy="${Y(last[1]).toFixed(1)}" r="3.5" fill="${col}"/>
      ${showPeak ? `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="2.5" fill="var(--text)"/><text x="${px.toFixed(1)}" y="${Math.max(9, py - 7).toFixed(1)}" text-anchor="${peakAnchor}">best moment</text>` : ""}
    </svg>`;
  }

  window.Charts = { strip, bars, spark };
})();
