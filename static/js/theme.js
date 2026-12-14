(function () {
  "use strict";

  const api = window.OfflineRAG;
  if (!api) return;

  const KEY = api.THEME_KEY;
  const root = document.documentElement;
  const button = document.getElementById("theme-toggle");
  const label = button ? button.querySelector("[data-theme-label]") : null;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function preference() {
    let value = null;
    try {
      value = window.localStorage.getItem(KEY);
    } catch (error) {
      value = null;
    }
    return value === "light" || value === "dark" ? value : "auto";
  }

  function resolved(value) {
    if (value === "light" || value === "dark") return value;
    return media && media.matches ? "dark" : "light";
  }

  function paint() {
    const preferenceValue = preference();
    const theme = resolved(preferenceValue);
    root.dataset.theme = theme;
    root.dataset.themePreference = preferenceValue;
    root.style.colorScheme = theme;
    if (label) {
      label.textContent = api.t(theme === "dark" ? "theme.dark" : "theme.light");
    }
    if (button) {
      const text = api.t("theme.toggle");
      button.setAttribute("aria-label", text);
      button.setAttribute("title", text);
      button.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
  }

  function toggle() {
    const next = resolved(preference()) === "dark" ? "light" : "dark";
    try {
      window.localStorage.setItem(KEY, next);
    } catch (error) {
      // The visual change still applies for this page.
    }
    paint();
  }

  if (button) {
    button.addEventListener("click", toggle);
  }
  if (media) {
    const listener = function () {
      if (preference() === "auto") paint();
    };
    if (typeof media.addEventListener === "function") {
      media.addEventListener("change", listener);
    } else if (typeof media.addListener === "function") {
      media.addListener(listener);
    }
  }
  window.addEventListener("storage", function (event) {
    if (event.key === KEY) paint();
  });
  paint();
}());
