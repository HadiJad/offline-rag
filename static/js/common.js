(function () {
  "use strict";

  const SCOPE_KEY = "offline-rag-scope";
  const THEME_KEY = "offline-rag-theme";

  let strings = {};
  try {
    const node = document.getElementById("ui-strings");
    strings = node ? JSON.parse(node.textContent) : {};
  } catch (error) {
    strings = {};
  }

  const lang = (document.documentElement.getAttribute("lang") || "en").toLowerCase();

  function t(key, values) {
    let text = Object.prototype.hasOwnProperty.call(strings, key) ? strings[key] : key;
    if (values && typeof values === "object") {
      Object.keys(values).forEach(function (name) {
        text = text.split("{" + name + "}").join(String(values[name]));
      });
    }
    return text;
  }

  function getCookie(name) {
    const prefix = name + "=";
    const parts = document.cookie ? document.cookie.split(";") : [];
    for (let index = 0; index < parts.length; index += 1) {
      const part = parts[index].trim();
      if (part.indexOf(prefix) === 0) {
        return decodeURIComponent(part.slice(prefix.length));
      }
    }
    return "";
  }

  function csrfToken() {
    const input = document.querySelector("input[name='csrfmiddlewaretoken']");
    return getCookie("csrftoken") || (input ? input.value : "");
  }

  async function api(url, options) {
    const config = Object.assign({ method: "GET", headers: {} }, options || {});
    config.headers = Object.assign({ Accept: "application/json" }, config.headers || {});
    if (config.method !== "GET" && config.method !== "HEAD") {
      config.headers["X-CSRFToken"] = csrfToken();
    }
    if (config.json !== undefined) {
      config.body = JSON.stringify(config.json);
      config.headers["Content-Type"] = "application/json";
      delete config.json;
    }
    const response = await fetch(url, config);
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    if (!response.ok) {
      const failure = new Error((payload && (payload.message || payload.error)) || response.statusText);
      failure.status = response.status;
      failure.payload = payload;
      throw failure;
    }
    return payload;
  }

  function parseJsonScript(id, fallback) {
    const node = document.getElementById(id);
    if (!node) return fallback;
    try {
      const value = JSON.parse(node.textContent);
      return value === null || value === undefined ? fallback : value;
    } catch (error) {
      return fallback;
    }
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function toast(message, kind) {
    const region = document.getElementById("toast-region");
    if (!region) return;
    const item = element("div", "toast toast-" + (kind || "info"), message);
    region.appendChild(item);
    window.setTimeout(function () {
      item.classList.add("toast-out");
      window.setTimeout(function () {
        item.remove();
      }, 220);
    }, 4200);
  }

  function openDialog(dialog) {
    if (!dialog) return;
    if (typeof dialog.showModal === "function") {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute("open", "open");
    }
  }

  function closeDialog(dialog) {
    if (!dialog) return;
    if (typeof dialog.close === "function") {
      dialog.close();
    } else {
      dialog.removeAttribute("open");
    }
  }

  function confirmAction(message, options) {
    const settings = options || {};
    const dialog = document.getElementById("confirm-dialog");
    if (!dialog || typeof dialog.showModal !== "function") {
      return Promise.resolve(window.confirm(message));
    }
    const title = document.getElementById("confirm-dialog-title");
    const body = document.getElementById("confirm-dialog-body");
    const ok = dialog.querySelector("[data-confirm-ok]");
    const cancel = dialog.querySelector("[data-confirm-cancel]");
    if (title) title.textContent = settings.title || t("chat.confirmation_required");
    if (body) {
      body.textContent = "";
      if (settings.content) {
        body.appendChild(settings.content);
      } else {
        body.textContent = message;
      }
    }
    if (ok) ok.textContent = settings.okLabel || t("common.yes");
    if (cancel) cancel.textContent = settings.cancelLabel || t("common.cancel");

    return new Promise(function (resolve) {
      let settled = false;
      function cleanup() {
        ok.removeEventListener("click", onOk);
        cancel.removeEventListener("click", onCancel);
        dialog.removeEventListener("close", onClose);
        body.innerHTML = "";
      }
      function finish(value) {
        if (settled) return;
        settled = true;
        cleanup();
        closeDialog(dialog);
        resolve(value);
      }
      function onOk() { finish(true); }
      function onCancel() { finish(false); }
      function onClose() { if (!settled) { settled = true; cleanup(); resolve(false); } }
      ok.addEventListener("click", onOk);
      cancel.addEventListener("click", onCancel);
      dialog.addEventListener("close", onClose);
      openDialog(dialog);
    });
  }

  function readScope() {
    let stored = null;
    try {
      stored = JSON.parse(window.localStorage.getItem(SCOPE_KEY) || "null");
    } catch (error) {
      stored = null;
    }
    if (!stored || typeof stored !== "object") {
      return { mode: "all", ids: [] };
    }
    const mode = ["all", "selected", "none"].indexOf(stored.mode) >= 0 ? stored.mode : "all";
    const ids = Array.isArray(stored.ids)
      ? stored.ids.map(function (value) { return parseInt(value, 10); }).filter(function (value) { return value > 0; })
      : [];
    return { mode: mode, ids: ids };
  }

  function writeScope(scope) {
    const payload = {
      mode: ["all", "selected", "none"].indexOf(scope.mode) >= 0 ? scope.mode : "all",
      ids: Array.isArray(scope.ids) ? scope.ids.slice() : [],
    };
    try {
      window.localStorage.setItem(SCOPE_KEY, JSON.stringify(payload));
    } catch (error) {
      // Storage can be disabled; the current page still keeps working.
    }
    window.dispatchEvent(new CustomEvent("offline-rag-scope-change", { detail: payload }));
    return payload;
  }

  function readyDocuments(documents) {
    return (documents || []).filter(function (document) { return document && document.ready; });
  }

  function selectedIds(documents, scope) {
    if (!scope || scope.mode !== "selected") return [];
    const available = {};
    (documents || []).forEach(function (document) { available[document.id] = document; });
    return scope.ids.filter(function (id) {
      return available[id] && available[id].ready;
    });
  }

  function scopeRequest(documents, scope) {
    if (scope.mode === "none") {
      return { scope: "none", document_ids: [] };
    }
    if (scope.mode === "selected") {
      const ids = selectedIds(documents, scope);
      if (!ids.length) {
        return { scope: "none", document_ids: [] };
      }
      return { scope: "selected", document_ids: ids };
    }
    return { scope: "all", document_ids: [] };
  }

  function scopeText(documents, scope, kind) {
    const ready = readyDocuments(documents);
    if (scope.mode === "none") {
      return t(kind + "_none");
    }
    if (scope.mode === "selected") {
      const count = selectedIds(documents, scope).length;
      if (!count) return t(kind + "_none");
      return t(kind + "_selected", { count: count });
    }
    return t(kind + "_all", { count: ready.length });
  }

  function highlightQuote(container, text, start, end) {
    if (typeof start !== "number" || typeof end !== "number" || end <= start) {
      container.textContent = text;
      return;
    }
    container.textContent = "";
    container.appendChild(document.createTextNode(text.slice(0, start)));
    const mark = element("mark", "quote-mark", text.slice(start, end));
    container.appendChild(mark);
    container.appendChild(document.createTextNode(text.slice(end)));
  }

  function sourceUrl(documentId, chunkId) {
    const template = document.body.getAttribute("data-source-url-template") || "";
    return template.replace("/0/chunks/0/", "/" + documentId + "/chunks/" + chunkId + "/");
  }

  function pageLabel(source) {
    if (!source || !source.page_start) return "";
    if (source.page_end && source.page_end !== source.page_start) {
      return t("common.pages") + " " + source.page_start + "–" + source.page_end;
    }
    return t("chat.source_page", { page: source.page_start });
  }

  const COPY_ICON =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M5 15V6.5A1.5 1.5 0 0 1 6.5 5H15" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>';

  function copyIconButton(labelKey, attribute) {
    const label = t(labelKey);
    const button = element("button", "icon-button icon-button-small copy-button");
    button.type = "button";
    button.setAttribute(attribute, "");
    button.setAttribute("title", label);
    button.setAttribute("aria-label", label);
    button.innerHTML = COPY_ICON;
    return button;
  }

  function sourceSection(titleText, copyAttribute, copyLabelKey, content) {
    const section = element("section", "source-section");
    const head = element("div", "source-section-head");
    head.appendChild(element("h4", "", titleText));
    head.appendChild(copyIconButton(copyLabelKey, copyAttribute));
    section.appendChild(head);
    section.appendChild(content);
    return section;
  }

  function copyAndNotify(text) {
    return copyText(text).then(function (ok) {
      toast(ok ? t("common.copied") : t("common.error"), ok ? "good" : "bad");
    });
  }

  async function openSource(documentId, chunkId, quote) {
    const dialog = document.getElementById("source-dialog");
    const body = document.getElementById("source-dialog-body");
    if (!dialog || !body) return;
    body.textContent = "";
    body.appendChild(element("p", "muted", t("source.loading")));
    openDialog(dialog);
    try {
      const url = sourceUrl(documentId, chunkId) + "?quote=" + encodeURIComponent(quote || "");
      const payload = await api(url);
      const chunk = payload.chunk || {};
      body.textContent = "";
      const title = element("h3", "source-title", chunk.document_id ? chunk.document_id : "");
      title.textContent = chunk.section_path || t("source.title");
      body.appendChild(title);
      const meta = element("p", "source-meta-line");
      if (chunk.page_start) {
        meta.appendChild(element("span", "", t("source.page", { page: chunk.page_start })));
      }
      if (chunk.section_path) {
        meta.appendChild(element("span", "", t("source.section", { section: chunk.section_path })));
      }
      if (chunk.ocr) meta.appendChild(element("span", "badge", "OCR"));
      if (meta.childNodes.length) body.appendChild(meta);
      if (quote) {
        const quoteBox = element("blockquote", "source-quote", quote);
        quoteBox.setAttribute("dir", "auto");
        body.appendChild(
          sourceSection(
            t("source.quote"),
            "data-copy-source-quote",
            "source.copy_quote",
            quoteBox
          )
        );
      }
      const pre = element("div", "source-full-text");
      pre.setAttribute("dir", "auto");
      if (payload.highlight && payload.matched) {
        highlightQuote(pre, chunk.text || "", payload.highlight.start, payload.highlight.end);
      } else {
        pre.textContent = chunk.text || "";
      }
      body.appendChild(
        sourceSection(
          t("source.full_text"),
          "data-copy-source-full",
          "source.copy_full_text",
          pre
        )
      );
      const note = element(
        "p",
        "muted small",
        payload.matched ? t("source.verified_quote") : t("source.unverified_quote")
      );
      body.appendChild(note);
    } catch (error) {
      body.textContent = "";
      body.appendChild(element("p", "notice notice-bad", error.message || t("chat.source_missing")));
    }
  }

  async function copyText(text) {
    const value = String(text || "");
    if (!value) return false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(value);
        return true;
      }
    } catch (error) {
      // Fall through to the legacy path.
    }
    const area = element("textarea", "clipboard-fallback");
    area.value = value;
    document.body.appendChild(area);
    area.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (error) {
      copied = false;
    }
    area.remove();
    return copied;
  }

  function refreshOnlineIndicator() {
    const indicator = document.querySelector("[data-online-status-url]");
    if (!indicator) return;
    const isSettingsPage = document.body.classList.contains("page-settings");
    if (isSettingsPage) return;
    function apply(state, payload) {
      indicator.setAttribute("data-state", state);
      let label = t("settings.online_disconnected");
      if (state === "connected") {
        const parts = [t("settings.online_connected")];
        if (payload && payload.provider) parts.push(payload.provider);
        if (payload && payload.model) parts.push(payload.model);
        label = parts.join(" · ");
      } else if (state === "checking") {
        label = t("settings.online_checking");
      } else if (state === "disabled") {
        label = t("settings.online_disabled");
      } else if (state === "not_configured") {
        label = t("settings.online_not_configured");
      }
      indicator.setAttribute("title", label);
      indicator.setAttribute("aria-label", label);
      const hidden = document.getElementById("online-llm-indicator-label");
      if (hidden) hidden.textContent = label;
    }
    apply("checking", null);
    fetch(indicator.getAttribute("data-online-status-url"), {
      credentials: "same-origin",
      headers: { Accept: "application/json", "X-Requested-With": "XMLHttpRequest" },
    }).then(function (response) {
      if (!response.ok) throw new Error("status");
      return response.json();
    }).then(function (payload) {
      if (!payload.enabled) {
        apply("disabled", payload);
      } else if (!payload.configured) {
        apply("not_configured", payload);
      } else if (payload.connected) {
        apply("connected", payload);
      } else {
        apply("disconnected", payload);
      }
    }).catch(function () {
      apply("disconnected", null);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", refreshOnlineIndicator);
  } else {
    refreshOnlineIndicator();
  }

  document.addEventListener("click", function (event) {
    const langToggle = event.target.closest("[data-lang-toggle]");
    if (langToggle) {
      const menu = langToggle.closest("[data-lang-menu]");
      const open = menu && !menu.classList.contains("is-open");
      document.querySelectorAll("[data-lang-menu].is-open").forEach(function (item) {
        item.classList.remove("is-open");
        const toggle = item.querySelector("[data-lang-toggle]");
        if (toggle) toggle.setAttribute("aria-expanded", "false");
      });
      if (menu) {
        menu.classList.toggle("is-open", open);
        langToggle.setAttribute("aria-expanded", open ? "true" : "false");
      }
      return;
    }
    if (!event.target.closest("[data-lang-menu]")) {
      document.querySelectorAll("[data-lang-menu].is-open").forEach(function (item) {
        item.classList.remove("is-open");
        const toggle = item.querySelector("[data-lang-toggle]");
        if (toggle) toggle.setAttribute("aria-expanded", "false");
      });
    }
    const close = event.target.closest("[data-dialog-close]");
    if (close) {
      closeDialog(close.closest("dialog"));
      return;
    }
    const source = event.target.closest("[data-source-document]");
    if (source) {
      openSource(
        source.getAttribute("data-source-document"),
        source.getAttribute("data-source-chunk"),
        source.getAttribute("data-source-quote") || ""
      );
      return;
    }
    const copySourceQuote = event.target.closest("[data-copy-source-quote]");
    if (copySourceQuote) {
      const section = copySourceQuote.closest(".source-section");
      const quoteNode = section ? section.querySelector(".source-quote") : null;
      copyAndNotify(quoteNode ? quoteNode.textContent : "");
      return;
    }
    const copySourceFull = event.target.closest("[data-copy-source-full]");
    if (copySourceFull) {
      const section = copySourceFull.closest(".source-section");
      const fullNode = section ? section.querySelector(".source-full-text") : null;
      copyAndNotify(fullNode ? fullNode.textContent : "");
      return;
    }
    const copy = event.target.closest("[data-copy-answer]");
    if (copy) {
      const turn = copy.closest(".turn");
      const answer = turn ? turn.querySelector(".answer-text") : null;
      copyText(answer ? answer.textContent : "").then(function (ok) {
        toast(ok ? t("common.copied") : t("common.error"), ok ? "good" : "bad");
      });
      return;
    }
    const copyQuestion = event.target.closest("[data-copy-question]");
    if (copyQuestion) {
      const turn = copyQuestion.closest(".turn");
      const question = turn ? turn.querySelector(".turn-text") : null;
      copyText(question ? question.textContent : "").then(function (ok) {
        toast(ok ? t("common.copied") : t("common.error"), ok ? "good" : "bad");
      });
      return;
    }
    const copySources = event.target.closest("[data-copy-sources]");
    if (copySources) {
      const sources = copySources.closest(".sources");
      const lines = [];
      if (sources) {
        sources.querySelectorAll(".source-list > li").forEach(function (item, index) {
          const label = item.querySelector(".source-label");
          const name = item.querySelector(".source-name");
          const meta = Array.from(item.querySelectorAll(".source-meta"))
            .map(function (node) { return node.textContent.trim(); })
            .filter(Boolean);
          let header = (label ? label.textContent.trim() : "[" + (index + 1) + "]");
          if (name && name.textContent.trim()) header += " " + name.textContent.trim();
          if (meta.length) header += " (" + meta.join(", ") + ")";
          lines.push(header);
          const sourceLink = item.querySelector(".source-link");
          const quote = item.querySelector("blockquote");
          const quoteText =
            (quote && quote.textContent.trim()) ||
            (sourceLink && (sourceLink.getAttribute("data-source-quote") || "").trim());
          if (quoteText) lines.push(quoteText);
        });
      }
      copyText(lines.join("\n")).then(function (ok) {
        toast(ok ? t("common.copied") : t("common.error"), ok ? "good" : "bad");
      });
      return;
    }
    const closeWindow = event.target.closest("[data-close-window]");
    if (closeWindow) {
      window.close();
    }
  });

  document.addEventListener("submit", function (event) {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    const message = form.getAttribute("data-confirm");
    if (!message || form.dataset.confirmed === "1") return;
    event.preventDefault();
    confirmAction(message, {
      title: t("exit.title"),
      okLabel: t("common.yes"),
      cancelLabel: t("common.cancel"),
    }).then(function (ok) {
      if (!ok) return;
      form.dataset.confirmed = "1";
      form.submit();
    });
  });

  document.addEventListener("change", function (event) {
    const select = event.target;
    if (select.matches && select.matches("[data-auto-submit]")) {
      if (select.form) select.form.submit();
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    document.querySelectorAll("[data-lang-menu].is-open").forEach(function (item) {
      item.classList.remove("is-open");
      const toggle = item.querySelector("[data-lang-toggle]");
      if (toggle) {
        toggle.setAttribute("aria-expanded", "false");
        toggle.focus();
      }
    });
  });

  window.OfflineRAG = {
    lang: lang,
    t: t,
    api: api,
    csrfToken: csrfToken,
    toast: toast,
    confirm: confirmAction,
    openDialog: openDialog,
    closeDialog: closeDialog,
    parseJsonScript: parseJsonScript,
    element: element,
    copyText: copyText,
    openSource: openSource,
    pageLabel: pageLabel,
    THEME_KEY: THEME_KEY,
    SCOPE_KEY: SCOPE_KEY,
    readScope: readScope,
    writeScope: writeScope,
    selectedIds: selectedIds,
    readyDocuments: readyDocuments,
    scopeRequest: scopeRequest,
    scopeText: scopeText,
  };
}());
