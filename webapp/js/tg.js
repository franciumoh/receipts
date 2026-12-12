/*
  Receipts: the only file that talks to Telegram.WebApp.

  Inside Telegram it uses the native main button, back button, haptics and theme.
  In a plain browser (demo, screenshots, local development) it draws stand-ins for
  the main button and the back button, and sets the --tg-theme-* variables itself
  from two built-in themes, so every screen can be opened as a normal web page.
*/
(function () {
  const wa = window.Telegram && window.Telegram.WebApp;
  const inTelegram = !!(wa && wa.initData);
  const qs = new URLSearchParams(location.search);
  const root = document.documentElement;

  /* Telegram's default themes, used only outside Telegram. Inside, Telegram sets these variables itself.
     The light hint grey is darker than Telegram's #8e8e93 so small text reads at a 5:1 contrast on white. */
  const DEMO_THEMES = {
    light: {
      "bg-color": "#ffffff", "secondary-bg-color": "#efeff4", "section-bg-color": "#ffffff",
      "text-color": "#000000", "hint-color": "#6d6d72", "subtitle-text-color": "#6d6d72",
      "section-header-text-color": "#6d6d72", "link-color": "#007aff", "button-color": "#007aff",
      "button-text-color": "#ffffff", "section-separator-color": "#c8c7cc", "bottom-bar-bg-color": "#ffffff",
    },
    dark: {
      "bg-color": "#000000", "secondary-bg-color": "#1c1c1d", "section-bg-color": "#2c2c2e",
      "text-color": "#ffffff", "hint-color": "#98989e", "subtitle-text-color": "#98989e",
      "section-header-text-color": "#8d8e93", "link-color": "#3e88f7", "button-color": "#3e88f7",
      "button-text-color": "#ffffff", "section-separator-color": "#545458", "bottom-bar-bg-color": "#1d1d1d",
    },
  };

  let mainHandler = null;
  let backHandler = null;
  let mainEl = null;
  let backEl = null;

  function applyScheme() {
    let scheme;
    if (inTelegram) scheme = wa.colorScheme === "dark" ? "dark" : "light";
    else {
      scheme = qs.get("theme") || (window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      const t = DEMO_THEMES[scheme] || DEMO_THEMES.light;
      Object.keys(t).forEach((k) => root.style.setProperty("--tg-theme-" + k, t[k]));
    }
    root.dataset.scheme = scheme;
  }

  function supports(v) { return inTelegram && wa.isVersionAtLeast && wa.isVersionAtLeast(v); }

  const Tg = {
    inTelegram,
    initData: inTelegram ? wa.initData : "",
    /* t.me/<bot>?startapp=X arrives as start_param; a web_app button of the bot passes the same value as ?open=X */
    startParam: (inTelegram && wa.initDataUnsafe && wa.initDataUnsafe.start_param) || qs.get("tgWebAppStartParam") || qs.get("open") || "",
    user: inTelegram ? wa.initDataUnsafe && wa.initDataUnsafe.user : null,

    start() {
      applyScheme();
      root.classList.toggle("in-telegram", inTelegram);
      if (qs.get("still") === "1") root.classList.add("still");
      if (!inTelegram) return;
      wa.ready();
      wa.expand();
      wa.onEvent("themeChanged", applyScheme);
      wa.onEvent("mainButtonClicked", () => mainHandler && mainHandler());
      wa.onEvent("backButtonClicked", () => backHandler && backHandler());
    },

    /* band = true for the receipt page (grey backdrop), false for list pages */
    surface(band) {
      document.body.classList.toggle("on-band", !!band);
      if (!inTelegram) return;
      const key = band ? "secondary_bg_color" : "bg_color";
      if (supports("6.1")) { wa.setHeaderColor(key); wa.setBackgroundColor(key); }
      if (supports("7.10")) wa.setBottomBarColor(key);
    },

    main(text, handler) {
      mainHandler = handler || null;
      document.getElementById("app").classList.toggle("has-main", !!text);
      if (inTelegram) {
        if (text) { wa.MainButton.setParams({ text, is_visible: true, is_active: true }); }
        else wa.MainButton.hide();
        return;
      }
      if (!text) { if (mainEl) { mainEl.remove(); mainEl = null; } return; }
      if (!mainEl) {
        mainEl = document.createElement("div");
        mainEl.className = "tg-main";
        mainEl.innerHTML = "<button type=\"button\"></button>";
        mainEl.firstChild.addEventListener("click", () => mainHandler && mainHandler());
        document.body.appendChild(mainEl);
      }
      mainEl.firstChild.textContent = text;
    },

    back(handler) {
      backHandler = handler || null;
      if (inTelegram) {
        if (supports("6.1")) handler ? wa.BackButton.show() : wa.BackButton.hide();
        return;
      }
      if (backEl) { backEl.remove(); backEl = null; }
      if (!handler) return;
      backEl = document.createElement("button");
      backEl.type = "button";
      backEl.className = "tg-back";
      backEl.innerHTML = window.Icons.back + "<span>Back</span>";
      backEl.addEventListener("click", () => backHandler && backHandler());
      document.getElementById("app").prepend(backEl);
    },

    haptic(kind) {
      if (!supports("6.1")) return;
      if (kind === "tap") wa.HapticFeedback.impactOccurred("light");
      else if (kind === "ok") wa.HapticFeedback.notificationOccurred("success");
      else if (kind === "bad") wa.HapticFeedback.notificationOccurred("error");
    },

    openLink(url) { inTelegram ? wa.openLink(url) : window.open(url, "_blank", "noopener"); },
    openTelegram(url) { inTelegram ? wa.openTelegramLink(url) : window.open(url, "_blank", "noopener"); },
    close() { if (inTelegram) wa.close(); },
  };

  window.Tg = Tg;
})();
