/* Local, dependency-free Gregorian/Jalali conversion and number formatting. */
(function () {
  "use strict";

  const api = window.OfflineRAG;
  if (!api) return;

  const FA_DIGITS = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];
  const AR_DIGITS = ["٠", "١", "٢", "٣", "٤", "٥", "٦", "٧", "٨", "٩"];
  const EN_WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const FA_WEEKDAYS = ["یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه"];
  const AR_WEEKDAYS = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"];
  const EN_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const FA_MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"];
  const AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];

  function div(a, b) { return ~~(a / b); }
  function mod(a, b) { return a - div(a, b) * b; }
  function pad(value) { return (value < 10 ? "0" : "") + value; }

  function g2d(gy, gm, gd) {
    let d = div((gy + div(gm - 8, 6) + 100100) * 1461, 4)
      + div(153 * mod(gm + 9, 12) + 2, 5)
      + gd - 34840408;
    d = d - div(div(gy + 100100 + div(gm - 8, 6), 100) * 3, 4) + 752;
    return d;
  }

  function d2g(jdn) {
    let j = 4 * jdn + 139361631;
    j = j + div(div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908;
    const i = div(mod(j, 1461), 4) * 5 + 308;
    const gd = div(mod(i, 153), 5) + 1;
    const gm = mod(div(i, 153), 12) + 1;
    const gy = div(j, 1461) - 100100 + div(8 - gm, 6);
    return { gy: gy, gm: gm, gd: gd };
  }

  function jalCal(jy) {
    const breaks = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178];
    const bl = breaks.length;
    const gy = jy + 621;
    let leapJ = -14;
    let jp = breaks[0];
    let jm;
    let jump = 0;
    if (jy < jp || jy >= breaks[bl - 1]) throw new Error("Invalid Jalali year " + jy);
    for (let i = 1; i < bl; i += 1) {
      jm = breaks[i];
      jump = jm - jp;
      if (jy < jm) break;
      leapJ = leapJ + div(jump, 33) * 8 + div(mod(jump, 33), 4);
      jp = jm;
    }
    let n = jy - jp;
    leapJ = leapJ + div(n, 33) * 8 + div(mod(n, 33) + 3, 4);
    if (mod(jump, 33) === 4 && jump - n === 4) leapJ += 1;
    const leapG = div(gy, 4) - div((div(gy, 100) + 1) * 3, 4) - 150;
    const march = 20 + leapJ - leapG;
    if (jump - n < 6) n = n - jump + div(jump + 4, 33) * 33;
    let leap = mod(mod(n + 1, 33) - 1, 4);
    if (leap === -1) leap = 4;
    return { leap: leap, gy: gy, march: march };
  }

  function j2d(jy, jm, jd) {
    const r = jalCal(jy);
    return g2d(r.gy, 3, r.march) + (jm - 1) * 31 - div(jm, 7) * (jm - 7) + jd - 1;
  }

  function d2j(jdn) {
    const gy = d2g(jdn).gy;
    let jy = gy - 621;
    const r = jalCal(jy);
    const jdn1f = g2d(gy, 3, r.march);
    let k = jdn - jdn1f;
    let jm;
    let jd;
    if (k >= 0) {
      if (k <= 185) {
        jm = 1 + div(k, 31);
        jd = mod(k, 31) + 1;
        return { jy: jy, jm: jm, jd: jd };
      }
      k -= 186;
    } else {
      jy -= 1;
      k += 179;
      if (r.leap === 1) k += 1;
    }
    jm = 7 + div(k, 30);
    jd = mod(k, 30) + 1;
    return { jy: jy, jm: jm, jd: jd };
  }

  function j2g(jy, jm, jd) {
    return d2g(j2d(jy, jm, jd));
  }

  function jalaliMonthLength(jy, jm) {
    if (jm <= 6) return 31;
    if (jm <= 11) return 30;
    return jalCal(jy).leap === 0 ? 30 : 29;
  }

  function gregorianToJalali(gy, gm, gd) { return d2j(g2d(gy, gm, gd)); }

  function locale() {
    const lang = (document.documentElement.getAttribute("lang") || "en").toLowerCase();
    if (lang.indexOf("fa") === 0) return "fa";
    if (lang.indexOf("ar") === 0) return "ar";
    return "en";
  }

  function toLatinDigits(value) {
    return String(value == null ? "" : value).replace(/[۰-۹]/g, function (ch) {
      return String(ch.charCodeAt(0) - 0x06F0);
    }).replace(/[٠-٩]/g, function (ch) {
      return String(ch.charCodeAt(0) - 0x0660);
    });
  }

  function num(value) {
    const text = String(value == null ? "" : value);
    const current = locale();
    if (current === "fa") {
      return text.replace(/[0-9]/g, function (ch) { return FA_DIGITS[Number(ch)]; });
    }
    if (current === "ar") {
      return text.replace(/[0-9]/g, function (ch) { return AR_DIGITS[Number(ch)]; });
    }
    return text;
  }

  function fromParts(gy, gm, gd, h, m, s) {
    return new Date(gy, gm - 1, gd, h || 0, m || 0, s || 0, 0);
  }

  function parse(value) {
    if (value instanceof Date && !isNaN(value.getTime())) return value;
    if (typeof value === "number") {
      const fromNumber = new Date(value);
      return isNaN(fromNumber.getTime()) ? null : fromNumber;
    }
    const text = toLatinDigits(value).trim();
    if (!text) return null;
    let match = text.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/);
    if (match) {
      return fromParts(+match[1], +match[2], +match[3], +(match[4] || 0), +(match[5] || 0), +(match[6] || 0));
    }
    match = text.match(/^(\d{1,2}):(\d{2})(?::(\d{2}))?$/);
    if (match) {
      const now = new Date();
      return fromParts(now.getFullYear(), now.getMonth() + 1, now.getDate(), +match[1], +match[2], +(match[3] || 0));
    }
    const parsed = new Date(text);
    return isNaN(parsed.getTime()) ? null : parsed;
  }

  function isoDate(value) {
    const date = parse(value) || new Date();
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }

  function isoDateTime(value) {
    const date = parse(value) || new Date();
    return isoDate(date) + "T" + pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds());
  }

  function isoTime(value) {
    const date = parse(value) || new Date();
    return pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds());
  }

  function dateParts(value) {
    const date = parse(value);
    if (!date) return null;
    if (locale() === "fa") return gregorianToJalali(date.getFullYear(), date.getMonth() + 1, date.getDate());
    return { jy: date.getFullYear(), jm: date.getMonth() + 1, jd: date.getDate() };
  }

  function formatDate(value) {
    const date = parse(value);
    if (!date) return "";
    const parts = dateParts(date);
    if (!parts) return "";
    return num(parts.jy + "/" + pad(parts.jm) + "/" + pad(parts.jd));
  }

  function formatTime(value) {
    const date = parse(value);
    if (!date) return "";
    return num(pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds()));
  }

  function formatDateTime(value) {
    const date = parse(value);
    if (!date) return "";
    return formatDate(date) + " " + formatTime(date);
  }

  function formatWeekday(value) {
    const date = parse(value) || new Date();
    const index = date.getDay();
    const current = locale();
    if (current === "fa") return FA_WEEKDAYS[index];
    if (current === "ar") return AR_WEEKDAYS[index];
    return EN_WEEKDAYS[index];
  }

  function monthName(index) {
    const current = locale();
    if (current === "fa") return FA_MONTHS[index];
    if (current === "ar") return AR_MONTHS[index];
    return EN_MONTHS[index];
  }

  function weekdayNames(firstDay) {
    const current = locale();
    const names = current === "fa" ? FA_WEEKDAYS : (current === "ar" ? AR_WEEKDAYS : EN_WEEKDAYS);
    const ordered = [];
    for (let i = 0; i < 7; i += 1) ordered.push(names[(firstDay + i) % 7]);
    return ordered;
  }

  window.OfflineRAG.datetime = {
    locale: locale,
    num: num,
    toLatinDigits: toLatinDigits,
    pad: pad,
    parse: parse,
    isoDate: isoDate,
    isoTime: isoTime,
    isoDateTime: isoDateTime,
    formatDate: formatDate,
    formatTime: formatTime,
    formatDateTime: formatDateTime,
    formatWeekday: formatWeekday,
    monthName: monthName,
    weekdayNames: weekdayNames,
    gregorianToJalali: gregorianToJalali,
    jalaliToGregorian: j2g,
    jalaliMonthLength: jalaliMonthLength,
    FA_MONTHS: FA_MONTHS,
    EN_MONTHS: EN_MONTHS,
    AR_MONTHS: AR_MONTHS,
    FA_WEEKDAYS: FA_WEEKDAYS,
    EN_WEEKDAYS: EN_WEEKDAYS,
    AR_WEEKDAYS: AR_WEEKDAYS,
  };
}());
