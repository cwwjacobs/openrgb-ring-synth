/**
 * Preset Manager Bar: instant preset switching, Save, Duplicate/Save As, Delete,
 * JSON Export, and JSON Import.
 */

export function createPresetBar(container, handlers) {
  let showDuplicate = false;
  let lastState = null;

  function render(state) {
    lastState = state;
    container.textContent = "";
    if (!state || !state.preset) return;

    const active = state.preset;
    const presets = state.presets || [];

    const leftRow = document.createElement("div");
    leftRow.className = "preset-row";

    const label = document.createElement("label");
    label.htmlFor = "preset-select";
    label.className = "theme-group-label";
    label.textContent = "Preset";

    const select = document.createElement("select");
    select.id = "preset-select";
    select.className = "select";

    const listedIds = new Set(presets.map((p) => p.id));
    if (!listedIds.has(active.id)) {
      const opt = document.createElement("option");
      opt.value = active.id;
      opt.textContent = `${active.name} (unsaved)`;
      opt.selected = true;
      select.append(opt);
    }

    for (const item of presets) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = item.id === active.id && state.dirty ? `${item.name} *` : item.name;
      if (item.id === active.id) opt.selected = true;
      select.append(opt);
    }

    select.addEventListener("change", () => {
      if (select.value && select.value !== active.id) {
        handlers.onActivate(select.value);
      }
    });

    const desc = document.createElement("p");
    desc.className = "preset-desc";
    desc.textContent = active.description || "Custom audio-reactive lighting preset";

    leftRow.append(label, select, desc);

    const actionsRow = document.createElement("div");
    actionsRow.className = "preset-row";

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = state.dirty ? "btn btn--primary" : "btn";
    saveBtn.textContent = state.dirty ? "Save *" : "Save";
    saveBtn.addEventListener("click", () => handlers.onSave(active.id));

    const dupBtn = document.createElement("button");
    dupBtn.type = "button";
    dupBtn.className = "btn";
    dupBtn.textContent = "Duplicate / Save As";
    dupBtn.addEventListener("click", () => {
      showDuplicate = !showDuplicate;
      render(lastState);
    });

    const exportBtn = document.createElement("button");
    exportBtn.type = "button";
    exportBtn.className = "btn";
    exportBtn.textContent = "Export JSON";
    exportBtn.addEventListener("click", () => {
      const blob = new Blob([JSON.stringify(active, null, 2) + "\n"], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${active.id}.json`;
      document.body.append(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });

    const importInput = document.createElement("input");
    importInput.type = "file";
    importInput.accept = ".json,application/json";
    importInput.className = "hidden";
    importInput.addEventListener("change", async () => {
      const file = importInput.files && importInput.files[0];
      if (!file) return;
      try {
        const text = await file.text();
        const parsed = JSON.parse(text);
        handlers.onImport(parsed);
      } catch (err) {
        handlers.onError(`Invalid preset JSON file: ${err.message}`);
      } finally {
        importInput.value = "";
      }
    });

    const importBtn = document.createElement("button");
    importBtn.type = "button";
    importBtn.className = "btn";
    importBtn.textContent = "Import JSON";
    importBtn.addEventListener("click", () => importInput.click());

    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "btn btn--danger";
    deleteBtn.textContent = "Delete";
    deleteBtn.disabled = !listedIds.has(active.id);
    deleteBtn.addEventListener("click", () => {
      if (window.confirm(`Delete saved preset "${active.name}" (${active.id})?`)) {
        handlers.onDelete(active.id);
      }
    });

    actionsRow.append(saveBtn, dupBtn, exportBtn, importBtn, importInput, deleteBtn);
    container.append(leftRow, actionsRow);

    if (showDuplicate) {
      const dupBar = document.createElement("form");
      dupBar.className = "duplicate-inline";

      const idInput = document.createElement("input");
      idInput.className = "input input--sm input--mono";
      idInput.placeholder = "new-preset-slug";
      idInput.value = `${active.id}-copy`;
      idInput.required = true;

      const nameInput = document.createElement("input");
      nameInput.className = "input input--sm";
      nameInput.placeholder = "Display Name";
      nameInput.value = `${active.name} (Copy)`;
      nameInput.required = true;

      const confirmBtn = document.createElement("button");
      confirmBtn.type = "submit";
      confirmBtn.className = "btn btn--sm btn--primary";
      confirmBtn.textContent = "Create & Activate";

      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "btn btn--sm";
      cancelBtn.textContent = "Cancel";
      cancelBtn.addEventListener("click", () => {
        showDuplicate = false;
        render(lastState);
      });

      dupBar.addEventListener("submit", (ev) => {
        ev.preventDefault();
        const newId = idInput.value.trim();
        const newName = nameInput.value.trim();
        if (!newId) return;
        showDuplicate = false;
        handlers.onDuplicate(active.id, newId, newName || newId);
      });

      dupBar.append(idInput, nameInput, confirmBtn, cancelBtn);
      container.append(dupBar);
    }
  }

  return { render };
}
