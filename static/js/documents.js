(function () {
  "use strict";

  const api = window.OfflineRAG;
  const root = document.getElementById("documents-app");
  if (!api || !root) return;

  const list = document.getElementById("documents-list");
  const empty = document.getElementById("documents-empty");
  const libraryCount = document.getElementById("library-count");
  const scopeDocuments = document.getElementById("scope-documents");
  const scopeCount = document.getElementById("scope-count");
  const scopeSummary = document.getElementById("scope-summary");
  const pollStatus = document.getElementById("poll-status");
  const uploadStatus = document.getElementById("upload-status");
  const uploadList = document.getElementById("upload-list");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");
  const reportDialog = document.getElementById("report-dialog");
  const reportBody = document.getElementById("report-dialog-body");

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

  function renderScope() {
    filterScope();
    scopeDocuments.textContent = "";
    const ready = api.readyDocuments(documents);
    scopeCount.textContent = String(ready.length);
    const radios = root.querySelectorAll("input[name='scope-mode']");
    radios.forEach(function (radio) {
      radio.checked = radio.value === scope.mode;
    });

    if (!documents.length) {
      scopeDocuments.appendChild(api.element("p", "muted small", api.t("docs.empty")));
    }
    documents.forEach(function (document) {
      const row = api.element("label", "scope-row");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = String(document.id);
      input.checked = scope.ids.indexOf(document.id) >= 0;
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
      if (!document.ready) row.classList.add("scope-row-disabled");
      scopeDocuments.appendChild(row);
    });

    if (scope.mode === "none") {
      scopeSummary.textContent = api.t("docs.scope_summary_none");
    } else if (scope.mode === "selected") {
      scopeSummary.textContent = api.t("docs.scope_summary_selected", {
        count: api.selectedIds(documents, scope).length,
      });
    } else {
      scopeSummary.textContent = api.t("docs.scope_summary_all", { count: ready.length });
    }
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

  function renderDocument(document) {
    const card = api.element("article", "document-card " + statusClass(document.status));
    card.setAttribute("data-document-id", String(document.id));

    const head = api.element("div", "document-head");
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
    list.textContent = "";
    libraryCount.textContent = documents.length
      ? documents.length + " " + api.t("common.documents")
      : "";
    empty.hidden = documents.length > 0;
    documents.forEach(function (document) {
      list.appendChild(renderDocument(document));
    });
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
      scope.mode = radio.value;
      if (scope.mode === "selected" && !scope.ids.length) {
        scope.ids = api.readyDocuments(documents).map(function (document) { return document.id; });
      }
      scope = api.writeScope(scope);
      renderScope();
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
      renderScope();
    });
  }
  if (checkNone) {
    checkNone.addEventListener("click", function () {
      scope = api.writeScope({ mode: "selected", ids: [] });
      renderScope();
    });
  }

  scopeDocuments.addEventListener("change", function (event) {
    const input = event.target;
    if (!input.matches || !input.matches("[data-scope-document]")) return;
    const id = parseInt(input.getAttribute("data-scope-document"), 10);
    const ids = scope.ids.slice();
    const position = ids.indexOf(id);
    if (input.checked && position < 0) ids.push(id);
    if (!input.checked && position >= 0) ids.splice(position, 1);
    scope = api.writeScope({ mode: "selected", ids: ids });
    renderScope();
  });

  root.querySelector("[data-refresh-documents]").addEventListener("click", refreshDocuments);

  // ------------------------------------------------------------------
  // Document actions
  // ------------------------------------------------------------------
  list.addEventListener("click", async function (event) {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    const card = button.closest("[data-document-id]");
    if (!card) return;
    const document = byId(parseInt(card.getAttribute("data-document-id"), 10));
    if (!document) return;
    const action = button.getAttribute("data-action");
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
