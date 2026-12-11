/* Receipts: every icon in the app. Line icons, 1.6 stroke, currentColor. No emoji anywhere in the interface. */
(function () {
  const s = (body, vb) => `<svg viewBox="${vb || "0 0 24 24"}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  window.Icons = {
    /* the mark: a till receipt with a torn lower edge */
    mark: `<svg viewBox="0 0 20 22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 1.5h14v19l-2.33-1.8-2.34 1.8L10 18.7l-2.33 1.8-2.34-1.8L3 20.5z"/><path d="M6.5 6.5h7M6.5 10.5h7M6.5 14.5h3.5"/></svg>`,
    chevDown: s(`<path d="M5 9l7 7 7-7"/>`),
    chevRight: `<svg viewBox="0 0 8 13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1.5 1.5l5 5-5 5"/></svg>`,
    back: `<svg viewBox="0 0 9 15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.5 1.5l-6 6 6 6"/></svg>`,
    arrow: `<svg viewBox="0 0 18 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 6h15M11.5 1.5L16 6l-4.5 4.5"/></svg>`,
    copy: s(`<rect x="8.5" y="8.5" width="11" height="11" rx="2.2"/><path d="M15.5 8.5V6.7a2.2 2.2 0 0 0-2.2-2.2H6.7a2.2 2.2 0 0 0-2.2 2.2v6.6a2.2 2.2 0 0 0 2.2 2.2h1.8"/>`),
    ext: `<svg viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 1.5h5.5V7M8.5 1.5l-7 7"/></svg>`,
    ok: s(`<circle cx="12" cy="12" r="9"/><path d="M8 12.3l2.7 2.7L16 9.5"/>`),
    warn: s(`<path d="M12 3.8l9 15.4H3z"/><path d="M12 10v4.2"/><path d="M12 16.9v.1"/>`),
    bad: s(`<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>`),
    none: s(`<circle cx="12" cy="12" r="9"/><path d="M8.5 12h7"/>`),
    dot: `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3" fill="currentColor"/></svg>`,
    info: s(`<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 7.9v.1"/>`),
    seal: s(`<path d="M12 3l7 2.6v5.6c0 4.3-2.9 8-7 9.8-4.1-1.8-7-5.5-7-9.8V5.600z"/><path d="M8.800 12.2l2.300 2.300 4.200-4.400"/>`),
    radio: s(`<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.200" fill="currentColor" stroke="none"/>`),
    radioOff: s(`<circle cx="12" cy="12" r="9"/>`),
  };
})();
