/* Client-side inactivity timer; the server enforces the same limit. */
(function () {
  "use strict";

  const body = document.body;
  const api = window.OfflineRAG;
  const timeout = parseInt(body.getAttribute("data-idle-timeout") || "0", 10);
  if (!api || !timeout || timeout < 30) return;

  const loginUrl = body.getAttribute("data-login-url") || "/login/";
  const warnAt = Math.max(1, timeout - 60);
  let last = Date.now();
  let warned = false;
  let redirecting = false;

  function reset() {
    last = Date.now();
    warned = false;
  }

  ["pointerdown", "keydown", "wheel", "touchstart", "scroll", "mousemove"].forEach(function (name) {
    window.addEventListener(name, reset, { passive: true });
  });

  function tick() {
    const idle = Math.floor((Date.now() - last) / 1000);
    if (idle >= timeout) {
      if (redirecting) return;
      redirecting = true;
      const next = encodeURIComponent(window.location.pathname + window.location.search);
      window.location.href = loginUrl + "?next=" + next + "&expired=1";
      return;
    }
    if (idle >= warnAt && !warned) {
      warned = true;
      api.toast(api.t("session.expiring", { seconds: timeout - idle }), "warn");
    }
  }

  window.setInterval(tick, 1000);
  window.addEventListener("pageshow", reset);
}());
