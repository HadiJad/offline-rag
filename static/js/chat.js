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

  const urls = {
    stream: root.getAttribute("data-stream-url"),
    stop: root.getAttribute("data-stop-url"),
    conversations: root.getAttribute("data-conversations-url"),
    deleteTemplate: root.getAttribute("data-delete-url-template"),
    documents: root.getAttribute("data-documents-url"),
    chatTemplate: root.getAttribute("data-chat-url-template"),
    chatPage: root.getAttribute("data-chat-page"),
  };

  let documents = api.parseJsonScript("initial-documents", []);
  let scope = api.readScope();
  let currentConversation = parseInt(root.getAttribute("data-conversation-id"), 10) || null;
  let active = null;
  let pendingDirect = null;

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
    const wrapper = api.element("div", "sources");
    wrapper.appendChild(api.element("h3", "", api.t("chat.sources")));
    const list = api.element("ol", "source-list");
    (sources || []).forEach(function (source) {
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
      if (source.quote) {
        const quote = api.element("blockquote", "", source.quote);
        quote.setAttribute("dir", "auto");
        item.appendChild(quote);
      }
      list.appendChild(item);
    });
    wrapper.appendChild(list);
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

    if (result.mode === "direct_model" && result.status === "answered") {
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
      const copy = api.element("button", "text-button", api.t("chat.copy"));
      copy.type = "button";
      copy.setAttribute("data-copy-answer", "");
      actions.appendChild(copy);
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
    if (!busy) composerStatus.textContent = "";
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
    ["fa", "en"].forEach(function (language) {
      const text = messagesByLanguage[language];
      if (!text) return;
      const paragraph = api.element("p", "direct-confirm-text", text);
      paragraph.lang = language;
      paragraph.dir = language === "fa" ? "rtl" : "ltr";
      content.appendChild(paragraph);
    });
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
      const ok = await api.confirm(api.t("chat.delete_confirm"), {
        title: api.t("common.delete"),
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

  updateScope();
  loadDocuments();
  refreshConversations();
}());
