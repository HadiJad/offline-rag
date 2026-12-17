(function () {
  "use strict";

  const api = window.OfflineRAG;
  const root = document.getElementById("chat-app");
  if (!api || !root) return;

  const messages = document.getElementById("messages");
  const emptyState = document.getElementById("chat-empty");
  const form = document.getElementById("chat-form");
  const input = document.getElementById("question-input");
  const sendButton = document.getElementById("send-button");
  const stopButton = document.getElementById("stop-button");
  const composerStatus = document.getElementById("composer-status");
  const scopeIndicator = document.getElementById("scope-indicator");
  const directNotice = document.getElementById("direct-mode-notice");
  const conversationList = document.getElementById("conversation-list");
  const modelSelect = document.getElementById("chat-model-select");
  const modelConnection = document.getElementById("model-connection");
  const modelConnectionLabel = document.getElementById("model-connection-label");

  const urls = {
    stream: root.getAttribute("data-stream-url"),
    stop: root.getAttribute("data-stop-url"),
    conversations: root.getAttribute("data-conversations-url"),
    deleteTemplate: root.getAttribute("data-delete-url-template"),
    documents: root.getAttribute("data-documents-url"),
    chatTemplate: root.getAttribute("data-chat-url-template"),
    chatPage: root.getAttribute("data-chat-page"),
    chatModel: root.getAttribute("data-chat-model-url"),
    onlineModels: root.getAttribute("data-chat-online-models-url"),
    onlineStatus: root.getAttribute("data-chat-online-status-url"),
  };

  let documents = api.parseJsonScript("initial-documents", []);
  let scope = api.readScope();
  let currentConversation = parseInt(root.getAttribute("data-conversation-id"), 10) || null;
  let active = null;
  let pendingDirect = null;
  let chatModels = api.parseJsonScript("chat-models", { local: [], online: {}, selected: "" });
  let llmStatus = api.parseJsonScript("llm-status", {});
  let previousModelValue = modelSelect ? modelSelect.value : "";
  let onlineModelsLoaded = false;
  let onlineModelsLoading = false;

  const COPY_ICON =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M5 15V6.5A1.5 1.5 0 0 1 6.5 5H15" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>';

  function copyIconButton(labelKey, attribute) {
    const label = api.t(labelKey);
    const button = api.element("button", "icon-button icon-button-small copy-button");
    button.type = "button";
    button.setAttribute(attribute, "");
    button.setAttribute("title", label);
    button.setAttribute("aria-label", label);
    button.innerHTML = COPY_ICON;
    return button;
  }

  function makeGenerationId() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID().replace(/-/g, "");
    }
    return "g" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }

  function chatUrl(conversationId) {
    return String(urls.chatTemplate || "").replace("/0/", "/" + conversationId + "/");
  }

  function scrollToBottom() {
    const behavior = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "auto"
      : "smooth";
    try {
      messages.lastElementChild && messages.lastElementChild.scrollIntoView({ block: "end", behavior: behavior });
    } catch (error) {
      window.scrollTo(0, document.body.scrollHeight);
    }
  }

  function updateScope() {
    const request = api.scopeRequest(documents, scope);
    scopeIndicator.textContent = api.scopeText(documents, scope, "chat.scope_indicator");
    directNotice.hidden = request.scope !== "none";
    const direct = request.scope === "none";
    directNotice.textContent = api.t("chat.scope_indicator_none");
    return request;
  }

  function filterScope() {
    const known = {};
    documents.forEach(function (document) { known[document.id] = true; });
    const filtered = scope.ids.filter(function (id) { return known[id]; });
    if (filtered.length !== scope.ids.length) {
      scope = api.writeScope({ mode: scope.mode, ids: filtered });
    }
  }

  async function loadDocuments() {
    try {
      const payload = await api.api(urls.documents);
      documents = payload.documents || [];
      filterScope();
      updateScope();
    } catch (error) {
      // The initially embedded list is still usable.
    }
  }

  function createUserTurn(question) {
    const article = api.element("article", "turn turn-user");
    const head = api.element("div", "turn-head");
    head.appendChild(api.element("span", "turn-role", api.t("chat.you")));
    article.appendChild(head);
    const text = api.element("div", "turn-text", question);
    text.setAttribute("dir", "auto");
    article.appendChild(text);
    const actions = api.element("div", "turn-actions");
    actions.appendChild(copyIconButton("chat.copy_question", "data-copy-question"));
    article.appendChild(actions);
    return article;
  }

  function createAssistantTurn(question) {
    const article = api.element("article", "turn turn-assistant turn-streaming");
    article.setAttribute("aria-busy", "true");
    const head = api.element("div", "turn-head");
    head.appendChild(api.element("span", "turn-role", api.t("chat.assistant")));
    const status = api.element("span", "turn-status", api.t("chat.thinking"));
    head.appendChild(status);
    article.appendChild(head);
    const answer = api.element("div", "turn-text answer-text");
    answer.setAttribute("dir", "auto");
    article.appendChild(answer);
    article._question = question;
    return article;
  }

  function addBadge(head, text, kind) {
    if (!text) return;
    head.appendChild(api.element("span", "badge " + (kind || ""), text));
  }

  function confidenceLabel(label) {
    if (label === "high") return api.t("chat.confidence_high");
    if (label === "medium") return api.t("chat.confidence_medium");
    return api.t("chat.confidence_low");
  }

  function sourceList(sources) {
    const items = sources || [];
    const wrapper = api.element("details", "sources");
    const summary = api.element("summary", "sources-head");
    summary.setAttribute("title", api.t("chat.sources_expand"));

    const title = api.element("span", "sources-title");
    title.appendChild(api.element("span", "sources-link", api.t("chat.sources")));
    title.appendChild(api.element("span", "sources-count", "(" + items.length + ")"));
    summary.appendChild(title);

    const summaryText = api.element("span", "sources-summary");
    summaryText.setAttribute("dir", "auto");
    items.slice(0, 2).forEach(function (source) {
      const label = source.label || source.source_index;
      summaryText.appendChild(
        api.element("span", "source-summary-item", "[" + label + "] " + (source.filename || ""))
      );
    });
    if (items.length > 2) {
      summaryText.appendChild(api.element("span", "source-summary-more", "+" + (items.length - 2)));
    }
    summary.appendChild(summaryText);

    const chevron = api.element("span", "sources-chevron");
    chevron.innerHTML =
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    summary.appendChild(chevron);
    wrapper.appendChild(summary);

    const body = api.element("div", "sources-body");
    const actions = api.element("div", "sources-actions");
    actions.appendChild(copyIconButton("chat.copy_sources", "data-copy-sources"));
    body.appendChild(actions);

    const list = api.element("ol", "source-list");
    items.forEach(function (source) {
      const item = api.element("li");
      const button = api.element("button", "source-link");
      button.type = "button";
      button.setAttribute("data-source-document", source.document_id);
      button.setAttribute("data-source-chunk", source.chunk_id);
      button.setAttribute("data-source-quote", source.quote || "");
      button.appendChild(api.element("span", "source-label", "[" + (source.label || source.source_index) + "]"));
      button.appendChild(api.element("span", "source-name", source.filename || ""));
      const page = api.pageLabel(source);
      if (page) button.appendChild(api.element("span", "source-meta", page));
      if (source.section_path) button.appendChild(api.element("span", "source-meta", source.section_path));
      item.appendChild(button);
      list.appendChild(item);
    });
    body.appendChild(list);
    wrapper.appendChild(body);
    return wrapper;
  }

  function renderResult(article, result, question) {
    const head = api.element("div", "turn-head");
    head.appendChild(api.element("span", "turn-role", api.t("chat.assistant")));
    if (result.mode === "direct_model") {
      addBadge(head, api.t("chat.ungrounded"), "badge-warn");
    } else if (result.mode === "exam") {
      addBadge(head, api.t("chat.exam"), "badge-info");
    } else if (result.grounded) {
      addBadge(head, api.t("chat.grounded"), "badge-good");
    }
    if (result.status === "refused") {
      addBadge(head, api.t("chat.refused"), "badge-warn");
    } else if (result.status === "cancelled") {
      addBadge(head, api.t("chat.cancelled"));
    } else if (result.status === "error") {
      addBadge(head, api.t("chat.error"), "badge-bad");
    } else if (result.verified) {
      addBadge(head, api.t("chat.verified"), "badge-good");
    }
    if (result.status === "answered" && result.confidence_label) {
      addBadge(
        head,
        api.t("chat.confidence") + ": " + confidenceLabel(result.confidence_label),
        "badge-info"
      );
    }

    article.textContent = "";
    article.classList.remove("turn-streaming", "turn-refused");
    article.classList.toggle("turn-refused", result.status === "refused");
    article.setAttribute("aria-busy", "false");
    article.appendChild(head);

    if (result.answer) {
      const answer = api.element("div", "turn-text answer-text", result.answer);
      answer.setAttribute("dir", "auto");
      article.appendChild(answer);
    }

    if (result.model_only && result.status === "answered") {
      article.appendChild(api.element("p", "notice notice-warn", api.t("chat.direct_ungrounded_notice")));
    }
    if (result.mode === "exam" && result.status === "answered") {
      article.appendChild(api.element("p", "notice", api.t("chat.exam_notice")));
    }

    if (result.sources && result.sources.length) {
      article.appendChild(sourceList(result.sources));
    }

    if (result.status === "answered") {
      const actions = api.element("div", "turn-actions");
      actions.appendChild(copyIconButton("chat.copy", "data-copy-answer"));
      const regenerate = api.element("button", "text-button", api.t("chat.regenerate"));
      regenerate.type = "button";
      regenerate.setAttribute("data-regenerate", "");
      regenerate.setAttribute("data-question", question || result.question || "");
      actions.appendChild(regenerate);
      article.appendChild(actions);
    }
  }

  function setBusy(busy) {
    sendButton.disabled = busy;
    input.disabled = busy;
    stopButton.hidden = !busy;
    if (modelSelect) modelSelect.disabled = busy;
    if (!busy) composerStatus.textContent = "";
  }

  function setModelConnection(state, label, title) {
    if (!modelConnection) return;
    modelConnection.setAttribute("data-state", state);
    const text = label || api.t("chat.model_disconnected");
    if (modelConnectionLabel) modelConnectionLabel.textContent = text;
    modelConnection.setAttribute("title", title || text);
    modelConnection.setAttribute("aria-label", title || text);
  }

  function modelTitle(extra) {
    if (!modelSelect) return extra || "";
    const option = modelSelect.options[modelSelect.selectedIndex];
    const name = option ? option.textContent.trim() : "";
    return [name, extra].filter(Boolean).join(" — ");
  }

  function setLocalConnection(status) {
    const available = Boolean(status && status.available);
    const reason = (status && status.reason) || "";
    setModelConnection(
      available ? "connected" : "disconnected",
      available ? api.t("chat.model_connected") : api.t("chat.model_disconnected"),
      modelTitle(reason)
    );
  }

  function selectedModelValue() {
    return modelSelect ? modelSelect.value : "";
  }

  function isOnlineSelection() {
    return selectedModelValue().indexOf("online:") === 0;
  }

  function addOnlineModelOptions(names) {
    if (!modelSelect) return;
    const list = Array.isArray(names) ? names : [];
    const current = selectedModelValue();
    let group = modelSelect.querySelector('optgroup[data-model-group="online"]');
    if (!group) {
      if (!list.length) return;
      group = document.createElement("optgroup");
      group.setAttribute("label", api.t("chat.online_models_group"));
      group.setAttribute("data-model-group", "online");
      modelSelect.appendChild(group);
    }
    const existing = {};
    Array.from(group.querySelectorAll("option")).forEach(function (option) {
      existing[option.value] = true;
    });
    const provider =
      chatModels && chatModels.online && chatModels.online.provider
        ? chatModels.online.provider
        : "";
    list.forEach(function (name) {
      const value = "online:" + name;
      if (existing[value]) return;
      const option = document.createElement("option");
      option.value = value;
      option.textContent = provider ? name + " — " + provider : name;
      if (value === current) option.selected = true;
      group.appendChild(option);
      existing[value] = true;
    });
  }

  async function fetchOnlineModels() {
    if (!urls.onlineModels || onlineModelsLoaded || onlineModelsLoading) return;
    onlineModelsLoading = true;
    try {
      const payload = await api.api(urls.onlineModels, { method: "POST", json: {} });
      onlineModelsLoaded = true;
      addOnlineModelOptions(payload.models || []);
    } catch (error) {
      // The configured online model stays selectable even if discovery fails.
    } finally {
      onlineModelsLoading = false;
    }
  }

  async function refreshOnlineStatus(showChecking) {
    if (!urls.onlineStatus) return;
    if (showChecking !== false) {
      setModelConnection("checking", api.t("chat.model_connecting"), modelTitle(""));
    }
    try {
      const payload = await api.api(urls.onlineStatus);
      if (payload.enabled && payload.configured && payload.connected) {
        const parts = [];
        if (payload.provider) parts.push(payload.provider);
        if (payload.model) parts.push(payload.model);
        if (payload.message) parts.push(payload.message);
        setModelConnection(
          "connected",
          api.t("chat.model_connected"),
          modelTitle(parts.join(" · "))
        );
      } else if (payload.enabled && !payload.configured) {
        setModelConnection(
          "disconnected",
          api.t("chat.model_disconnected"),
          modelTitle(payload.message || api.t("chat.model_save_failed"))
        );
      } else {
        setModelConnection(
          "disconnected",
          api.t("chat.model_disconnected"),
          modelTitle(payload.message || "")
        );
      }
    } catch (error) {
      setModelConnection(
        "disconnected",
        api.t("chat.model_disconnected"),
        modelTitle(error.message || "")
      );
    }
  }

  function refreshConnectionState() {
    if (isOnlineSelection()) {
      refreshOnlineStatus(true);
    } else {
      setLocalConnection(llmStatus);
    }
  }

  async function onModelChange() {
    if (!modelSelect) return;
    const value = modelSelect.value;
    const separator = value.indexOf(":");
    const kind = separator > 0 ? value.slice(0, separator) : "";
    const model = separator > 0 ? value.slice(separator + 1) : "";
    if ((kind !== "local" && kind !== "online") || !model) {
      modelSelect.value = previousModelValue;
      return;
    }
    if (active) {
      modelSelect.value = previousModelValue;
      return;
    }
    modelSelect.disabled = true;
    setModelConnection("checking", api.t("chat.model_saving"), modelTitle(""));
    try {
      const payload = await api.api(urls.chatModel, {
        method: "POST",
        json: { kind: kind, model: model },
      });
      previousModelValue = value;
      if (payload && payload.models) chatModels = payload.models;
      if (payload && payload.llm) llmStatus = payload.llm;
      if (kind === "online") {
        await refreshOnlineStatus(true);
      } else {
        setLocalConnection(payload && payload.llm ? payload.llm : llmStatus);
      }
    } catch (error) {
      modelSelect.value = previousModelValue;
      refreshConnectionState();
      api.toast(error.message || api.t("chat.model_save_failed"), "bad");
    } finally {
      modelSelect.disabled = Boolean(active);
    }
  }

  function readBlock(block) {
    let eventName = "message";
    const dataLines = [];
    block.split("\n").forEach(function (line) {
      if (!line || line.charAt(0) === ":") return;
      if (line.indexOf("event:") === 0) {
        eventName = line.slice(6).trim();
      } else if (line.indexOf("data:") === 0) {
        dataLines.push(line.slice(5).trimStart());
      }
    });
    if (!dataLines.length) return null;
    const raw = dataLines.join("\n");
    let data = null;
    try {
      data = JSON.parse(raw);
    } catch (error) {
      data = { raw: raw };
    }
    return { event: eventName, data: data };
  }

  async function consume(response, onEvent) {
    if (!response.body || typeof response.body.getReader !== "function") {
      const text = await response.text();
      text.split("\n\n").forEach(function (block) {
        const parsed = readBlock(block);
        if (parsed) onEvent(parsed.event, parsed.data);
      });
      return;
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    while (true) {
      const result = await reader.read();
      if (result.done) break;
      buffer += decoder.decode(result.value, { stream: true });
      buffer = buffer.replace(/\r\n/g, "\n");
      let index = buffer.indexOf("\n\n");
      while (index >= 0) {
        const block = buffer.slice(0, index);
        buffer = buffer.slice(index + 2);
        const parsed = readBlock(block);
        if (parsed) onEvent(parsed.event, parsed.data);
        index = buffer.indexOf("\n\n");
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) {
      const parsed = readBlock(buffer);
      if (parsed) onEvent(parsed.event, parsed.data);
    }
  }

  function directConfirmation(result) {
    const confirmation = result.confirmation || {};
    const content = api.element("div", "direct-confirm");
    content.appendChild(api.element("p", "direct-confirm-intro", api.t("chat.direct_confirm_intro")));
    const messagesByLanguage = confirmation.messages || {};
    const messageLanguage =
      messagesByLanguage[api.lang] ? api.lang : (messagesByLanguage.en ? "en" : "");
    if (messageLanguage) {
      const paragraph = api.element(
        "p",
        "direct-confirm-text",
        messagesByLanguage[messageLanguage]
      );
      paragraph.lang = messageLanguage;
      paragraph.dir =
        messageLanguage === "fa" || messageLanguage === "ar" ? "rtl" : "ltr";
      content.appendChild(paragraph);
    }
    const labels = confirmation.confirm_label || {};
    const cancelLabels = confirmation.cancel_label || {};
    return api.confirm("", {
      title: api.t("chat.direct_confirm_title"),
      content: content,
      okLabel: labels[api.lang] || labels.en || api.t("chat.direct_confirm_ok"),
      cancelLabel: cancelLabels[api.lang] || cancelLabels.en || api.t("chat.direct_confirm_cancel"),
    });
  }

  async function handleDirectConfirmation(pending) {
    const accepted = await directConfirmation(pending.result);
    pending.article.remove();
    if (accepted) {
      await sendQuestion(pending.question, { newUser: false, directConfirmed: true });
    } else {
      input.focus();
    }
  }

  async function sendQuestion(question, options) {
    const settings = options || {};
    const text = String(question || "").trim();
    if (!text || active) return;
    if (emptyState) emptyState.remove();

    if (settings.newUser !== false) {
      messages.appendChild(createUserTurn(text));
    }
    let article = settings.article;
    if (!article) {
      article = createAssistantTurn(text);
      messages.appendChild(article);
    } else {
      article.className = "turn turn-assistant turn-streaming";
      article.textContent = "";
      article.setAttribute("aria-busy", "true");
    }
    const answer = article.querySelector(".answer-text") || api.element("div", "turn-text answer-text");
    if (!answer.parentNode) {
      const placeholder = api.element("div", "turn-head");
      placeholder.appendChild(api.element("span", "turn-role", api.t("chat.assistant")));
      placeholder.appendChild(api.element("span", "turn-status", api.t("chat.thinking")));
      article.textContent = "";
      article.appendChild(placeholder);
      article.appendChild(answer);
    }
    answer.setAttribute("dir", "auto");
    answer.textContent = "";

    const scopeRequest = updateScope();
    const generationId = makeGenerationId();
    const controller = new AbortController();
    active = { id: generationId, controller: controller, article: article, question: text };
    setBusy(true);
    composerStatus.textContent = api.t("chat.thinking");
    scrollToBottom();

    try {
      const response = await fetch(urls.stream, {
        method: "POST",
        credentials: "same-origin",
        signal: controller.signal,
        headers: {
          "Content-Type": "application/json",
          "Accept": "text/event-stream",
          "X-CSRFToken": api.csrfToken(),
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify(Object.assign(
          {
            question: text,
            conversation_id: currentConversation,
            persist: true,
            direct_confirmed: Boolean(settings.directConfirmed),
            generation_id: generationId,
          },
          scopeRequest
        )),
      });

      if (!response.ok) {
        let payload = null;
        try { payload = await response.json(); } catch (error) { payload = null; }
        const code = payload && payload.error;
        const message = code === "generation_in_progress"
          ? api.t("chat.generation_in_progress")
          : (payload && payload.message) || api.t("chat.send_failed");
        throw Object.assign(new Error(message), { payload: payload, status: response.status });
      }

      let confirmationNeeded = false;
      await consume(response, function (eventName, data) {
        const payload = data || {};
        if (eventName === "open") {
          if (payload.generation_id) active.id = payload.generation_id;
          if (payload.conversation_id) {
            currentConversation = payload.conversation_id;
          }
          composerStatus.textContent = api.t("chat.generating");
        } else if (eventName === "status") {
          composerStatus.textContent = api.t("chat.generating");
        } else if (eventName === "sources") {
          // Sources are rendered with the final result so partial answers never
          // appear to have a stable citation list.
        } else if (eventName === "delta") {
          const chunk = payload.text || "";
          if (chunk) {
            answer.textContent += chunk;
            composerStatus.textContent = "";
            scrollToBottom();
          }
        } else if (eventName === "reset") {
          answer.textContent = "";
        } else if (eventName === "result") {
          currentConversation = payload.conversation_id || currentConversation;
          if (payload.requires_confirmation) {
            confirmationNeeded = true;
            pendingDirect = { article: article, result: payload, question: text };
          } else {
            renderResult(article, payload, text);
          }
        } else if (eventName === "error") {
          throw new Error(payload.message || api.t("chat.network_error"));
        }
      });

      if (currentConversation) {
        const target = chatUrl(currentConversation);
        if (window.location.pathname !== target) {
          window.history.replaceState({ conversation: currentConversation }, "", target);
        }
        refreshConversations();
      }
      if (!confirmationNeeded && active && active.article === article) {
        article.classList.remove("turn-streaming");
        article.setAttribute("aria-busy", "false");
        if (!article.querySelector(".turn-head")) {
          renderResult(article, { status: "error", answer: api.t("chat.error") }, text);
        }
      }
    } catch (error) {
      if (error.name === "AbortError") {
        return;
      }
      renderResult(
        article,
        { status: "error", answer: error.message || api.t("chat.network_error"), mode: "grounded" },
        text
      );
      api.toast(error.message || api.t("chat.network_error"), "bad");
    } finally {
      active = null;
      setBusy(false);
      if (pendingDirect) {
        const pending = pendingDirect;
        pendingDirect = null;
        handleDirectConfirmation(pending);
      } else {
        scrollToBottom();
        input.focus();
      }
    }
  }

  async function stopGeneration() {
    if (!active) return;
    const generationId = active.id;
    composerStatus.textContent = api.t("chat.stopping");
    stopButton.disabled = true;
    try {
      const payload = await api.api(urls.stop, {
        method: "POST",
        json: { generation_id: generationId },
      });
      if (!payload.cancelled) {
        composerStatus.textContent = api.t("chat.stop_requested");
      }
    } catch (error) {
      api.toast(error.message || api.t("chat.send_failed"), "bad");
    } finally {
      window.setTimeout(function () { stopButton.disabled = false; }, 800);
    }
  }

  function conversationItem(conversation) {
    const item = api.element("li", "conversation-item");
    item.setAttribute("data-conversation-id", String(conversation.id));
    if (currentConversation === conversation.id) item.classList.add("current");
    const link = api.element("a", "", conversation.title || api.t("chat.new"));
    link.href = chatUrl(conversation.id);
    link.setAttribute("dir", "auto");
    item.appendChild(link);
    const remove = api.element("button", "icon-button icon-button-small", "✕");
    remove.type = "button";
    remove.setAttribute("data-delete-conversation", String(conversation.id));
    remove.setAttribute("aria-label", api.t("common.delete"));
    remove.setAttribute("title", api.t("common.delete"));
    item.appendChild(remove);
    return item;
  }

  async function refreshConversations() {
    if (!conversationList) return;
    try {
      const payload = await api.api(urls.conversations);
      conversationList.textContent = "";
      const items = payload.conversations || [];
      if (!items.length) {
        conversationList.appendChild(api.element("li", "muted small", api.t("chat.no_conversations")));
        return;
      }
      items.forEach(function (conversation) {
        conversationList.appendChild(conversationItem(conversation));
      });
    } catch (error) {
      // History refresh is best-effort; the conversation remains usable.
    }
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    const question = input.value.trim();
    if (!question) return;
    input.value = "";
    sendQuestion(question, {});
  });

  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  stopButton.addEventListener("click", stopGeneration);

  messages.addEventListener("click", function (event) {
    const regenerate = event.target.closest("[data-regenerate]");
    if (!regenerate) return;
    if (active) return;
    const article = regenerate.closest(".turn");
    const question = regenerate.getAttribute("data-question") || "";
    if (article) article.remove();
    if (question) {
      sendQuestion(question, { newUser: false });
    }
  });

  if (conversationList) {
    conversationList.addEventListener("click", async function (event) {
      const remove = event.target.closest("[data-delete-conversation]");
      if (!remove) return;
      event.preventDefault();
      const id = parseInt(remove.getAttribute("data-delete-conversation"), 10);
      if (!id) return;
      const ok = await api.confirm(api.t("common.confirm_delete_conversation"), {
        title: api.t("chat.delete_confirm"),
        okLabel: api.t("common.delete"),
      });
      if (!ok) return;
      try {
        await api.api(String(urls.deleteTemplate).replace("/0/", "/" + id + "/"), { method: "POST" });
        if (currentConversation === id) {
          window.location.href = urls.chatPage;
          return;
        }
        refreshConversations();
      } catch (error) {
        api.toast(error.message || api.t("common.error"), "bad");
      }
    });
  }

  window.addEventListener("offline-rag-scope-change", function () {
    scope = api.readScope();
    filterScope();
    updateScope();
  });

  if (modelSelect) {
    modelSelect.addEventListener("change", onModelChange);
    refreshConnectionState();
    if (chatModels && chatModels.online && chatModels.online.available) {
      fetchOnlineModels();
    }
  }

  updateScope();
  loadDocuments();
  refreshConversations();
}());
