(function () {
  "use strict";

  const api = window.OfflineRAG;
  const root = document.getElementById("documents-app");
  if (!api || !root) return;

  const list = document.getElementById("documents-list");
  const empty = document.getElementById("documents-empty");
  const libraryCount = document.getElementById("library-count");
  const scopeDocuments = document.getElementById("scope-documents");
  const scopeSelection = document.getElementById("scope-selection");
  const scopeCount = document.getElementById("scope-count");
  const scopeSummary = document.getElementById("scope-summary");
  const pollStatus = document.getElementById("poll-status");
  const uploadStatus = document.getElementById("upload-status");
  const uploadList = document.getElementById("upload-list");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");
  const reportDialog = document.getElementById("report-dialog");
  const reportBody = document.getElementById("report-dialog-body");
  const tableWrap = document.getElementById("documents-table-wrap");
  const VIEW_KEY = "offline-rag-doc-view";

  let view = "cards";
  try {
    const savedView = window.localStorage.getItem(VIEW_KEY);
    if (savedView === "table" || savedView === "cards") view = savedView;
  } catch (error) {
    view = "cards";
  }
  const filters = { q: "", status: "", language: "", created: "" };
  const sortState = { key: "created_at", dir: "desc" };

  const urls = {
    list: root.getAttribute("data-list-url"),
    upload: root.getAttribute("data-upload-url"),
    jobTemplate: root.getAttribute("data-job-url-template"),
    reportTemplate: root.getAttribute("data-report-url-template"),
    deleteTemplate: root.getAttribute("data-delete-url-template"),
    reindexTemplate: root.getAttribute("data-reindex-url-template"),
    retryTemplate: root.getAttribute("data-retry-url-template"),
  };

  let documents = api.parseJsonScript("initial-documents", []);
  let scope = api.readScope();
  let pollTimer = null;

  function byId(id) {
    return documents.find(function (document) { return document.id === id; }) || null;
  }

  function urlFromTemplate(template, id) {
    return String(template || "").replace("/0/", "/" + id + "/");
  }

  function statusClass(status) {
    return "status-" + String(status || "unknown").replace(/[^a-z0-9_-]/gi, "");
  }

  function filterScope() {
    const known = {};
    documents.forEach(function (document) { known[document.id] = true; });
    const filtered = scope.ids.filter(function (id) { return known[id]; });
    if (filtered.length !== scope.ids.length) {
      scope = api.writeScope({ mode: scope.mode, ids: filtered });
    }
    return scope;
  }

  function readyIds() {
    return api.readyDocuments(documents).map(function (document) { return document.id; });
  }

  function enabledScopeIds() {
    const ready = readyIds();
    if (scope.mode === "all") return ready;
    if (scope.mode === "selected") return ready.filter(function (id) {
      return scope.ids.indexOf(id) >= 0;
    });
    return [];
  }

  function isDocumentEnabled(document) {
    if (!document || !document.ready) return false;
    return enabledScopeIds().indexOf(document.id) >= 0;
  }

  function renderScope() {
    filterScope();
    if (!scopeSelection) return;
    scopeDocuments.textContent = "";
    const ready = api.readyDocuments(documents);
    scopeCount.textContent = String(ready.length);
    const radios = root.querySelectorAll("input[name='scope-mode']");
    radios.forEach(function (radio) {
      radio.checked = radio.value === scope.mode;
    });
    scopeSelection.hidden = false;
    const enabledIds = enabledScopeIds();

    if (!documents.length) {
      scopeDocuments.appendChild(api.element("p", "muted small", api.t("docs.empty")));
    }
    documents.forEach(function (document) {
      const enabled = enabledIds.indexOf(document.id) >= 0;
      const row = api.element("label", "scope-row" + (enabled ? " is-enabled" : ""));
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = String(document.id);
      input.checked = enabled;
      input.disabled = !document.ready;
      input.setAttribute("data-scope-document", String(document.id));
      const text = api.element("span", "scope-row-text");
      text.appendChild(api.element("span", "scope-row-name", document.filename));
      text.appendChild(
        api.element(
          "span",
          "scope-row-meta",
          document.status_label ? document.status_label.current : document.status
        )
      );
      row.appendChild(input);
      row.appendChild(text);
      row.appendChild(
        api.element("span", "scope-row-state", api.t(enabled ? "docs.scope_on" : "docs.scope_off"))
      );
      if (!document.ready) row.classList.add("scope-row-disabled");
      scopeDocuments.appendChild(row);
    });

    if (scope.mode === "none") {
      scopeSummary.textContent = api.t("docs.scope_summary_none");
    } else if (scope.mode === "selected") {
      scopeSummary.textContent = api.t("docs.scope_summary_selected", {
        count: enabledIds.length,
      });
    } else {
      scopeSummary.textContent = api.t("docs.scope_summary_all", { count: ready.length });
    }
  }

  function scopeToggleButton(document) {
    if (!document.ready) return null;
    const enabled = isDocumentEnabled(document);
    const title = api.t(
      enabled ? "docs.scope_disable_document" : "docs.scope_enable_document"
    );
    const label = api.t(enabled ? "docs.scope_on" : "docs.scope_off");
    const button = api.element(
      "button",
      "scope-toggle-button scope-led" + (enabled ? " is-enabled" : " is-disabled")
    );
    button.type = "button";
    button.setAttribute("data-action", "toggle-scope");
    button.setAttribute("data-scope-state", enabled ? "on" : "off");
    button.setAttribute("aria-pressed", enabled ? "true" : "false");
    button.title = title;
    button.setAttribute("aria-label", title + ": " + label);
    button.appendChild(api.element("span", "scope-led-dot"));
    button.appendChild(api.element("span", "scope-led-label", label));
    return button;
  }

  function progressBar(value, className) {
    const track = api.element("div", "progress " + (className || ""));
    const bar = api.element("div", "progress-bar");
    const percent = Math.max(0, Math.min(100, parseInt(value, 10) || 0));
    bar.style.width = percent + "%";
    track.appendChild(bar);
    track.setAttribute("role", "progressbar");
    track.setAttribute("aria-valuemin", "0");
    track.setAttribute("aria-valuemax", "100");
    track.setAttribute("aria-valuenow", String(percent));
    return { track: track, bar: bar };
  }

  // ------------------------------------------------------------------
  // Filters, sorting and table view
  // ------------------------------------------------------------------
  function hasActiveFilters() {
    return Boolean(
      filters.q || filters.status || filters.language || filters.created
    );
  }

  function filteredDocuments() {
    const query = filters.q.trim().toLowerCase();
    return documents.filter(function (document) {
      if (query && String(document.filename || "").toLowerCase().indexOf(query) < 0) return false;
      if (filters.status && document.status !== filters.status) return false;
      if (filters.language && String(document.language || "") !== filters.language) return false;
      if (filters.created) {
        const created = String(document.created_at || "").slice(0, 10);
        if (created !== filters.created) return false;
      }
      return true;
    });
  }

  function sortValue(document, key) {
    if (key === "pages") return Number(document.page_count || 0);
    if (key === "chunks") return Number(document.chunk_count || 0);
    if (key === "size") return Number(document.file_size || 0);
    if (key === "filename") return String(document.filename || "").toLowerCase();
    if (key === "language") return String(document.language || "");
    if (key === "status") return String(document.status || "");
    return String(document.created_at || "");
  }

  function sortedDocuments(rows) {
    const copy = rows.slice();
    const direction = sortState.dir === "asc" ? 1 : -1;
    copy.sort(function (a, b) {
      const left = sortValue(a, sortState.key);
      const right = sortValue(b, sortState.key);
      if (left < right) return -1 * direction;
      if (left > right) return 1 * direction;
      return 0;
    });
    return copy;
  }

  function filterOptionsFor(kind) {
    const seen = {};
    const options = [];
    documents.forEach(function (document) {
      const value = kind === "status" ? String(document.status || "") : String(document.language || "");
      if (value in seen) return;
      seen[value] = true;
      let label = value;
      if (kind === "status") {
        label = document.status_label ? document.status_label.current : value;
      } else {
        label = document.language_label ? document.language_label.current : value;
      }
      options.push({ value: value, label: label });
    });
    return options;
  }

  function populateFilterOptions() {
    root.querySelectorAll("select[data-filter]").forEach(function (select) {
      const kind = select.getAttribute("data-filter");
      if (kind !== "status" && kind !== "language") return;
      const current = filters[kind] || "";
      select.textContent = "";
      const all = document.createElement("option");
      all.value = "";
      all.textContent = api.t("filters.all");
      select.appendChild(all);
      filterOptionsFor(kind).forEach(function (item) {
        const option = document.createElement("option");
        option.value = item.value;
        option.textContent = item.label;
        select.appendChild(option);
      });
      select.value = current;
    });
  }

  function syncFilterControls() {
    root.querySelectorAll("[data-filter]").forEach(function (control) {
      const key = control.getAttribute("data-filter");
      if (key === "q") {
        if (control.value !== filters.q) control.value = filters.q;
      } else if (key === "status" || key === "language") {
        control.value = filters[key] || "";
      } else if (key === "created") {
        if (api.pickers) api.pickers.setValue(control, filters.created || "", true);
        else control.value = api.datetime.formatDate(filters.created || "");
      }
    });
  }

  function actionButtons(document) {
    const actions = api.element("div", "document-actions");
    const scopeToggle = scopeToggleButton(document);
    if (scopeToggle) actions.appendChild(scopeToggle);
    if (document.report_available) {
      const report = api.element("button", "text-button", api.t("common.report"));
      report.type = "button";
      report.setAttribute("data-action", "report");
      actions.appendChild(report);
    }
    if (document.can_retry || document.status === "failed") {
      const retry = api.element("button", "text-button", api.t("common.retry"));
      retry.type = "button";
      retry.setAttribute("data-action", "retry");
      actions.appendChild(retry);
    }
    if (document.status !== "uploaded") {
      const reindex = api.element("button", "text-button", api.t("common.reindex"));
      reindex.type = "button";
      reindex.setAttribute("data-action", "reindex");
      reindex.disabled = document.processing;
      actions.appendChild(reindex);
    }
    const remove = api.element("button", "text-button text-danger", api.t("common.delete"));
    remove.type = "button";
    remove.setAttribute("data-action", "delete");
    remove.disabled = document.processing && document.status !== "failed";
    actions.appendChild(remove);
    return actions;
  }

  function buildFilterControl(kind) {
    if (kind === "q") {
      const input = document.createElement("input");
      input.type = "search";
      input.setAttribute("data-filter", "q");
      input.className = "table-filter-input";
      input.placeholder = api.t("filters.search_placeholder");
      input.setAttribute("aria-label", api.t("filters.search"));
      return input;
    }
    if (kind === "status" || kind === "language") {
      const select = document.createElement("select");
      select.setAttribute("data-filter", kind);
      select.className = "table-filter-input";
      select.setAttribute("aria-label", api.t("filters." + kind));
      return select;
    }
    if (kind === "created") {
      const wrap = api.element("span", "picker-wrap");
      const input = document.createElement("input");
      input.type = "text";
      input.setAttribute("data-filter", "created");
      input.setAttribute("data-picker", "");
      input.setAttribute("data-picker-mode", "date");
      input.setAttribute("readonly", "readonly");
      input.className = "table-filter-input";
      input.placeholder = api.t("filters.any_date");
      input.setAttribute("aria-label", api.t("filters.created"));
      const clear = api.element("button", "picker-clear", "×");
      clear.type = "button";
      clear.setAttribute("data-clear-filter", "created");
      clear.setAttribute("aria-label", api.t("picker.clear_value"));
      wrap.appendChild(input);
      wrap.appendChild(clear);
      return wrap;
    }
    return null;
  }

  function renderTable(rows) {
    if (!tableWrap) return;
    tableWrap.textContent = "";
    if (view !== "table") {
      tableWrap.hidden = true;
      return;
    }
    tableWrap.hidden = false;

    const table = api.element("table", "data-table documents-table");
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");
    const filterRow = api.element("tr", "table-filter-row");
    const columns = [
      { key: "filename", filter: "q" },
      { key: "status", filter: "status" },
      { key: "language", filter: "language" },
      { key: "pages", filter: null },
      { key: "chunks", filter: null },
      { key: "size", filter: null },
      { key: "created", filter: "created" },
      { key: "actions", filter: "clear" },
    ];
    columns.forEach(function (column) {
      const th = document.createElement("th");
      th.scope = "col";
      if (column.key === "actions") {
        th.textContent = api.t("table." + column.key);
      } else {
        const label = api.t("table." + (column.key === "created" ? "created" : column.key));
        const button = api.element("button", "table-sort", label);
        button.type = "button";
        button.setAttribute("data-sort", column.key);
        button.setAttribute("aria-label", api.t("table.sort_column", { column: label }));
        if (sortState.key === column.key) {
          button.classList.add("is-sorted");
          button.appendChild(api.element("span", "sort-arrow", sortState.dir === "asc" ? "▲" : "▼"));
        }
        th.appendChild(button);
      }
      headRow.appendChild(th);

      const filterCell = document.createElement("th");
      filterCell.scope = "col";
      filterCell.className = "table-filter-cell";
      if (column.filter === "clear") {
        const clear = api.element("button", "text-button", api.t("filters.clear"));
        clear.type = "button";
        clear.setAttribute("data-clear-filters", "");
        clear.disabled = !hasActiveFilters();
        filterCell.appendChild(clear);
      } else if (column.filter) {
        const control = buildFilterControl(column.filter);
        if (control) filterCell.appendChild(control);
      }
      filterRow.appendChild(filterCell);
    });
    thead.appendChild(headRow);
    thead.appendChild(filterRow);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    const sorted = sortedDocuments(rows);
    if (!sorted.length) {
      const emptyRow = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = columns.length;
      cell.className = "table-empty";
      cell.textContent = documents.length
        ? api.t("docs.no_matches")
        : api.t("docs.empty");
      emptyRow.appendChild(cell);
      tbody.appendChild(emptyRow);
    }
    sorted.forEach(function (document) {
      const row = document.createElement("tr");
      const enabled = isDocumentEnabled(document);
      row.className = enabled ? "is-scope-on" : "is-scope-off";
      row.setAttribute("data-document-id", String(document.id));
      row.setAttribute("data-scope-enabled", enabled ? "true" : "false");
      const nameCell = document.createElement("td");
      nameCell.className = "cell-filename";
      nameCell.textContent = document.filename;
      nameCell.title = document.filename;
      row.appendChild(nameCell);
      const statusCell = document.createElement("td");
      statusCell.appendChild(
        api.element("span", "badge " + (document.ready ? "badge-good" : ""), document.status_label.current)
      );
      row.appendChild(statusCell);
      row.appendChild(
        api.element("td", "", document.language_label ? document.language_label.current : api.t("common.na"))
      );
      row.appendChild(api.element("td", "cell-number", api.datetime.num(document.page_count || 0)));
      row.appendChild(api.element("td", "cell-number", api.datetime.num(document.chunk_count || 0)));
      row.appendChild(api.element("td", "cell-number", api.datetime.num(document.file_size_human || "")));
      row.appendChild(
        api.element("td", "cell-date", document.created_at ? api.datetime.formatDateTime(document.created_at) : api.t("common.na"))
      );
      const actionCell = document.createElement("td");
      actionCell.className = "cell-actions";
      actionCell.appendChild(actionButtons(document));
      row.appendChild(actionCell);
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
    tableWrap.appendChild(table);

    populateFilterOptions();
    syncFilterControls();
    if (api.pickers) api.pickers.attachAll(tableWrap);
  }

  function updateViewButtons() {
    root.querySelectorAll("[data-view]").forEach(function (button) {
      const active = button.getAttribute("data-view") === view;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function renderDocument(document) {
    const enabled = isDocumentEnabled(document);
    const card = api.element(
      "article",
      "document-card " +
        statusClass(document.status) +
        (enabled ? " is-scope-on" : " is-scope-off")
    );
    card.setAttribute("data-document-id", String(document.id));
    card.setAttribute("data-scope-enabled", enabled ? "true" : "false");

    const head = api.element("div", "document-head");
    const scopeToggle = scopeToggleButton(document);
    if (scopeToggle) head.appendChild(scopeToggle);
    const titleWrap = api.element("div", "document-title");
    titleWrap.appendChild(api.element("h3", "", document.filename));
    const meta = api.element("p", "document-meta");
    meta.appendChild(api.element("span", "badge " + (document.ready ? "badge-good" : ""), document.status_label.current));
    if (document.language_label) {
      meta.appendChild(api.element("span", "badge", document.language_label.current));
    }
    if (document.file_size_human) meta.appendChild(api.element("span", "", document.file_size_human));
    if (document.page_count || document.chunk_count) {
      meta.appendChild(
        api.element(
          "span",
          "",
          api.t("docs.pages_chunks", { pages: document.page_count, chunks: document.chunk_count })
        )
      );
    }
    if (document.ocr_page_count) {
      meta.appendChild(
        api.element(
          "span",
          "",
          api.t("docs.ocr_summary", {
            pages: document.ocr_page_count,
            confidence: document.ocr_confidence === null || document.ocr_confidence === undefined
              ? api.t("common.na")
              : Math.round(document.ocr_confidence * 100) + "%",
          })
        )
      );
    }
    if (document.retrieval_mode) {
      meta.appendChild(api.element("span", "badge", document.retrieval_mode));
    }
    titleWrap.appendChild(meta);
    head.appendChild(titleWrap);
    card.appendChild(head);

    if (document.processing || (document.status !== "ready" && document.progress > 0)) {
      const bar = progressBar(document.progress, document.status === "failed" ? "progress-bad" : "");
      card.appendChild(bar.track);
      if (document.job && document.job.stage_label) {
        const stage = document.job.stage_label[api.lang] || document.job.stage_label.en || "";
        const eta = document.job.eta_seconds;
        card.appendChild(
          api.element(
            "p",
            "document-progress-label",
            stage + " · " + document.progress + "%" + (eta ? " · " + api.t("common.eta", { seconds: eta }) : "")
          )
        );
      }
    }

    if (document.last_error) {
      card.appendChild(api.element("p", "notice notice-bad", document.last_error));
    }

    const actions = api.element("div", "document-actions");
    if (document.report_available) {
      const report = api.element("button", "text-button", api.t("common.report"));
      report.type = "button";
      report.setAttribute("data-action", "report");
      actions.appendChild(report);
    }
    if (document.can_retry || document.status === "failed") {
      const retry = api.element("button", "text-button", api.t("common.retry"));
      retry.type = "button";
      retry.setAttribute("data-action", "retry");
      actions.appendChild(retry);
    }
    if (document.status !== "uploaded") {
      const reindex = api.element("button", "text-button", api.t("common.reindex"));
      reindex.type = "button";
      reindex.setAttribute("data-action", "reindex");
      reindex.disabled = document.processing;
      actions.appendChild(reindex);
    }
    const remove = api.element("button", "text-button text-danger", api.t("common.delete"));
    remove.type = "button";
    remove.setAttribute("data-action", "delete");
    remove.disabled = document.processing && document.status !== "failed";
    actions.appendChild(remove);
    card.appendChild(actions);
    return card;
  }

  function renderDocuments() {
    const rows = sortedDocuments(filteredDocuments());
    const active = hasActiveFilters();
    list.textContent = "";
    if (view === "table") {
      list.hidden = true;
    } else {
      list.hidden = false;
      rows.forEach(function (document) {
        list.appendChild(renderDocument(document));
      });
    }
    renderTable(rows);
    updateViewButtons();
    populateFilterOptions();
    syncFilterControls();

    if (active) {
      libraryCount.textContent = api.t("filters.results", {
        shown: api.datetime.num(rows.length),
        total: api.datetime.num(documents.length),
      });
    } else {
      libraryCount.textContent = documents.length
        ? api.datetime.num(documents.length) + " " + api.t("common.documents")
        : "";
    }
    if (empty) {
      empty.hidden = rows.length > 0 || view === "table";
      const title = empty.querySelector("h3");
      const hint = empty.querySelector("p");
      if (title) title.textContent = documents.length && active ? api.t("docs.no_matches") : api.t("docs.empty");
      if (hint) hint.hidden = Boolean(documents.length && active);
    }
    renderScope();
  }

  function schedulePoll() {
    if (pollTimer) {
      window.clearTimeout(pollTimer);
      pollTimer = null;
    }
    const processing = documents.some(function (document) { return document.processing; });
    pollStatus.hidden = !processing;
    if (!processing) return;
    pollTimer = window.setTimeout(refreshDocuments, 1000);
  }

  async function refreshDocuments() {
    try {
      const payload = await api.api(urls.list);
      documents = payload.documents || [];
      renderDocuments();
    } catch (error) {
      api.toast(error.message || api.t("common.error"), "bad");
    } finally {
      schedulePoll();
    }
  }

  root.querySelectorAll("input[name='scope-mode']").forEach(function (radio) {
    radio.addEventListener("change", function () {
      const next = { mode: radio.value, ids: scope.ids.slice() };
      if (next.mode === "selected" && !next.ids.length) {
        next.ids = api.readyDocuments(documents).map(function (document) { return document.id; });
      }
      scope = api.writeScope(next);
      renderDocuments();
    });
  });

  const checkAll = root.querySelector("[data-scope-check-all]");
  const checkNone = root.querySelector("[data-scope-check-none]");
  if (checkAll) {
    checkAll.addEventListener("click", function () {
      scope = api.writeScope({
        mode: "selected",
        ids: api.readyDocuments(documents).map(function (document) { return document.id; }),
      });
      renderDocuments();
    });
  }
  if (checkNone) {
    checkNone.addEventListener("click", function () {
      scope = api.writeScope({ mode: "none", ids: [] });
      renderDocuments();
    });
  }

  scopeDocuments.addEventListener("change", function (event) {
    const input = event.target;
    if (!input.matches || !input.matches("[data-scope-document]")) return;
    const id = parseInt(input.getAttribute("data-scope-document"), 10);
    const ids = enabledScopeIds();
    const position = ids.indexOf(id);
    if (input.checked && position < 0) ids.push(id);
    if (!input.checked && position >= 0) ids.splice(position, 1);
    scope = api.writeScope({ mode: "selected", ids: ids });
    renderDocuments();
  });

  root.querySelector("[data-refresh-documents]").addEventListener("click", refreshDocuments);

  root.addEventListener("click", function (event) {
    const viewButton = event.target.closest("[data-view]");
    if (viewButton) {
      view = viewButton.getAttribute("data-view") === "table" ? "table" : "cards";
      try {
        window.localStorage.setItem(VIEW_KEY, view);
      } catch (error) {
        // The current page still keeps the chosen view.
      }
      renderDocuments();
      return;
    }
    const clearAll = event.target.closest("[data-clear-filters]");
    if (clearAll) {
      filters.q = "";
      filters.status = "";
      filters.language = "";
      filters.created = "";
      if (api.pickers) api.pickers.close();
      syncFilterControls();
      renderDocuments();
      return;
    }
    const clearField = event.target.closest("[data-clear-filter]");
    if (clearField) {
      const key = clearField.getAttribute("data-clear-filter");
      if (Object.prototype.hasOwnProperty.call(filters, key)) {
        filters[key] = "";
        syncFilterControls();
        renderDocuments();
      }
      return;
    }
    const sortButton = event.target.closest("[data-sort]");
    if (sortButton) {
      const key = sortButton.getAttribute("data-sort");
      if (sortState.key === key) {
        sortState.dir = sortState.dir === "asc" ? "desc" : "asc";
      } else {
        sortState.key = key;
        sortState.dir = key === "filename" ? "asc" : "desc";
      }
      renderDocuments();
    }
  });

  root.addEventListener("input", function (event) {
    const control = event.target.closest("[data-filter]");
    if (!control) return;
    const key = control.getAttribute("data-filter");
    if (key !== "q") return;
    const inTable = Boolean(control.closest("#documents-table-wrap"));
    const caret = typeof control.selectionStart === "number" ? control.selectionStart : null;
    filters.q = control.value;
    renderDocuments();
    let target = null;
    root.querySelectorAll('[data-filter="q"]').forEach(function (candidate) {
      if (Boolean(candidate.closest("#documents-table-wrap")) === inTable) target = candidate;
    });
    if (target) {
      target.focus();
      if (caret !== null) {
        try { target.setSelectionRange(caret, caret); } catch (error) { /* not a text input */ }
      }
    }
  });

  root.addEventListener("change", function (event) {
    const control = event.target.closest("[data-filter]");
    if (!control) return;
    const key = control.getAttribute("data-filter");
    if (key === "created") {
      filters.created = control.getAttribute("data-value") || "";
    } else if (key === "status" || key === "language") {
      filters[key] = control.value;
    } else {
      return;
    }
    syncFilterControls();
    renderDocuments();
  });

  // ------------------------------------------------------------------
  // Document actions
  // ------------------------------------------------------------------
  root.addEventListener("click", async function (event) {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    const card = button.closest("[data-document-id]");
    if (!card) return;
    const document = byId(parseInt(card.getAttribute("data-document-id"), 10));
    if (!document) return;
    const action = button.getAttribute("data-action");
    if (action === "toggle-scope") {
      const ids = enabledScopeIds();
      const position = ids.indexOf(document.id);
      if (position >= 0) ids.splice(position, 1);
      else ids.push(document.id);
      scope = api.writeScope({ mode: "selected", ids: ids });
      renderDocuments();
      return;
    }
    button.disabled = true;
    try {
      if (action === "report") {
        await openReport(document);
      } else if (action === "delete") {
        const ok = await api.confirm(
          api.t("common.confirm_delete_document", { name: document.filename }),
          { title: api.t("common.delete"), okLabel: api.t("common.delete") }
        );
        if (!ok) return;
        await api.api(urlFromTemplate(urls.deleteTemplate, document.id), { method: "POST" });
        api.toast(api.t("common.delete"), "good");
        await refreshDocuments();
      } else if (action === "retry") {
        await api.api(urlFromTemplate(urls.retryTemplate, document.id), { method: "POST" });
        api.toast(api.t("docs.status.queued"), "good");
        await refreshDocuments();
      } else if (action === "reindex") {
        await api.api(urlFromTemplate(urls.reindexTemplate, document.id), { method: "POST" });
        api.toast(api.t("docs.status.queued"), "good");
        await refreshDocuments();
      }
    } catch (error) {
      if (error.status === 409 && error.payload && error.payload.message) {
        api.toast(error.payload.message, "warn");
      } else {
        api.toast(error.message || api.t("common.error"), "bad");
      }
    } finally {
      button.disabled = false;
    }
  });

  function reportValue(value, depth) {
    if (value === null || value === undefined) return api.element("span", "muted", api.t("common.na"));
    if (typeof value === "boolean") {
      return api.element("span", "", value ? api.t("common.on") : api.t("common.off"));
    }
    if (Array.isArray(value)) {
      if (!value.length) return api.element("span", "muted", api.t("common.none"));
      if (value.every(function (item) { return typeof item !== "object" || item === null; })) {
        return api.element("span", "", value.join(", "));
      }
    }
    if (typeof value === "object") {
      if (depth > 3) {
        const pre = api.element("pre", "report-json", JSON.stringify(value, null, 2));
        return pre;
      }
      const list = api.element("dl", "report-list");
      Object.keys(value).forEach(function (key) {
        const row = api.element("div", "report-row");
        row.appendChild(api.element("dt", "", key.replace(/_/g, " ")));
        const description = api.element("dd");
        description.appendChild(reportValue(value[key], depth + 1));
        row.appendChild(description);
        list.appendChild(row);
      });
      return list;
    }
    return api.element("span", "", String(value));
  }

  async function openReport(document) {
    reportBody.textContent = "";
    reportBody.appendChild(api.element("p", "muted", api.t("common.loading")));
    api.openDialog(reportDialog);
    try {
      const payload = await api.api(urlFromTemplate(urls.reportTemplate, document.id));
      reportBody.textContent = "";
      reportBody.appendChild(api.element("h3", "source-title", document.filename));
      if (!payload.available) {
        reportBody.appendChild(api.element("p", "muted", api.t("docs.report_empty")));
        return;
      }
      reportBody.appendChild(reportValue(payload.report, 0));
    } catch (error) {
      reportBody.textContent = "";
      reportBody.appendChild(api.element("p", "notice notice-bad", error.message || api.t("common.error")));
    }
  }

  // ------------------------------------------------------------------
  // Upload
  // ------------------------------------------------------------------
  function browse() {
    if (fileInput) fileInput.click();
  }

  if (dropzone) {
    dropzone.addEventListener("click", function (event) {
      if (event.target.closest("button")) return;
      browse();
    });
    dropzone.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        browse();
      }
    });
    ["dragenter", "dragover"].forEach(function (name) {
      dropzone.addEventListener(name, function (event) {
        event.preventDefault();
        dropzone.classList.add("dropzone-active");
      });
    });
    ["dragleave", "dragend"].forEach(function (name) {
      dropzone.addEventListener(name, function () {
        dropzone.classList.remove("dropzone-active");
      });
    });
    dropzone.addEventListener("drop", function (event) {
      event.preventDefault();
      dropzone.classList.remove("dropzone-active");
      if (event.dataTransfer && event.dataTransfer.files) {
        uploadFiles(event.dataTransfer.files);
      }
    });
  }

  const browseButton = root.querySelector("[data-browse-files]");
  if (browseButton) browseButton.addEventListener("click", browse);
  if (fileInput) {
    fileInput.addEventListener("change", function () {
      if (fileInput.files && fileInput.files.length) uploadFiles(fileInput.files);
      fileInput.value = "";
    });
  }

  function updateUploadRow(row, percent, label, failed) {
    const bar = row.querySelector(".progress-bar");
    if (bar) bar.style.width = Math.max(0, Math.min(100, percent)) + "%";
    const track = row.querySelector(".progress");
    if (track) track.setAttribute("aria-valuenow", String(Math.max(0, Math.min(100, percent))));
    const text = row.querySelector(".upload-row-label");
    if (text) text.textContent = label;
    if (failed) row.classList.add("upload-row-failed");
  }

  function addUploadRow(name, document, job) {
    const row = api.element("li", "upload-row");
    row.setAttribute("data-upload-name", name);
    const head = api.element("div", "upload-row-head");
    head.appendChild(api.element("span", "upload-row-name", name));
    head.appendChild(api.element("span", "upload-row-label", api.t("docs.upload_done")));
    row.appendChild(head);
    const bar = progressBar(document ? document.progress : 0);
    row.appendChild(bar.track);
    uploadList.prepend(row);
    if (job && (job.status === "queued" || job.status === "running")) {
      row.setAttribute("data-job-id", String(job.id));
      updateUploadRow(
        row,
        document ? document.progress : 0,
        job.stage_label ? (job.stage_label[api.lang] || job.stage_label.en) : api.t("docs.status.queued")
      );
      pollUploadJob(row, job.id);
    }
    return row;
  }

  async function pollUploadJob(row, jobId) {
    try {
      const payload = await api.api(urlFromTemplate(urls.jobTemplate, jobId));
      const job = payload.job || {};
      const stage = job.stage_label ? (job.stage_label[api.lang] || job.stage_label.en || "") : "";
      updateUploadRow(
        row,
        job.progress || 0,
        stage + " · " + (job.progress || 0) + "%",
        job.status === "failed"
      );
      if (job.status === "succeeded" || job.status === "failed") {
        row.removeAttribute("data-job-id");
        if (job.status === "succeeded") {
          updateUploadRow(row, 100, api.t("docs.upload_done"));
        } else {
          updateUploadRow(row, job.progress || 0, job.error || api.t("docs.upload_failed"), true);
        }
        await refreshDocuments();
        return;
      }
      row._pollTimer = window.setTimeout(function () { pollUploadJob(row, jobId); }, 1000);
    } catch (error) {
      row.removeAttribute("data-job-id");
      updateUploadRow(row, 0, error.message || api.t("docs.upload_failed"), true);
    }
  }

  function uploadFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) {
      api.toast(api.t("docs.upload_none"), "warn");
      return;
    }
    const form = new FormData();
    files.forEach(function (file) { form.append("files", file, file.name); });
    const row = addUploadRow(
      files.length === 1 ? files[0].name : files.length + " " + api.t("common.documents"),
      null,
      null
    );
    updateUploadRow(row, 0, api.t("docs.uploading"));
    uploadStatus.textContent = api.t("docs.uploading");

    const xhr = new XMLHttpRequest();
    xhr.open("POST", urls.upload, true);
    xhr.setRequestHeader("X-CSRFToken", api.csrfToken());
    xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.addEventListener("progress", function (event) {
      if (!event.lengthComputable) return;
      const percent = Math.round((event.loaded / event.total) * 100);
      updateUploadRow(row, percent, api.t("docs.upload_progress", { percent: percent }));
    });
    xhr.addEventListener("load", function () {
      let payload = null;
      try { payload = JSON.parse(xhr.responseText); } catch (error) { payload = null; }
      if (xhr.status < 200 || xhr.status >= 300 || !payload) {
        updateUploadRow(row, 0, (payload && payload.message) || api.t("docs.upload_failed"), true);
        uploadStatus.textContent = api.t("docs.upload_failed");
        api.toast((payload && payload.message) || api.t("docs.upload_failed"), "bad");
        return;
      }
      updateUploadRow(row, 100, api.t("docs.upload_done"));
      (payload.results || []).forEach(function (result) {
        if (result.job) {
          const jobRow = addUploadRow(
            result.document ? result.document.filename : (result.message || api.t("docs.upload_done")),
            result.document,
            result.job
          );
          void jobRow;
        }
      });
      (payload.errors || []).forEach(function (failure) {
        const failed = addUploadRow(failure.filename || api.t("common.unknown"), null, null);
        updateUploadRow(failed, 0, failure.message || api.t("docs.upload_failed"), true);
      });
      const parts = [];
      if (payload.created) parts.push(api.t("docs.message.created"));
      if (payload.replaced) parts.push(api.t("docs.message.replaced"));
      uploadStatus.textContent = parts.join(" · ") || api.t("docs.upload_done");
      row.remove();
      refreshDocuments();
    });
    xhr.addEventListener("error", function () {
      updateUploadRow(row, 0, api.t("docs.upload_failed"), true);
      uploadStatus.textContent = api.t("docs.upload_failed");
      api.toast(api.t("docs.upload_failed"), "bad");
    });
    xhr.send(form);
  }

  renderDocuments();
  schedulePoll();
}());
