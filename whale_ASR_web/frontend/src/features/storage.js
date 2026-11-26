import { $, $$, esc } from "../core/dom.js";
import { api, toast } from "../core/api.js";
import { fmtSize, fmtTime } from "../core/format.js";
import { t } from "../core/i18n.js";
import { state } from "../core/state.js";
import { loadEnv } from "./env.js";

const KEY_SEP = "\u0000";

function fileKey(date, name) {
  return date + KEY_SEP + name;
}

function parseKey(key) {
  const index = key.indexOf(KEY_SEP);
  return { date: key.slice(0, index), name: key.slice(index + 1) };
}

function allFiles() {
  const days = (state.storage && state.storage.days) || [];
  const files = [];
  days.forEach((day) => {
    day.files.forEach((file) => {
      files.push({ date: day.date, name: file.name, size: file.size || 0, key: fileKey(day.date, file.name) });
    });
  });
  return files;
}

export async function loadStorage() {
  try {
    const data = await api("/api/storage");
    state.storage = data;
    renderStorage(data);
  } catch (err) {
    toast(t("storage.loadFailed", { message: err.message }), "err");
  }
}

function updateStorageSelectionBar() {
  const files = allFiles();
  const selected = files.filter((file) => state.storageSelected.has(file.key));
  const bytes = selected.reduce((sum, file) => sum + file.size, 0);
  const countEl = $("#storageSelectedCount");
  const allEl = $("#storageSelectAll");
  const deleteEl = $("#btnStorageDeleteSel");
  const clearEl = $("#btnStorageClearSel");
  if (countEl) {
    countEl.textContent = selected.length
      ? t("storage.selectedSize", { count: selected.length, size: fmtSize(bytes) })
      : t("storage.selected", { count: 0 });
  }
  if (deleteEl) deleteEl.disabled = selected.length === 0;
  if (clearEl) clearEl.disabled = selected.length === 0;
  if (allEl) {
    allEl.disabled = files.length === 0;
    allEl.checked = files.length > 0 && selected.length === files.length;
    allEl.indeterminate = selected.length > 0 && selected.length < files.length;
  }
}

function syncStorageChecks() {
  $$("#storageTree [data-select-file]").forEach((input) => {
    const key = fileKey(input.dataset.selectFile, input.dataset.name);
    const checked = state.storageSelected.has(key);
    input.checked = checked;
    const row = input.closest("tr");
    if (row) row.classList.toggle("selected", checked);
  });
  $$("#storageTree [data-day-select]").forEach((input) => {
    const date = input.dataset.daySelect;
    const day = ((state.storage && state.storage.days) || []).find((item) => item.date === date);
    const files = (day && day.files) || [];
    const selected = files.filter((file) => state.storageSelected.has(fileKey(date, file.name))).length;
    input.checked = files.length > 0 && selected === files.length;
    input.indeterminate = selected > 0 && selected < files.length;
  });
  updateStorageSelectionBar();
}

export function toggleStorageFile(date, name, checked) {
  const key = fileKey(date, name);
  if (checked) state.storageSelected.add(key);
  else state.storageSelected.delete(key);
  syncStorageChecks();
}

export function toggleStorageDay(date, checked) {
  const day = ((state.storage && state.storage.days) || []).find((item) => item.date === date);
  if (!day) return;
  day.files.forEach((file) => {
    const key = fileKey(date, file.name);
    if (checked) state.storageSelected.add(key);
    else state.storageSelected.delete(key);
  });
  syncStorageChecks();
}

export function selectAllStorage(checked) {
  allFiles().forEach((file) => {
    if (checked) state.storageSelected.add(file.key);
    else state.storageSelected.delete(file.key);
  });
  syncStorageChecks();
}

export function clearStorageSelection() {
  state.storageSelected.clear();
  syncStorageChecks();
}

function renderStorage(data) {
  const quota = data.quota || {};
  const maxBytes = (quota.max_storage_mb || 0) * 1024 * 1024;
  const pct = maxBytes ? Math.min(100, Math.round(data.total_bytes / maxBytes * 100)) : 0;
  $("#storageBar").style.width = (maxBytes ? pct : 4) + "%";
  $("#storageBar").style.background = pct >= 95 ? "var(--err)" : pct >= 80 ? "var(--warn)" : "linear-gradient(90deg, var(--accent), var(--ok))";
  $("#storageMeta").innerHTML = t("storage.usedMeta", {
    used: esc(data.total_human),
    files: data.file_count || 0,
    days: data.day_count || 0,
    root: esc(data.root),
  });
  $("#storageQuotaText").textContent = maxBytes
    ? t("storage.quotaLimit", { size: fmtSize(maxBytes), pct })
    : t("storage.unlimited");

  $("#maxStorage").value = quota.max_storage_mb || 0;
  $("#maxAge").value = quota.max_age_hours || 0;
  $("#keepText").checked = quota.cleanup_keep_text !== false;

  const days = data.days || [];
  const valid = new Set();
  days.forEach((day) => {
    day.files.forEach((file) => valid.add(fileKey(day.date, file.name)));
  });
  Array.from(state.storageSelected).forEach((key) => {
    if (!valid.has(key)) state.storageSelected.delete(key);
  });

  const tree = $("#storageTree");
  if (!days.length) {
    tree.innerHTML = '<div class="empty">' + esc(t("storage.empty")) + "</div>";
    updateStorageSelectionBar();
    return;
  }

  tree.innerHTML = days.map((day) => {
    const files = day.files || [];
    const selected = files.filter((file) => state.storageSelected.has(fileKey(day.date, file.name))).length;
    const dayChecked = files.length > 0 && selected === files.length;
    const rows = files.map((file) => {
      const checked = state.storageSelected.has(fileKey(day.date, file.name));
      return (
        '<tr class="' + (checked ? "selected" : "") + '">' +
          '<td class="check-col"><input type="checkbox" data-select-file="' + esc(day.date) +
            '" data-name="' + esc(file.name) + '"' + (checked ? " checked" : "") +
            ' aria-label="' + esc(t("storage.selectFile", { name: file.name })) + '" /></td>' +
          '<td class="mono file-cell" title="' + esc(file.name) + '">' + esc(file.name) + "</td>" +
          '<td><span class="tag ' + esc(file.kind) + '">' + esc(file.kind) + "</span></td>" +
          '<td class="right">' + esc(file.size_human) + "</td>" +
          '<td class="right time-cell">' + esc(fmtTime(file.mtime)) + "</td>" +
          '<td class="right"><button class="ghost small" data-del-file="' + esc(day.date) +
            '" data-name="' + esc(file.name) + '">' + esc(t("storage.delete")) + "</button></td>" +
        "</tr>"
      );
    }).join("");

    return (
      '<div class="storage-day">' +
        '<div class="storage-day-head">' +
          '<label class="check storage-day-check"><input type="checkbox" data-day-select="' + esc(day.date) +
            '"' + (dayChecked ? " checked" : "") + ' /> <b>' + esc(day.date) + "</b></label>" +
          '<span class="hint">' + esc(t("storage.dayMeta", { count: files.length, size: day.size_human })) + "</span>" +
          '<span class="spacer"></span>' +
          '<button class="danger small" data-del-day="' + esc(day.date) + '">' + esc(t("storage.deleteDay")) + "</button>" +
        "</div>" +
        '<div class="table-wrap"><table class="storage-table">' +
          "<thead><tr>" +
            '<th class="check-col"></th><th>' + esc(t("storage.tableFile")) + "</th><th>" +
            esc(t("storage.tableType")) + '</th>' +
            '<th class="right">' + esc(t("storage.tableSize")) + '</th><th class="right">' +
            esc(t("storage.tableMtime")) + '</th><th class="right">' + esc(t("storage.tableActions")) + "</th>" +
          "</tr></thead>" +
          "<tbody>" + rows + "</tbody>" +
        "</table></div>" +
      "</div>"
    );
  }).join("");

  updateStorageSelectionBar();
}

export async function saveQuota() {
  try {
    const data = await api("/api/settings", {
      method: "PUT",
      body: {
        max_storage_mb: Number($("#maxStorage").value || 0),
        max_age_hours: Number($("#maxAge").value || 0),
        cleanup_keep_text: $("#keepText").checked,
      },
    });
    const cleanup = data.cleanup || {};
    toast(cleanup.freed_bytes
      ? t("storage.quotaSavedCleaned", { freed: cleanup.freed_human })
      : t("storage.quotaSaved"), "ok");
    await Promise.all([loadStorage(), loadEnv()]);
  } catch (err) {
    showCleanupError(err);
  }
}

export function showCleanupError(err) {
  const box = $("#cleanupLog");
  box.className = "notice err";
  box.textContent = (err.message || String(err)) + (err.hint ? "\n" + err.hint : "");
}

export async function runCleanup(dryRun) {
  try {
    const data = await api("/api/storage/cleanup", { method: "POST", body: { dry_run: dryRun } });
    const box = $("#cleanupLog");
    box.className = "notice " + (data.deleted_count ? "warn" : "ok");
    const head = (dryRun ? t("storage.cleanupDry") : t("storage.cleanupDone")) +
      t("storage.cleanupSummary", {
        freed: data.freed_human,
        count: data.deleted_count,
        after: data.after_human,
      }) + (data.over_limit ? t("storage.cleanupOverLimit") : "");
    const list = (data.deleted || []).slice(0, 20).map((item) =>
      "• " + item.date + "/" + item.name + "  " + fmtSize(item.size)
    ).join("\n");
    box.textContent = head + (list ? "\n" + list : "");
    if (!dryRun) await Promise.all([loadStorage(), loadEnv()]);
  } catch (err) {
    showCleanupError(err);
  }
}

export async function deleteStorageFile(day, name) {
  if (!confirm(t("storage.confirmDeleteFile", { name }))) return;
  try {
    await api("/api/storage/file?date=" + encodeURIComponent(day) +
      "&name=" + encodeURIComponent(name), { method: "DELETE" });
    state.storageSelected.delete(fileKey(day, name));
    toast(t("storage.deleted"), "ok");
    await Promise.all([loadStorage(), loadEnv()]);
  } catch (err) {
    showCleanupError(err);
  }
}

export async function deleteStorageDay(day) {
  if (!confirm(t("storage.confirmDeleteDay", { day }))) return;
  try {
    await api("/api/storage/day/" + encodeURIComponent(day), { method: "DELETE" });
    Array.from(state.storageSelected).forEach((key) => {
      if (parseKey(key).date === day) state.storageSelected.delete(key);
    });
    toast(t("storage.deletedDay"), "ok");
    await Promise.all([loadStorage(), loadEnv()]);
  } catch (err) {
    showCleanupError(err);
  }
}

export async function deleteSelectedStorage() {
  const items = Array.from(state.storageSelected).map((key) => {
    const { date, name } = parseKey(key);
    return { date, name };
  });
  if (!items.length) return;
  if (!confirm(t("storage.confirmDeleteSelected", { count: items.length }))) return;
  try {
    const data = await api("/api/storage/bulk-delete", {
      method: "POST",
      body: { items },
    });
    state.storageSelected.clear();
    const skipped = data.skipped || [];
    toast(skipped.length
      ? t("storage.deletedFilesSkipped", { count: data.deleted_count || 0, skipped: skipped.length })
      : (data.freed_human
        ? t("storage.deletedFilesFreed", { count: data.deleted_count || 0, freed: data.freed_human })
        : t("storage.deletedFiles", { count: data.deleted_count || 0 })), "ok");
    await Promise.all([loadStorage(), loadEnv()]);
  } catch (err) {
    showCleanupError(err);
  }
}
