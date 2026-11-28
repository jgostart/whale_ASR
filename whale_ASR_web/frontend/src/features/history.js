import { $, esc } from "../core/dom.js";
import { api, showError, toast } from "../core/api.js";
import { fmtElapsed, fmtSize, fmtTime } from "../core/format.js";
import { icon } from "../core/icons.js";
import { t, translateStage } from "../core/i18n.js";
import { state } from "../core/state.js";
import { TranscriptView } from "../components/transcript.js";

/** task_id -> { node, task, view, loading, wantPlay, loadedStatus, playing } */
const items = new Map();
let deleteDialogBound = false;
let deleteDialogResolve = null;

function historyBadge(status) {
  const cls = status === "done" ? "done"
    : status === "failed" ? "failed"
      : status === "stopped" ? "neutral"
        : status === "running" ? "running" : "queued";
  const label = status ? t("progress.status." + status) : "-";
  return '<span class="badge ' + cls + '">' + esc(label === "progress.status." + status ? status : label) + "</span>";
}

function stageText(task) {
  if (task.status === "running") {
    const parts = [];
    if (task.stage) parts.push(translateStage(task.stage));
    if (task.chunks_total) {
      parts.push(t("history.stageSegments", {
        done: task.chunks_done || 0, total: task.chunks_total,
      }));
    }
    parts.push((task.progress || 0) + "%");
    return parts.join(" · ");
  }
  if (task.status === "queued") return translateStage(task.stage) || t("progress.status.queued");
  const stage = String(task.stage || "").trim();
  if (!stage) return "";
  // The status badge already says 已完成/失败/已停止; keep only useful detail.
  if (["完成", "已完成", "失败", "已停止", "转写完成", "处理完成"].includes(stage)) return "";
  return translateStage(stage);
}

function isActiveStatus(status) {
  return status === "queued" || status === "running";
}

function selectableItems() {
  return Array.from(items.values())
    .filter((item) => item.task && !isActiveStatus(item.task.status));
}

function updateSelectionBar() {
  const total = selectableItems().length;
  const selected = selectableItems()
    .filter((item) => state.historySelected.has(item.task.task_id)).length;
  const countEl = $("#historySelectedCount");
  const allEl = $("#historySelectAll");
  const deleteEl = $("#btnHistoryDelete");
  const clearEl = $("#btnHistoryClear");
  if (countEl) countEl.textContent = t("history.selected", { count: selected });
  if (deleteEl) deleteEl.disabled = selected === 0;
  if (clearEl) clearEl.disabled = selected === 0;
  if (allEl) {
    allEl.disabled = total === 0;
    allEl.checked = total > 0 && selected === total;
    allEl.indeterminate = selected > 0 && selected < total;
  }
}

function syncItemSelection(item) {
  const checkbox = item.node.querySelector('[data-act="select"]');
  if (!checkbox) return;
  const active = isActiveStatus(item.task && item.task.status);
  const selected = !active && state.historySelected.has(item.task.task_id);
  if (!selected) state.historySelected.delete(item.task.task_id);
  checkbox.checked = selected;
  checkbox.disabled = active;
  checkbox.title = active ? t("history.inProgress") : t("history.selectTitle");
  item.node.classList.toggle("selected", selected);
}

export function toggleHistorySelection(taskId, checked) {
  if (!taskId) return;
  if (checked) state.historySelected.add(taskId);
  else state.historySelected.delete(taskId);
  const item = items.get(taskId);
  if (item) syncItemSelection(item);
  updateSelectionBar();
}

export function selectAllHistory(checked) {
  selectableItems().forEach((item) => {
    if (checked) state.historySelected.add(item.task.task_id);
    else state.historySelected.delete(item.task.task_id);
    syncItemSelection(item);
  });
  updateSelectionBar();
}

export function clearHistorySelection() {
  state.historySelected.clear();
  items.forEach(syncItemSelection);
  updateSelectionBar();
}

// ------------------------------------------------------- delete dialog
function updateDeleteDialogHint() {
  const anyChecked = ["delTranscript", "delSource", "delAudio"]
    .some((id) => $(`#${id}`) && $(`#${id}`).checked);
  const hint = $("#deleteHint");
  const confirmBtn = $("#btnDeleteConfirm");
  if (hint) {
    hint.textContent = anyChecked ? t("history.deleteHintFiles") : t("history.deleteHintNone");
  }
  if (confirmBtn) {
    confirmBtn.textContent = anyChecked ? t("history.deleteConfirmFiles") : t("history.deleteConfirmRecord");
  }
}

function setDeleteOption(id, countId, desc, count, total) {
  const input = $(`#${id}`);
  const countEl = $(`#${countId}`);
  if (input) {
    input.checked = false;
    input.disabled = count === 0;
    const option = input.closest(".modal-option");
    if (option) option.classList.toggle("disabled", count === 0);
  }
  if (countEl) {
    const detail = count === 0
      ? t("history.deleteCountNone")
      : total === 1 ? t("history.deleteCountOne") : t("history.deleteCountMany", { count });
    countEl.textContent = desc + " · " + detail;
  }
}

function ensureDeleteDialog() {
  if (deleteDialogBound) return;
  const dialog = $("#deleteDialog");
  if (!dialog) return;
  deleteDialogBound = true;
  $("#btnDeleteCancel").addEventListener("click", () => settleDeleteDialog(null));
  $("#btnDeleteClose").addEventListener("click", () => settleDeleteDialog(null));
  $("#btnDeleteConfirm").addEventListener("click", () => settleDeleteDialog({
    delete_transcript: $("#delTranscript").checked,
    delete_source: $("#delSource").checked,
    delete_audio: $("#delAudio").checked,
  }));
  ["delTranscript", "delSource", "delAudio"].forEach((id) => {
    const input = $(`#${id}`);
    if (input) input.addEventListener("change", updateDeleteDialogHint);
  });
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    settleDeleteDialog(null);
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) settleDeleteDialog(null);
  });
}

function settleDeleteDialog(value) {
  const dialog = $("#deleteDialog");
  if (dialog && dialog.open) dialog.close();
  const resolve = deleteDialogResolve;
  deleteDialogResolve = null;
  if (resolve) resolve(value);
}

function openDeleteDialog(tasks) {
  ensureDeleteDialog();
  const dialog = $("#deleteDialog");
  if (!dialog) return Promise.resolve(null);
  const counts = {
    transcript: tasks.filter((task) => task && task.has_transcript).length,
    source: tasks.filter((task) => task && task.has_source).length,
    audio: tasks.filter((task) => task && task.has_extracted_audio).length,
  };
  const summary = $("#deleteSummary");
  if (summary) {
    summary.textContent = tasks.length === 1
      ? t("history.deleteDescSingle", { name: tasks[0].original_filename || tasks[0].task_id })
      : t("history.deleteDescMulti", { count: tasks.length });
  }
  setDeleteOption("delTranscript", "delTranscriptCount", "SRT / TXT / JSON", counts.transcript, tasks.length);
  setDeleteOption("delSource", "delSourceCount", t("history.deleteOptionSource"), counts.source, tasks.length);
  setDeleteOption("delAudio", "delAudioCount", t("history.deleteOptionAudio"), counts.audio, tasks.length);
  updateDeleteDialogHint();
  if (!dialog.open) dialog.showModal();
  return new Promise((resolve) => {
    deleteDialogResolve = resolve;
  });
}

async function removeHistoryRecords(ids, options) {
  try {
    const data = await api("/api/tasks/bulk-delete", {
      method: "POST",
      body: Object.assign({ task_ids: ids }, options),
    });
    const deleted = new Set(data.deleted || ids);
    deleted.forEach((id) => {
      state.historySelected.delete(id);
      destroyItem(id);
    });
    state.history = state.history.filter((task) => !deleted.has(task.task_id));
    const parts = [t("history.toastDeleted", { count: deleted.size })];
    if (data.files_deleted) {
      parts.push(t("history.toastFilesDeleted", { count: data.files_deleted }) +
        (data.files_freed_human ? " (" + data.files_freed_human + ")" : ""));
    }
    const skipped = data.skipped || [];
    if (skipped.length) parts.push(t("history.toastSkipped", { count: skipped.length }));
    toast(parts.join("，"), "ok");
    await loadHistory();
  } catch (err) {
    showError(err);
  }
}

export async function deleteSelectedHistory() {
  const selected = selectableItems().filter((item) => state.historySelected.has(item.task.task_id));
  if (!selected.length) return;
  const options = await openDeleteDialog(selected.map((item) => item.task));
  if (!options) return;
  await removeHistoryRecords(selected.map((item) => item.task.task_id), options);
}

export async function loadHistory() {
  if (!state.auth || state.auth.authenticated === false) return;
  const search = $("#historySearch");
  const q = (search && search.value.trim()) || "";
  try {
    const data = await api("/api/tasks?limit=50&q=" + encodeURIComponent(q));
    state.history = data.tasks || [];
    renderHistory(data);
  } catch (err) {
    const box = $("#historyList");
    if (box) {
      box.innerHTML = '<div class="hist-empty">' +
        esc(t("history.loadFailed", { message: err.message || String(err) })) + "</div>";
    }
  }
}

// ------------------------------------------------------------------- render
function renderHistory(data) {
  const box = $("#historyList");
  if (!box) return;
  const tasks = data.tasks || [];

  if (!tasks.length) {
    Array.from(items.keys()).forEach(destroyItem);
    state.historySelected.clear();
    box.innerHTML = '<div class="hist-empty">' + esc(t("history.empty")) + "</div>";
    const countEl = $("#historyCount");
    if (countEl) countEl.textContent = t("history.count", { count: 0 });
    updateSelectionBar();
    return;
  }

  if (!box.querySelector(".hist-list")) {
    box.innerHTML = '<div class="hist-list"></div>';
  }
  const list = box.querySelector(".hist-list");

  const validIds = new Set(tasks.map((task) => task.task_id));
  Array.from(state.historySelected).forEach((id) => {
    if (!validIds.has(id)) state.historySelected.delete(id);
  });
  // Drop rows that disappeared first, so the ordering pass never has to hop
  // over a node that is about to be removed.
  Array.from(items.keys()).forEach((id) => {
    if (!validIds.has(id)) destroyItem(id);
  });

  // Reorder with a cursor instead of appending every row: moving a row detaches
  // it from the document, which resets the scroll position of any open
  // transcript inside it and makes the lyrics jump to the top while following
  // playback. Untouched rows stay where they are.
  let cursor = list.firstElementChild;
  tasks.forEach((task) => {
    let item = items.get(task.task_id);
    if (!item) {
      item = createItem(task);
      items.set(task.task_id, item);
    }
    updateItem(item, task);
    if (item.node === cursor) cursor = cursor.nextElementSibling;
    else list.insertBefore(item.node, cursor);
  });

  const countEl = $("#historyCount");
  if (countEl) {
    countEl.textContent = t("history.count", { count: data.total || tasks.length });
  }
  updateSelectionBar();
}

function createItem(task) {
  const node = document.createElement("article");
  node.className = "hist-item";
  node.dataset.task = task.task_id;
  node.innerHTML =
    '<div class="hist-row" role="button" tabindex="0" aria-expanded="false">' +
      '<label class="hist-check" title="' + esc(t("history.selectTitle")) + '">' +
        '<input type="checkbox" data-act="select" aria-label="' + esc(t("history.selectTitle")) + '" />' +
      "</label>" +
      '<button class="hist-play" type="button" data-act="play" title="' + esc(t("history.play")) +
        '" aria-label="' + esc(t("history.play")) + '">' + icon("play") + "</button>" +
      '<div class="hist-main">' +
        '<div class="hist-title"></div>' +
        '<div class="hist-sub">' +
          '<span data-role="status"></span>' +
          '<span class="badge neutral" data-role="rich" hidden>' + esc(t("history.richBadge")) + "</span>" +
          '<span class="mono" data-role="duration"></span>' +
          '<span class="mono" data-role="elapsed"></span>' +
          '<span class="dotsep">·</span>' +
          '<span data-role="created"></span>' +
          '<span data-role="stage"></span>' +
          '<span class="mono" data-role="id"></span>' +
        "</div>" +
      "</div>" +
      '<div class="hist-actions">' +
        '<button class="icon-btn" type="button" data-act="expand" title="' + esc(t("history.expand")) +
          '" aria-label="' + esc(t("history.expand")) + '">' + icon("chevron") + "</button>" +
        '<button class="icon-btn danger" type="button" data-act="stop" title="' + esc(t("history.stop")) +
          '" aria-label="' + esc(t("history.stop")) + '">' + icon("stop") + "</button>" +
        '<button class="icon-btn" type="button" data-act="retry" title="' + esc(t("history.retry")) +
          '" aria-label="' + esc(t("history.retry")) + '">' + icon("retry") + "</button>" +
        '<button class="icon-btn danger" type="button" data-act="delete" title="' + esc(t("history.delete")) +
          '" aria-label="' + esc(t("history.delete")) + '">' + icon("trash") + "</button>" +
      "</div>" +
    "</div>" +
    '<div class="hist-detail"><div class="hist-detail-inner"><div class="hist-detail-pad" data-role="detail"></div></div></div>';

  const item = {
    node,
    task,
    view: null,
    loading: false,
    wantPlay: false,
    playing: false,
  };

  const row = node.querySelector(".hist-row");
  row.addEventListener("click", (event) => {
    if (event.target.closest("button, label, input")) return;
    toggleItem(item);
  });
  row.addEventListener("keydown", (event) => {
    if (event.target.closest("button, label, input")) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      toggleItem(item);
    }
  });

  const selectEl = node.querySelector('[data-act="select"]');
  selectEl.addEventListener("click", (event) => event.stopPropagation());
  selectEl.addEventListener("change", (event) => {
    event.stopPropagation();
    toggleHistorySelection(item.task.task_id, event.target.checked);
  });

  node.querySelector('[data-act="play"]').addEventListener("click", (event) => {
    event.stopPropagation();
    playItem(item);
  });
  node.querySelector('[data-act="expand"]').addEventListener("click", (event) => {
    event.stopPropagation();
    toggleItem(item);
  });
  node.querySelector('[data-act="stop"]').addEventListener("click", (event) => {
    event.stopPropagation();
    stopTask(item.task.task_id);
  });
  node.querySelector('[data-act="retry"]').addEventListener("click", (event) => {
    event.stopPropagation();
    retryTask(item.task.task_id);
  });
  node.querySelector('[data-act="delete"]').addEventListener("click", (event) => {
    event.stopPropagation();
    deleteHistory(item.task.task_id);
  });

  return item;
}

function updateItem(item, task) {
  const previousStatus = item.task ? item.task.status : "";
  item.task = task;
  const node = item.node;
  node.querySelector(".hist-title").textContent = task.original_filename || "-";
  node.querySelector(".hist-title").title = task.original_filename || "";
  node.querySelector('[data-role="status"]').innerHTML = historyBadge(task.status);
  const richEl = node.querySelector('[data-role="rich"]');
  if (richEl) richEl.hidden = !task.rich_text;
  node.querySelector('[data-role="duration"]').textContent = task.duration_hms || "-";
  const elapsedEl = node.querySelector('[data-role="elapsed"]');
  const elapsed = Number(task.elapsed_sec);
  const hasElapsed = task.elapsed_sec != null && Number.isFinite(elapsed);
  elapsedEl.hidden = !hasElapsed;
  elapsedEl.textContent = hasElapsed ? t("history.elapsed", { time: fmtElapsed(elapsed) }) : "";
  node.querySelector('[data-role="created"]').textContent = fmtTime(task.created_at);
  node.querySelector('[data-role="stage"]').textContent = stageText(task);
  node.querySelector('[data-role="id"]').textContent = task.task_id;
  node.querySelector('[data-role="id"]').title = task.original_filename
    ? task.original_filename + " · " + fmtSize(task.size_bytes || 0)
    : task.task_id;

  const active = isActiveStatus(task.status);
  node.querySelector('[data-act="stop"]').hidden = !active;
  node.querySelector('[data-act="retry"]').hidden = active;
  node.querySelector('[data-act="delete"]').hidden = active;
  node.querySelector('[data-act="play"]').disabled = false;
  syncItemSelection(item);

  // A task that finished while its row was open: pull the final transcript.
  if (state.historyOpen.has(task.task_id) && item.view && previousStatus !== task.status) {
    if (task.status === "done" && !item.playing) reloadItem(item);
  }
}

function updatePlayIcon(item) {
  const btn = item.node.querySelector('[data-act="play"]');
  if (!btn) return;
  const playing = !!(item.view && item.view.isPlaying());
  item.playing = playing;
  btn.innerHTML = icon(playing ? "pause" : "play");
  btn.classList.toggle("playing", playing);
  btn.title = playing ? t("history.pause") : t("history.play");
  btn.setAttribute("aria-label", playing ? t("history.pause") : t("history.play"));
  item.node.classList.toggle("playing", playing);
}

// ---------------------------------------------------------------- accordion
function openItem(item) {
  const id = item.task.task_id;
  state.historyOpen.add(id);
  item.node.classList.add("open");
  const row = item.node.querySelector(".hist-row");
  row.setAttribute("aria-expanded", "true");
  item.node.querySelector('[data-act="expand"]').classList.add("rotated");
  if (!item.view && !item.loading) loadDetail(item);
}

function closeItem(item) {
  const id = item.task.task_id;
  state.historyOpen.delete(id);
  item.node.classList.remove("open");
  const row = item.node.querySelector(".hist-row");
  row.setAttribute("aria-expanded", "false");
  item.node.querySelector('[data-act="expand"]').classList.remove("rotated");
  if (item.view) {
    item.view.pause();
    updatePlayIcon(item);
  }
}

function toggleItem(item) {
  if (state.historyOpen.has(item.task.task_id)) closeItem(item);
  else openItem(item);
}

function playItem(item) {
  const id = item.task.task_id;
  if (!state.historyOpen.has(id)) {
    if (item.view) {
      openItem(item);
      item.view.play();
    } else {
      item.wantPlay = true;
      openItem(item);
    }
    return;
  }
  if (item.view) {
    item.view.toggle();
  } else if (!item.loading) {
    item.wantPlay = true;
    loadDetail(item);
  }
}

async function loadDetail(item) {
  const id = item.task.task_id;
  const pad = item.node.querySelector('[data-role="detail"]');
  item.loading = true;
  pad.innerHTML = '<div class="tx-loading"><span class="spinner"></span> ' + esc(t("history.detailLoading")) + "</div>";
  try {
    const data = await api("/api/tasks/" + encodeURIComponent(id));
    item.loading = false;
    if (!state.historyOpen.has(id)) {
      pad.innerHTML = "";
      return;
    }
    pad.innerHTML = "";
    item.view = new TranscriptView(pad, data, {
      collapsible: false,
      onPlayChange: () => updatePlayIcon(item),
    });
    if (item.wantPlay) {
      item.wantPlay = false;
      item.view.play();
    }
  } catch (err) {
    item.loading = false;
    pad.innerHTML = '<div class="hist-empty">' +
      esc(t("history.detailFailed", { message: err.message || String(err) })) + "</div>";
  }
}

function reloadItem(item) {
  if (item.view) {
    item.view.destroy();
    item.view = null;
  }
  loadDetail(item);
}

function destroyItem(id) {
  const item = items.get(id);
  if (!item) return;
  if (item.view) item.view.destroy();
  item.node.remove();
  items.delete(id);
  state.historyOpen.delete(id);
  state.historySelected.delete(id);
}

// ------------------------------------------------------------- task actions
export async function stopTask(taskId) {
  if (!taskId) return;
  if (!confirm(t("history.confirmStop"))) return;
  try {
    await api("/api/tasks/" + encodeURIComponent(taskId) + "/stop", { method: "POST" });
    toast(t("history.toastStopped"), "ok");
    const item = items.get(taskId);
    if (item && item.view) item.view.pause();
    await loadHistory();
  } catch (err) {
    showError(err);
  }
}

export async function retryTask(taskId) {
  if (!taskId) return;
  try {
    await api("/api/tasks/" + encodeURIComponent(taskId) + "/retry", { method: "POST" });
    toast(t("history.retryQueued"), "ok");
    const item = items.get(taskId);
    if (item && state.historyOpen.has(taskId)) reloadItem(item);
    await loadHistory();
  } catch (err) {
    showError(err);
  }
}

export async function deleteHistory(taskId) {
  if (!taskId) return;
  const item = items.get(taskId);
  if (!item || isActiveStatus(item.task.status)) return;
  const options = await openDeleteDialog([item.task]);
  if (!options) return;
  await removeHistoryRecords([taskId], options);
}

/** Expand a task row (used from other views, e.g. "查看转写记录"). */
export async function openHistory(taskId) {
  if (!taskId) return;
  let item = items.get(taskId);
  if (!item) {
    await loadHistory();
    item = items.get(taskId);
  }
  if (!item) return;
  openItem(item);
  if (typeof item.node.scrollIntoView === "function") {
    item.node.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
}

export function pauseAllHistory() {
  items.forEach((item) => {
    if (item.view) item.view.pause();
  });
}

/** Re-render summaries and open detail views after an interface-language change. */
export function refreshHistoryLanguage() {
  items.forEach((item) => {
    if (!item.task) return;
    updateItem(item, item.task);
    if (item.view && state.historyOpen.has(item.task.task_id)) reloadItem(item);
  });
  updateSelectionBar();
  updateDeleteDialogHint();
}
