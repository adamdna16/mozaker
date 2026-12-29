(function () {
  "use strict";

  const KEY = "mz_theme";
  const VALID = new Set(["gold", "violet", "red", "green"]);
  const THEME_COLORS = {
    gold: "#081026",
    violet: "#0c071e",
    red: "#120709",
    green: "#f1f7f3",
  };

  function getSavedTheme() {
    try {
      const raw = localStorage.getItem(KEY);
      if (!raw) return "gold";
      const parsed = JSON.parse(raw);
      return VALID.has(parsed) ? parsed : "gold";
    } catch {
      return "gold";
    }
  }

  function applyTheme(name) {
    const theme = VALID.has(name) ? name : "gold";
    document.documentElement.dataset.theme = theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta && THEME_COLORS[theme]) {
      meta.setAttribute("content", THEME_COLORS[theme]);
    }
    document.querySelectorAll(".sw").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.t === theme));
    });
    try {
      localStorage.setItem(KEY, JSON.stringify(theme));
    } catch {
      // Storage unavailable
    }
  }

  document.querySelectorAll(".sw").forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.t));
  });

  applyTheme(getSavedTheme());
})();
