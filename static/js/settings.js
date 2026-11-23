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

  form.addEventListener("input", function () {
    dirty = true;
    note.hidden = false;
  });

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
