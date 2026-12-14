/* Live local calendar and clock, shown on every page. */
(function () {
  "use strict";

  const api = window.OfflineRAG;
  if (!api || !api.datetime) return;
  const dt = api.datetime;

  function paint() {
    const now = new Date();
    const dateText = dt.formatWeekday(now) + " " + dt.formatDate(now);
    const timeText = dt.formatTime(now);
    document.querySelectorAll("[data-clock-date]").forEach(function (node) {
      node.textContent = dateText;
    });
    document.querySelectorAll("[data-clock-time]").forEach(function (node) {
      node.textContent = timeText;
    });
    document.querySelectorAll("[data-clock]").forEach(function (node) {
      node.setAttribute("title", dateText + " — " + timeText);
    });
  }

  function schedule() {
    paint();
    const now = new Date();
    const delay = 1000 - now.getMilliseconds();
    window.setTimeout(schedule, delay);
  }

  window.OfflineRAG.clock = { paint: paint };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", schedule);
  } else {
    schedule();
  }
}());
