/* Offline date/time/datetime picker, themed with CSS variables and RTL-aware. */
(function () {
  "use strict";

  const api = window.OfflineRAG;
  if (!api || !api.datetime) return;
  const dt = api.datetime;
  const t = api.t;

  let popover = null;
  let activeInput = null;
  let state = null;

  function modeOf(input) {
    const mode = String(input.getAttribute("data-picker-mode") || "date").toLowerCase();
    return mode === "time" || mode === "datetime" ? mode : "date";
  }

  function canonicalFromInput(input) {
    return String(input.getAttribute("data-value") || "").trim();
  }

  function displayValue(value, mode) {
    if (!value) return "";
    if (mode === "time") return dt.formatTime(value);
    if (mode === "datetime") return dt.formatDateTime(value);
    return dt.formatDate(value);
  }

  function setInputValue(input, value, silent) {
    const mode = modeOf(input);
    const canonical = String(value || "");
    input.setAttribute("data-value", canonical);
    input.value = displayValue(canonical, mode);
    if (!silent) {
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }

  function syncStateFromInput(input) {
    const mode = modeOf(input);
    const value = canonicalFromInput(input);
    const now = new Date();
    let selected = null;
    let hours = now.getHours();
    let minutes = now.getMinutes();
    let seconds = now.getSeconds();
    if (value) {
      const parsed = dt.parse(value);
      if (parsed) {
        if (mode !== "time") selected = parsed;
        hours = parsed.getHours();
        minutes = parsed.getMinutes();
        seconds = parsed.getSeconds();
      }
    }
    const anchor = selected || now;
    const jalali = dt.gregorianToJalali(anchor.getFullYear(), anchor.getMonth() + 1, anchor.getDate());
    state = {
      input: input,
      mode: mode,
      selected: selected,
      hour: hours,
      minute: minutes,
      second: seconds,
      view: dt.locale() === "fa"
        ? { year: jalali.jy, month: jalali.jm }
        : { year: anchor.getFullYear(), month: anchor.getMonth() + 1 },
      fa: dt.locale() === "fa",
    };
  }

  function daysInView() {
    if (state.fa) return dt.jalaliMonthLength(state.view.year, state.view.month);
    return new Date(state.view.year, state.view.month, 0).getDate();
  }

  function firstDayOfView() {
    if (state.fa) {
      const g = dt.jalaliToGregorian(state.view.year, state.view.month, 1);
      return new Date(g.gy, g.gm - 1, g.gd, 12, 0, 0, 0);
    }
    return new Date(state.view.year, state.view.month - 1, 1, 12, 0, 0, 0);
  }

  function isoOfDay(dayNumber) {
    const first = firstDayOfView();
    const date = new Date(first.getFullYear(), first.getMonth(), dayNumber, 12, 0, 0, 0);
    return dt.isoDate(date);
  }

  function selectedIso() {
    return state.selected ? dt.isoDate(state.selected) : "";
  }

  function todayIso() {
    return dt.isoDate(new Date());
  }

  function timeValue() {
    return dt.pad(state.hour) + ":" + dt.pad(state.minute) + ":" + dt.pad(state.second);
  }

  function commitValue() {
    if (state.mode === "time") return timeValue();
    if (!state.selected) return "";
    const date = dt.isoDate(state.selected);
    return state.mode === "datetime" ? date + "T" + timeValue() : date;
  }

  function applyAndClose() {
    if (!state) return;
    const value = commitValue();
    setInputValue(state.input, value);
    close();
  }

  function shiftMonth(delta) {
    if (state.fa) {
      state.view.month += delta;
      if (state.view.month > 12) { state.view.month = 1; state.view.year += 1; }
      if (state.view.month < 1) { state.view.month = 12; state.view.year -= 1; }
    } else {
      state.view.month += delta;
      if (state.view.month > 12) { state.view.month = 1; state.view.year += 1; }
      if (state.view.month < 1) { state.view.month = 12; state.view.year -= 1; }
    }
    render();
  }

  function shiftTime(part, delta) {
    if (part === "hour") state.hour = (state.hour + delta + 24) % 24;
    if (part === "minute") state.minute = (state.minute + delta + 60) % 60;
    if (part === "second") state.second = (state.second + delta + 60) % 60;
    renderTime();
  }

  function renderTime() {
    if (!popover) return;
    const values = { hour: state.hour, minute: state.minute, second: state.second };
    ["hour", "minute", "second"].forEach(function (part) {
      const node = popover.querySelector('[data-time-value="' + part + '"]');
      if (node) node.textContent = dt.num(dt.pad(values[part]));
    });
  }

  function renderCalendar() {
    if (!popover) return;
    const first = firstDayOfView();
    const rtl = dt.locale() === "fa" || dt.locale() === "ar";
    const startDay = rtl ? 6 : 0;
    const offset = (first.getDay() - startDay + 7) % 7;
    const total = daysInView();
    const selected = selectedIso();
    const today = todayIso();

    const title = state.fa
      ? dt.FA_MONTHS[state.view.month - 1] + " " + dt.num(state.view.year)
      : (dt.locale() === "ar"
        ? dt.AR_MONTHS[state.view.month - 1] + " " + dt.num(state.view.year)
        : dt.EN_MONTHS[state.view.month - 1] + " " + state.view.year);
    const titleNode = popover.querySelector(".picker-title");
    if (titleNode) titleNode.textContent = title;

    const weekdays = popover.querySelector(".picker-weekdays");
    if (weekdays) {
      weekdays.textContent = "";
      dt.weekdayNames(startDay).forEach(function (name) {
        const cell = api.element("span", "picker-weekday", name.slice(0, 2));
        cell.title = name;
        weekdays.appendChild(cell);
      });
    }

    const grid = popover.querySelector(".picker-days");
    if (!grid) return;
    grid.textContent = "";
    for (let blank = 0; blank < offset; blank += 1) {
      grid.appendChild(api.element("span", "picker-day is-blank"));
    }
    for (let day = 1; day <= total; day += 1) {
      const iso = isoOfDay(day);
      const button = api.element("button", "picker-day", dt.num(day));
      button.type = "button";
      button.setAttribute("data-day", iso);
      if (iso === selected) button.classList.add("is-selected");
      if (iso === today) button.classList.add("is-today");
      button.addEventListener("click", function () {
        const g = dt.parse(iso);
        state.selected = g;
        if (state.mode === "date" && state.selected) {
          applyAndClose();
          return;
        }
        renderCalendar();
      });
      grid.appendChild(button);
    }
  }

  function render() {
    if (!popover || !state) return;
    const calendar = popover.querySelector(".picker-calendar");
    const time = popover.querySelector(".picker-time");
    const head = popover.querySelector(".picker-head");
    const todayButton = popover.querySelector("[data-picker-today]");
    const nowButton = popover.querySelector("[data-picker-now]");
    if (calendar) calendar.hidden = state.mode === "time";
    if (time) time.hidden = state.mode === "date";
    if (head) head.hidden = state.mode === "time";
    if (todayButton) todayButton.hidden = state.mode === "time";
    if (nowButton) nowButton.hidden = state.mode === "date";
    renderCalendar();
    renderTime();
  }

  function position() {
    if (!popover || !activeInput) return;
    const rect = activeInput.getBoundingClientRect();
    const width = popover.offsetWidth || 300;
    const height = popover.offsetHeight || 340;
    let left = rect.left + window.scrollX;
    let top = rect.bottom + window.scrollY + 6;
    if (dt.locale() === "fa" || dt.locale() === "ar") left = rect.right + window.scrollX - width;
    const maxLeft = window.scrollX + document.documentElement.clientWidth - width - 8;
    if (left > maxLeft) left = Math.max(8, maxLeft);
    if (left < window.scrollX + 8) left = window.scrollX + 8;
    if (rect.bottom + height > window.innerHeight && rect.top > height + 12) {
      top = rect.top + window.scrollY - height - 6;
    }
    popover.style.left = left + "px";
    popover.style.top = top + "px";
  }

  function build() {
    popover = api.element("div", "picker-popover");
    popover.setAttribute("role", "dialog");
    popover.setAttribute("aria-modal", "false");
    popover.setAttribute("dir", dt.locale() === "fa" || dt.locale() === "ar" ? "rtl" : "ltr");

    const head = api.element("div", "picker-head");
    const prev = api.element("button", "picker-nav", "‹");
    prev.type = "button";
    prev.setAttribute("aria-label", t("picker.prev_month"));
    prev.setAttribute("data-nav", "-1");
    const next = api.element("button", "picker-nav", "›");
    next.type = "button";
    next.setAttribute("aria-label", t("picker.next_month"));
    next.setAttribute("data-nav", "1");
    head.appendChild(prev);
    head.appendChild(api.element("span", "picker-title", ""));
    head.appendChild(next);
    popover.appendChild(head);

    const calendar = api.element("div", "picker-calendar");
    calendar.appendChild(api.element("div", "picker-weekdays"));
    calendar.appendChild(api.element("div", "picker-days"));
    popover.appendChild(calendar);

    const time = api.element("div", "picker-time");
    [["hour", "picker.hours"], ["minute", "picker.minutes"], ["second", "picker.seconds"]].forEach(function (item) {
      const part = api.element("div", "picker-time-part");
      part.setAttribute("data-part", item[0]);
      const up = api.element("button", "picker-time-step", "▲");
      up.type = "button";
      up.setAttribute("data-step", "1");
      up.setAttribute("aria-label", "+" + t(item[1]));
      const value = api.element("span", "picker-time-value", "00");
      value.setAttribute("data-time-value", item[0]);
      value.setAttribute("role", "spinbutton");
      value.setAttribute("tabindex", "0");
      value.setAttribute("data-time-part", item[0]);
      value.setAttribute("aria-label", t(item[1]));
      const down = api.element("button", "picker-time-step", "▼");
      down.type = "button";
      down.setAttribute("data-step", "-1");
      down.setAttribute("aria-label", "-" + t(item[1]));
      part.appendChild(up);
      part.appendChild(value);
      part.appendChild(down);
      part.appendChild(api.element("small", "picker-time-label", t(item[1])));
      time.appendChild(part);
    });
    popover.appendChild(time);

    const foot = api.element("div", "picker-foot");
    const today = api.element("button", "text-button", t("picker.today"));
    today.type = "button";
    today.setAttribute("data-picker-today", "");
    const now = api.element("button", "text-button", t("picker.now"));
    now.type = "button";
    now.setAttribute("data-picker-now", "");
    const clear = api.element("button", "text-button", t("picker.clear"));
    clear.type = "button";
    clear.setAttribute("data-picker-clear", "");
    const done = api.element("button", "button button-primary button-small", t("picker.done"));
    done.type = "button";
    done.setAttribute("data-picker-done", "");
    foot.appendChild(today);
    foot.appendChild(now);
    foot.appendChild(clear);
    foot.appendChild(done);
    popover.appendChild(foot);

    popover.addEventListener("click", function (event) {
      const nav = event.target.closest("[data-nav]");
      if (nav) { shiftMonth(Number(nav.getAttribute("data-nav"))); return; }
      const step = event.target.closest("[data-step]");
      if (step) {
        const part = step.closest("[data-part]");
        shiftTime(part ? part.getAttribute("data-part") : "hour", Number(step.getAttribute("data-step")));
        return;
      }
      if (event.target.closest("[data-picker-today]")) {
        const now = new Date();
        state.selected = now;
        const j = dt.gregorianToJalali(now.getFullYear(), now.getMonth() + 1, now.getDate());
        state.view = state.fa ? { year: j.jy, month: j.jm } : { year: now.getFullYear(), month: now.getMonth() + 1 };
        state.hour = now.getHours(); state.minute = now.getMinutes(); state.second = now.getSeconds();
        if (state.mode === "date") { applyAndClose(); return; }
        render();
        return;
      }
      if (event.target.closest("[data-picker-now]")) {
        const now = new Date();
        state.selected = now;
        const j = dt.gregorianToJalali(now.getFullYear(), now.getMonth() + 1, now.getDate());
        state.view = state.fa ? { year: j.jy, month: j.jm } : { year: now.getFullYear(), month: now.getMonth() + 1 };
        state.hour = now.getHours(); state.minute = now.getMinutes(); state.second = now.getSeconds();
        if (state.mode === "time") { applyAndClose(); return; }
        render();
        return;
      }
      if (event.target.closest("[data-picker-clear]")) {
        setInputValue(state.input, "");
        close();
        return;
      }
      if (event.target.closest("[data-picker-done]")) { applyAndClose(); return; }
    });

    popover.addEventListener("keydown", function (event) {
      const value = event.target.closest("[data-time-part]");
      if (!value) return;
      const part = value.getAttribute("data-time-part");
      if (event.key === "ArrowUp") { event.preventDefault(); shiftTime(part, 1); }
      if (event.key === "ArrowDown") { event.preventDefault(); shiftTime(part, -1); }
    });

    document.body.appendChild(popover);
  }

  function open(input) {
    close();
    activeInput = input;
    syncStateFromInput(input);
    build();
    input.setAttribute("aria-expanded", "true");
    render();
    position();
    const selectedNode = popover.querySelector(".picker-day.is-selected");
    if (selectedNode) selectedNode.focus();
    else {
      const done = popover.querySelector("[data-picker-done]");
      if (done) done.focus();
    }
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
  }

  function close() {
    if (popover && popover.parentNode) popover.parentNode.removeChild(popover);
    popover = null;
    if (activeInput) activeInput.setAttribute("aria-expanded", "false");
    activeInput = null;
    state = null;
    window.removeEventListener("resize", position);
    window.removeEventListener("scroll", position, true);
  }

  function attach(input) {
    if (!input || input.dataset.pickerReady === "1") return;
    input.dataset.pickerReady = "1";
    input.setAttribute("readonly", "readonly");
    input.setAttribute("aria-haspopup", "dialog");
    input.setAttribute("aria-expanded", "false");
    input.classList.add("picker-input");
    input.addEventListener("click", function (event) {
      event.preventDefault();
      event.stopPropagation();
      if (activeInput === input) close();
      else open(input);
    });
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " " || event.key === "ArrowDown") {
        event.preventDefault();
        open(input);
      }
      if (event.key === "Escape") close();
    });
    if (canonicalFromInput(input)) setInputValue(input, canonicalFromInput(input), true);
  }

  function attachAll(scope) {
    const root = scope || document;
    root.querySelectorAll("[data-picker]").forEach(attach);
  }

  function clear(input) {
    if (input) setInputValue(input, "");
  }

  document.addEventListener("pointerdown", function (event) {
    if (!popover) return;
    if (popover.contains(event.target) || (activeInput && activeInput === event.target)) return;
    close();
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && popover) close();
  });
  document.addEventListener("DOMContentLoaded", function () { attachAll(document); });

  api.pickers = {
    attach: attach,
    attachAll: attachAll,
    open: open,
    close: close,
    clear: clear,
    setValue: setInputValue,
    modeOf: modeOf,
  };
}());
