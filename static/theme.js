(() => {
  const STORAGE_KEY = "color-scheme";
  const mql = window.matchMedia("(prefers-color-scheme: dark)");
  const meta = document.querySelector('meta[name="color-scheme"]');

  function getStored() {
    try {
      const val = localStorage.getItem(STORAGE_KEY);
      return val === "light" || val === "dark" ? val : null;
    } catch (_) {
      return null;
    }
  }

  function getSystem() {
    return mql.matches ? "dark" : "light";
  }

  function getEffective() {
    return getStored() || getSystem();
  }

  function syncTelegramChrome(effective) {
    try {
      const tg = window.Telegram && window.Telegram.WebApp;
      if (tg) {
        const bg = effective === "dark" ? "#0b111e" : "#f4f6f9";
        const hdr = effective === "dark" ? "#0f1626" : "#ffffff";
        if (typeof tg.setBackgroundColor === "function") tg.setBackgroundColor(bg);
        if (typeof tg.setHeaderColor === "function") tg.setHeaderColor(hdr);
      }
    } catch (_) {}
  }

  function applyMeta(stored) {
    if (meta) meta.content = stored || "light dark";
    const effective = stored || getSystem();
    document.documentElement.dataset.theme = effective;
    syncTelegramChrome(effective);
    syncControls();
  }

  function setScheme(mode) {
    let next = null;
    if (mode === "light" || mode === "dark") {
      next = mode;
      try {
        localStorage.setItem(STORAGE_KEY, mode);
      } catch (_) {}
    } else {
      try {
        localStorage.removeItem(STORAGE_KEY);
      } catch (_) {}
    }
    applyMeta(next);
  }

  // Two-state quick toggle: flips rendered scheme; removes override when reverting to system
  function toggleScheme() {
    const target = getEffective() === "dark" ? "light" : "dark";
    if (target === getSystem()) {
      try {
        localStorage.removeItem(STORAGE_KEY);
      } catch (_) {}
      applyMeta(null);
    } else {
      try {
        localStorage.setItem(STORAGE_KEY, target);
      } catch (_) {}
      applyMeta(target);
    }
  }

  function syncControls() {
    const stored = getStored();
    const activeChoice = stored || "system";
    const sysLabel = getSystem() === "dark" ? "Dark" : "Light";

    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      const isActive = btn.dataset.themeChoice === activeChoice;
      btn.setAttribute("data-active", String(isActive));
      btn.setAttribute("aria-pressed", String(isActive));
    });

    document.querySelectorAll("[data-theme-system-hint]").forEach((el) => {
      el.textContent = `System (${sysLabel})`;
    });

    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      const eff = getEffective();
      btn.setAttribute("aria-label", eff === "dark" ? "Switch to light mode" : "Switch to dark mode");
      btn.setAttribute("title", eff === "dark" ? "Switch to light mode" : "Switch to dark mode");
    });
  }

  function bindControls() {
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      if (btn.dataset.jbBound) return;
      btn.dataset.jbBound = "1";
      btn.addEventListener("click", toggleScheme);
    });
    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      if (btn.dataset.jbBound) return;
      btn.dataset.jbBound = "1";
      btn.addEventListener("click", () => setScheme(btn.dataset.themeChoice));
    });
    syncControls();
  }

  // Keep in sync across browser tabs and system preference changes
  window.addEventListener("storage", (e) => {
    if (e.key === STORAGE_KEY) applyMeta(getStored());
  });
  if (typeof mql.addEventListener === "function") {
    mql.addEventListener("change", () => {
      if (!getStored()) applyMeta(null);
      else syncControls();
    });
  }

  window.JebenaTheme = { getStored, getSystem, getEffective, setScheme, toggleScheme };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      bindControls();
      syncTelegramChrome(getEffective());
    });
  } else {
    bindControls();
    syncTelegramChrome(getEffective());
  }
})();
