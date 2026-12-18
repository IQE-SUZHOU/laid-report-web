(() => {
  const form = document.getElementById("report-form");
  if (!form) return;

  const previewUrl = form.dataset.previewUrl || "";
  const frame = document.getElementById("preview-frame");
  const empty = document.getElementById("preview-empty");
  const statusEl = document.getElementById("preview-status");
  const diagnostics = document.getElementById("preview-diagnostics");
  const feedback = document.getElementById("editor-feedback");
  const dirtyIndicator = document.getElementById("dirty-indicator");
  const saveButton = document.getElementById("save-btn");
  const fieldset = document.getElementById("editor-fields");
  const saveBar = document.getElementById("save-bar");
  const enterEditButton = document.getElementById("enter-edit-btn");
  const enterEditLabel = document.getElementById("enter-edit-label");
  const enterEditIcon = document.getElementById("enter-edit-icon");
  const cancelEditIcon = document.getElementById("cancel-edit-icon");
  const pageTitle = document.getElementById("page-title");
  const readonlyBadge = document.getElementById("readonly-badge");
  const editModeHint = document.getElementById("edit-mode-hint");
  const previewHeading = document.getElementById("preview-heading");
  const previewSubtitle = document.getElementById("preview-subtitle");
  const tabFormButton = document.getElementById("tab-form-btn");

  let readonly = form.dataset.readonly === "true";
  let dirty = false;
  let saving = false;
  let previewTimer = null;
  let previewAbort = null;
  let previewSeq = 0;
  let currentBlobUrl = null;
  let hasValidPreview = false;

  function setStatus(text, cls) {
    if (!statusEl) return;
    statusEl.className = `badge badge-xs whitespace-nowrap ${cls}`;
    statusEl.textContent = text;
  }

  function setDirty(value) {
    dirty = value;
    if (dirtyIndicator) dirtyIndicator.classList.toggle("hidden", !dirty);
  }

  function clearDiagnostics() {
    if (!diagnostics) return;
    diagnostics.replaceChildren();
    diagnostics.classList.add("hidden");
  }

  function renderDiagnostics(issues) {
    if (!diagnostics) return;
    diagnostics.replaceChildren();
    const alert = document.createElement("div");
    alert.className = "alert alert-error items-start text-xs";
    const content = document.createElement("div");
    content.className = "min-w-0";
    const title = document.createElement("p");
    title.className = "font-semibold";
    title.textContent =
      `Preview could not be generated (${issues.length} issue${issues.length === 1 ? "" : "s"})` +
      (hasValidPreview ? "; showing the last valid preview on the right" : "");
    content.appendChild(title);
    const list = document.createElement("ul");
    list.className = "mt-1 list-disc space-y-1 pl-4";
    for (const issue of issues) {
      const item = document.createElement("li");
      const path = issue && issue.path ? String(issue.path) : "";
      if (path) {
        const code = document.createElement("code");
        code.className = "mr-1 rounded bg-base-100/50 px-1 py-0.5 font-mono text-[11px]";
        code.textContent = path;
        item.appendChild(code);
      }
      const text = document.createElement("span");
      text.textContent = issue && issue.message ? String(issue.message) : "Validation failed";
      item.appendChild(text);
      list.appendChild(item);
    }
    content.appendChild(list);
    alert.appendChild(content);
    diagnostics.appendChild(alert);
    diagnostics.classList.remove("hidden");
  }

  async function runPreview() {
    if (!previewUrl || !frame) return;
    const seq = ++previewSeq;
    if (previewAbort) previewAbort.abort();
    const controller = new AbortController();
    previewAbort = controller;
    setStatus("Generating preview…", "badge-info badge-soft");
    try {
      const response = await fetch(previewUrl, {
        method: "POST",
        body: new FormData(form),
        signal: controller.signal,
        headers: { Accept: "text/html, application/json" },
      });
      if (seq !== previewSeq) return;
      const contentType = response.headers.get("Content-Type") || "";
      if (response.ok && contentType.includes("text/html")) {
        const html = await response.text();
        if (seq !== previewSeq) return;
        const url = URL.createObjectURL(new Blob([html], { type: "text/html" }));
        const oldUrl = currentBlobUrl;
        currentBlobUrl = url;
        hasValidPreview = true;
        frame.src = url;
        if (oldUrl) setTimeout(() => URL.revokeObjectURL(oldUrl), 1500);
        if (empty) empty.classList.add("hidden");
        clearDiagnostics();
        setStatus("Preview is up to date", "badge-success badge-soft");
        return;
      }
      let payload = null;
      try {
        payload = await response.json();
      } catch (_err) {
        payload = null;
      }
      const issues =
        payload && Array.isArray(payload.issues) && payload.issues.length
          ? payload.issues
          : [{ path: "", message: `Preview request failed (HTTP ${response.status})` }];
      renderDiagnostics(issues);
      if (hasValidPreview) {
        setStatus("Errors found · preview is stale", "badge-warning badge-soft");
      } else {
        setStatus("Unable to generate preview", "badge-error badge-soft");
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (seq !== previewSeq) return;
      const message = err && err.message ? err.message : "Network error";
      renderDiagnostics([{ path: "", message: `Preview request failed: ${message}` }]);
      if (hasValidPreview) {
        setStatus("Request failed · preview is stale", "badge-warning badge-soft");
      } else {
        setStatus("Unable to generate preview", "badge-error badge-soft");
      }
    }
  }

  function schedulePreview(delay = 600) {
    if (!previewUrl) return;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(runPreview, delay);
  }

  function refreshDatalists() {
    const fill = (id, kind, field) => {
      const list = document.getElementById(id);
      if (!list) return;
      list.replaceChildren();
      const seen = new Set();
      const selector = `input[name^="${kind}."][name$=".${field}"]`;
      for (const input of form.querySelectorAll(selector)) {
        const value = input.value.trim();
        if (!value || seen.has(value)) continue;
        seen.add(value);
        const option = document.createElement("option");
        option.value = value;
        list.appendChild(option);
      }
    };
    fill("family-options", "family", "name");
    fill("issue-key-options", "issue", "key");
  }

  function notifyChange(delay = 600) {
    if (readonly) return;
    setDirty(true);
    refreshDatalists();
    if (previewAbort) previewAbort.abort();
    previewAbort = null;
    setStatus("Changes pending", "badge-ghost");
    schedulePreview(delay);
  }

  function setEditButton(mode) {
    if (!enterEditButton) return;
    const editing = mode === "edit";
    enterEditButton.dataset.mode = mode;
    if (editing) {
      enterEditButton.href =
        enterEditButton.dataset.viewUrl || form.dataset.viewUrl || "#";
    } else {
      enterEditButton.href =
        enterEditButton.dataset.editUrl || form.dataset.editUrl || "#";
    }
    enterEditButton.classList.toggle("btn-primary", !editing);
    enterEditButton.classList.toggle("btn-outline", editing);
    if (enterEditLabel) enterEditLabel.textContent = editing ? "Cancel Edit" : "Edit";
    if (enterEditIcon) enterEditIcon.classList.toggle("hidden", editing);
    if (cancelEditIcon) cancelEditIcon.classList.toggle("hidden", !editing);
  }

  function enterEditMode() {
    if (!readonly) return;
    readonly = false;
    form.dataset.readonly = "false";
    if (fieldset) fieldset.disabled = false;
    setEditButton("edit");
    if (readonlyBadge) readonlyBadge.classList.add("hidden");
    if (editModeHint) editModeHint.classList.remove("hidden");
    if (saveBar) saveBar.classList.remove("hidden");
    if (pageTitle) pageTitle.textContent = "Edit Report";
    if (previewHeading) previewHeading.textContent = "Live Preview";
    if (previewSubtitle) previewSubtitle.textContent = "Built-in template · preview is not saved";
    if (tabFormButton) tabFormButton.textContent = "Edit Content";
    const editUrl = form.dataset.editUrl || "";
    if (editUrl) window.history.replaceState({}, "", editUrl);
    hasValidPreview = true;
    setStatus("Generating preview…", "badge-info badge-soft");
    schedulePreview(50);
  }

  function cancelEditMode() {
    if (readonly) return;
    const viewUrl =
      enterEditButton?.dataset.viewUrl || form.dataset.viewUrl || "";
    if (dirty && !window.confirm("Discard unsaved changes and exit edit mode?")) return;
    clearTimeout(previewTimer);
    previewTimer = null;
    if (previewAbort) previewAbort.abort();
    previewAbort = null;
    previewSeq += 1;
    setDirty(false);
    if (viewUrl) window.location.assign(viewUrl);
  }

  form.addEventListener("input", (event) => {
    if (event.target && event.target.name === "change_note") {
      setDirty(true);
      return;
    }
    notifyChange();
  });

  form.addEventListener("change", (event) => {
    if (event.target && event.target.name === "change_note") return;
    notifyChange();
  });

  document.addEventListener("click", (event) => {
    if (!(event.target instanceof Element) || readonly) return;

    const addButton = event.target.closest("[data-add-row]");
    if (addButton && form.contains(addButton)) {
      event.preventDefault();
      const kind = addButton.dataset.addRow;
      const container = document.getElementById(addButton.dataset.target || "");
      const template = document.getElementById(addButton.dataset.template || "");
      if (!kind || !container || !template) return;
      let maxIndex = -1;
      for (const field of form.querySelectorAll(`[name^="${kind}."]`)) {
        const match = /^[^.]+\.(\d+)\./.exec(field.name);
        if (match) maxIndex = Math.max(maxIndex, Number(match[1]));
      }
      const index = maxIndex + 1;
      container.insertAdjacentHTML(
        "beforeend",
        template.innerHTML.replaceAll("__i__", String(index))
      );
      refreshDatalists();
      notifyChange(150);
      const firstField = container.lastElementChild?.querySelector("input, textarea, select");
      if (firstField) firstField.focus();
      return;
    }

    const removeButton = event.target.closest("[data-remove-row]");
    if (removeButton && form.contains(removeButton)) {
      event.preventDefault();
      const row = removeButton.closest("[data-row-item]");
      if (row) row.remove();
      notifyChange(150);
    }
  });

  form.addEventListener("submit", (event) => {
    if (readonly) {
      event.preventDefault();
      return;
    }
    saving = true;
    if (previewAbort) previewAbort.abort();
    clearTimeout(previewTimer);
  });

  window.addEventListener("beforeunload", (event) => {
    if (dirty && !saving) {
      event.preventDefault();
      event.returnValue = "";
      return "";
    }
    return undefined;
  });

  function afterSaveRequest(event) {
    const ctx = event && event.detail ? event.detail.ctx : null;
    const response = ctx ? ctx.response : null;
    const redirected = Boolean(
      response && response.headers && response.headers.get("HX-Redirect")
    );
    if (redirected) return;
    saving = false;
    if (saveButton) saveButton.disabled = false;
    if (feedback && feedback.firstElementChild) {
      feedback.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  window.reportEditor = { afterSaveRequest };

  refreshDatalists();
  setEditButton(readonly ? "view" : "edit");
  if (enterEditButton) {
    enterEditButton.addEventListener("click", (event) => {
      event.preventDefault();
      if (readonly) enterEditMode();
      else cancelEditMode();
    });
  }
  if (readonly) {
    hasValidPreview = true;
    if (empty) empty.classList.add("hidden");
    setStatus("Saved version", "badge-ghost");
    return;
  }
  setStatus("Generating preview…", "badge-info badge-soft");
  schedulePreview(50);
})();
