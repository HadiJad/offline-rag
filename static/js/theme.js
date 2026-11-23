(function () {
  "use strict";

  const api = window.OfflineRAG;
  if (!api) return;

  const KEY = api.THEME_KEY;
  const root = document.documentElement;
  const button = document.getElementById("theme-toggle");
  const label = button ? button.querySelector("[data-theme-label]") : null;
  const icon = button ? button.querySelector("[data-theme-icon]") : null;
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
      label.textContent = api.t("theme." + preferenceValue);
    }
    if (icon) {
      icon.textContent = theme === "dark" ? "☾" : "☀";
    }
    if (button) {
      button.setAttribute("aria-label", api.t("theme." + preferenceValue));
      button.setAttribute("title", api.t("theme." + preferenceValue));
    }
  }

  function cycle() {
    const order = ["auto", "light", "dark"];
    const next = order[(order.indexOf(preference()) + 1) % order.length];
    try {
      if (next === "auto") {
        window.localStorage.removeItem(KEY);
      } else {
        window.localStorage.setItem(KEY, next);
      }
    } catch (error) {
      // The visual change still applies for this page.
    }
    paint();
  }

  if (button) {
    button.addEventListener("click", cycle);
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
