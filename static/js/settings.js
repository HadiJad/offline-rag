(function () {
  "use strict";

  const api = window.OfflineRAG;
  const form = document.getElementById("settings-form");
  if (!api || !form) return;

  const actions = form.querySelector(".settings-actions");
  const note = api.element("p", "settings-dirty", api.t("settings.unsaved"));
  note.hidden = true;
  if (actions) actions.insertBefore(note, actions.firstChild);

  let dirty = false;

  function markDirty() {
    dirty = true;
    note.hidden = false;
  }

  const onlineToggle = form.elements["ONLINE_LLM_ENABLED"];
  const onlineFieldNames = [
    "ONLINE_LLM_PROVIDER",
    "ONLINE_LLM_BASE_URL",
    "ONLINE_LLM_API_KEY",
    "ONLINE_LLM_MODEL",
    "ONLINE_LLM_TIMEOUT",
  ];

  function syncOnlineRequired() {
    const enabled = Boolean(onlineToggle && onlineToggle.checked);
    onlineFieldNames.forEach(function (name) {
      const field = form.elements[name];
      if (!field) return;
      if (field.dataset.originalRequired === undefined) {
        field.dataset.originalRequired = field.required ? "1" : "";
      }
      field.required = enabled && field.dataset.originalRequired === "1";
      if (!enabled) {
        field.removeAttribute("aria-invalid");
        const wrapper = field.closest(".field");
        if (wrapper) {
          wrapper.classList.remove("field-invalid");
          const error = wrapper.querySelector(".field-error");
          if (error) error.remove();
        }
      }
    });
  }

  if (onlineToggle) {
    onlineToggle.addEventListener("change", syncOnlineRequired);
  }
  syncOnlineRequired();

  form.addEventListener("input", function () {
    markDirty();
  });

  const testUrl = form.getAttribute("data-online-test-url") || "/api/online-llm/test/";
  const modelsUrl = form.getAttribute("data-online-models-url") || "/api/online-llm/models/";
  const statusUrl = form.getAttribute("data-online-status-url") || "/api/online-llm/status/";
  const onlineBadge = document.getElementById("online-connection-badge");
  const onlineLabel = document.getElementById("online-connection-label");
  const headerIndicator = document.getElementById("online-llm-indicator");
  const testButton = document.getElementById("test-online-connection");
  const fetchButton = document.getElementById("fetch-online-models");
  const modelSelect = document.getElementById("online-model-select");
  const modelDatalist = document.getElementById("online-model-list");
  const modelInput = document.getElementById("setting-ONLINE_LLM_MODEL");
  const resultNode = document.getElementById("online-connection-result");

  function fieldValue(name) {
    const field = form.elements[name];
    if (!field) return "";
    return typeof field.value === "string" ? field.value.trim() : "";
  }

  function onlinePayload() {
    return {
      provider: fieldValue("ONLINE_LLM_PROVIDER"),
      base_url: fieldValue("ONLINE_LLM_BASE_URL"),
      api_key: fieldValue("ONLINE_LLM_API_KEY"),
      model: fieldValue("ONLINE_LLM_MODEL"),
    };
  }

  function statusLabel(state, data) {
    if (state === "connected") {
      const provider = (data && data.provider) || fieldValue("ONLINE_LLM_PROVIDER");
      const model = (data && data.model) || fieldValue("ONLINE_LLM_MODEL");
      const parts = [api.t("settings.online_connected")];
      if (provider) parts.push(provider);
      if (model) parts.push(model);
      return parts.join(" · ");
    }
    if (state === "disabled") return api.t("settings.online_disabled");
    if (state === "not_configured") return api.t("settings.online_not_configured");
    if (state === "checking") return api.t("settings.online_checking");
    return api.t("settings.online_disconnected");
  }

  function setConnectionState(state, data, detail) {
    const label = statusLabel(state, data);
    if (onlineBadge) onlineBadge.setAttribute("data-state", state);
    if (onlineLabel) onlineLabel.textContent = label;
    if (headerIndicator) {
      headerIndicator.setAttribute("data-state", state);
      const title = detail ? label + " — " + detail : label;
      headerIndicator.setAttribute("title", title);
      headerIndicator.setAttribute("aria-label", title);
      const hidden = document.getElementById("online-llm-indicator-label");
      if (hidden) hidden.textContent = title;
    }
    if (resultNode) {
      resultNode.textContent = detail || (state === "connected" ? label : "");
      resultNode.className = "online-connection-result" +
        (state === "connected" ? " is-good" : (state === "checking" ? "" : " is-bad"));
    }
  }

  function populateModels(models, selected) {
    const list = Array.isArray(models) ? models : [];
    const chosen = selected || fieldValue("ONLINE_LLM_MODEL");
    if (modelDatalist) {
      modelDatalist.textContent = "";
      list.forEach(function (name) {
        const option = document.createElement("option");
        option.value = name;
        modelDatalist.appendChild(option);
      });
    }
    if (modelSelect) {
      modelSelect.textContent = "";
      const placeholder = document.createElement("option");
      placeholder.value = "";
      placeholder.textContent = list.length
        ? api.t("settings.models_choose")
        : api.t("settings.models_empty");
      modelSelect.appendChild(placeholder);
      list.forEach(function (name) {
        const option = document.createElement("option");
        option.value = name;
        option.textContent = name;
        if (name === chosen) option.selected = true;
        modelSelect.appendChild(option);
      });
      modelSelect.disabled = list.length === 0;
      if (chosen && list.indexOf(chosen) !== -1) {
        modelSelect.value = chosen;
      }
    }
  }

  async function fetchOnlineModels(options) {
    const settings = options || {};
    if (fetchButton && !settings.silent) {
      fetchButton.disabled = true;
      fetchButton.classList.add("button-busy");
    }
    try {
      const payload = await api.api(modelsUrl, {
        method: "POST",
        json: onlinePayload(),
      });
      populateModels(payload.models || [], fieldValue("ONLINE_LLM_MODEL"));
      if (!settings.silent) {
        api.toast(
          (payload.models || []).length
            ? api.t("settings.models_loaded")
            : api.t("settings.models_empty"),
          "good"
        );
      }
      return payload.models || [];
    } catch (error) {
      if (!settings.silent) {
        api.toast(error.message || api.t("settings.models_failed"), "bad");
      }
      return [];
    } finally {
      if (fetchButton) {
        fetchButton.disabled = false;
        fetchButton.classList.remove("button-busy");
      }
    }
  }

  async function testOnlineConnection() {
    if (!testButton) return;
    testButton.disabled = true;
    testButton.classList.add("button-busy");
    setConnectionState("checking", null, api.t("settings.online_testing"));
    try {
      const payload = await api.api(testUrl, {
        method: "POST",
        json: onlinePayload(),
      });
      if (payload.ok) {
        if (payload.models && payload.models.length) {
          populateModels(payload.models, payload.selected_model || fieldValue("ONLINE_LLM_MODEL"));
        }
        setConnectionState("connected", payload, payload.message || "");
        api.toast(api.t("settings.online_connected"), "good");
      } else {
        setConnectionState("disconnected", payload, payload.message || "");
        api.toast(payload.message || api.t("settings.online_disconnected"), "bad");
      }
    } catch (error) {
      setConnectionState("disconnected", null, error.message || api.t("settings.online_disconnected"));
      api.toast(error.message || api.t("settings.online_disconnected"), "bad");
    } finally {
      testButton.disabled = false;
      testButton.classList.remove("button-busy");
    }
  }

  if (modelSelect && modelInput) {
    modelSelect.addEventListener("change", function () {
      if (!modelSelect.value) return;
      modelInput.value = modelSelect.value;
      markDirty();
    });
  }

  if (fetchButton) fetchButton.addEventListener("click", function () { fetchOnlineModels(); });
  if (testButton) testButton.addEventListener("click", testOnlineConnection);

  if (onlineBadge || headerIndicator) {
    const initial = api.parseJsonScript("online-settings-data", {});
    if (initial && initial.enabled) {
      setConnectionState("checking", initial, "");
      api.api(statusUrl, { method: "GET" }).then(function (payload) {
        if (!payload.enabled) {
          setConnectionState("disabled", payload, "");
        } else if (!payload.configured) {
          setConnectionState("not_configured", payload, payload.message || "");
        } else if (payload.connected) {
          setConnectionState("connected", payload, payload.message || "");
          fetchOnlineModels({ silent: true });
        } else {
          setConnectionState("disconnected", payload, payload.message || "");
        }
      }).catch(function (error) {
        setConnectionState("disconnected", null, error.message || "");
      });
    } else {
      setConnectionState("disabled", initial, "");
    }
  }

  form.addEventListener("submit", function () {
    dirty = false;
    const button = form.querySelector("button[type='submit']");
    if (button) {
      button.disabled = true;
      button.classList.add("button-busy");
    }
  });

  window.addEventListener("beforeunload", function (event) {
    if (!dirty) return;
    event.preventDefault();
    event.returnValue = "";
  });
}());
