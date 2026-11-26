import { $, esc } from "../core/dom.js";
import { api, adminToken, showError, toast, toError } from "../core/api.js";
import { fmtHms, fmtSize, suffixOf } from "../core/format.js";
import { icon } from "../core/icons.js";
import { t, translateStage } from "../core/i18n.js";
import { state } from "../core/state.js";
import { loadEnv } from "./env.js";
import { loadStorage } from "./storage.js";
import { loadHistory, stopTask } from "./history.js";

const NATIVE_AUDIO = new Set([".wav", ".mp3", ".flac"]);
const FFMPEG_AUDIO = new Set([".m4a", ".aac", ".opus", ".ogg", ".oga", ".wma", ".amr", ".aiff", ".aif", ".caf", ".mka", ".mp2", ".ac3", ".dts"]);
const VIDEO = new Set([".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv", ".m4v", ".ts", ".mpg", ".mpeg", ".3gp", ".3g2", ".rmvb", ".rm", ".vob", ".ogv"]);

// ---------------------------------------------------------------- file picker
function detectKind(file) {
  const ext = suffixOf(file.name);
  if (VIDEO.has(ext)) return "video";
  if (NATIVE_AUDIO.has(ext)) return "native";
  if (FFMPEG_AUDIO.has(ext)) return "ffmpeg";
  return "unknown";
}

function fileKey(file) {
  return [file.name, file.size, file.lastModified].join(":");
}

function fileDuration(file) {
  return state.fileDurations[fileKey(file)] || 0;
}

function syncRichTextAvailability() {
  const box = $("#richText");
  if (!box) return;
  const hasVideo = state.selectedFiles.some((file) => detectKind(file) === "video");
  const onlyAudio = hasVideo && $("#outputMode").value === "audio";
  box.disabled = onlyAudio;
  if (onlyAudio) box.checked = false;
  box.title = onlyAudio
    ? t("upload.richTitleDisabled")
    : t("upload.richTitle");
}

function fileInfoHtml() {
  const files = state.selectedFiles;
  if (!files.length) return "";
  const rows = files.map((file, index) => {
    const duration = fileDuration(file);
    const threshold = (state.env && state.env.settings && state.env.settings.autosplit_threshold_min) || 30;
    const extra = (duration ? " · " + fmtHms(duration) : "") +
      (duration && duration > threshold * 60 ? " · " + t("upload.autoSplit") : "");
    return '<div class="file-row">' +
      '<span class="file-index">' + (index + 1) + "</span>" +
      '<span class="file-name" title="' + esc(file.name) + '">' + esc(file.name) + "</span>" +
      '<span class="file-meta">' + fmtSize(file.size) + extra + "</span>" +
      '<button class="ghost small" type="button" data-remove-file="' + index + '">' +
        t("upload.remove") + "</button>" +
    "</div>";
  }).join("");
  return '<div class="file-list-head">' +
    t("upload.selectedCount", { count: files.length }) + "</div>" + rows;
}

export function renderFileInfo() {
  const box = $("#fileInfo");
  if (!box) return;
  if (!state.selectedFiles.length) {
    box.style.display = "none";
    box.innerHTML = "";
    return;
  }
  box.style.display = "block";
  box.innerHTML = fileInfoHtml();
}

export function validateFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  const ffOk = !state.env || (state.env.ffmpeg && state.env.ffmpeg.found);
  const accepted = [];
  const errors = [];
  files.forEach((file) => {
    const kind = detectKind(file);
    if (kind === "unknown") {
      errors.push(t("upload.errUnsupported", { name: file.name }));
    } else if ((kind === "ffmpeg" || kind === "video") && !ffOk) {
      errors.push(t("upload.errFfmpeg", { name: file.name }));
    } else {
      accepted.push(file);
    }
  });
  const merged = state.selectedFiles.slice();
  const seen = new Set(merged.map(fileKey));
  accepted.forEach((file) => {
    const key = fileKey(file);
    if (!seen.has(key)) {
      merged.push(file);
      seen.add(key);
    }
  });
  state.selectedFiles = merged;

  const box = $("#errBox");
  box.className = "notice err";
  box.textContent = errors.join("\n");
  $("#errActions").hidden = !errors.length;

  const hasVideo = accepted.some((file) => detectKind(file) === "video");
  $("#warnBox").className = "notice warn";
  $("#warnBox").textContent = hasVideo ? t("upload.warnVideo") : "";
  $("#outputRow").hidden = !hasVideo;
  syncRichTextAvailability();

  const hasBatch = !$("#batchBox").hidden;
  $("#progressCard").hidden = !(errors.length || hasVideo || hasBatch);

  $("#btnUpload").disabled = state.selectedFiles.length === 0;
  $("#btnReset").disabled = state.selectedFiles.length === 0 && errors.length === 0;
  $("#uploadHint").textContent = "";
  renderFileInfo();
  accepted.forEach(probeClientDuration);
}

export function removeSelectedFile(index) {
  state.selectedFiles.splice(index, 1);
  renderFileInfo();
  $("#btnUpload").disabled = state.selectedFiles.length === 0;
  $("#btnReset").disabled = state.selectedFiles.length === 0;
  $("#errBox").textContent = "";
  $("#errActions").hidden = true;
  if (!state.selectedFiles.length) {
    $("#outputRow").hidden = true;
    $("#warnBox").textContent = "";
    if ($("#batchBox").hidden) $("#progressCard").hidden = true;
  }
  syncRichTextAvailability();
}

function probeClientDuration(file) {
  const kind = detectKind(file);
  if (kind === "unknown") return;
  const key = fileKey(file);
  if (state.fileDurations[key]) return;
  const el = document.createElement(kind === "video" ? "video" : "audio");
  const url = URL.createObjectURL(file);
  el.preload = "metadata";
  el.onloadedmetadata = () => {
    if (isFinite(el.duration) && el.duration > 0) {
      state.fileDurations[key] = el.duration;
      renderFileInfo();
    }
    URL.revokeObjectURL(url);
  };
  el.onerror = () => URL.revokeObjectURL(url);
  el.src = url;
}

// ------------------------------------------------------------------- upload
function uploadOne(file, mode, rich, onProgress) {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("rich_text", rich ? "1" : "0");
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/upload?get=status&output=" + encodeURIComponent(mode));
    const token = adminToken();
    if (token) xhr.setRequestHeader("X-Admin-Token", token);
    xhr.upload.onprogress = (event) => {
      if (!event.lengthComputable || !onProgress) return;
      onProgress(Math.round(event.loaded / event.total * 100));
    };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = xhr.responseText; }
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(toError(xhr.status, data));
        return;
      }
      resolve(data);
    };
    xhr.onerror = () => reject(new Error(t("progress.uploadNetworkError")));
    xhr.send(fd);
  });
}

function batchStatusBadge(status) {
  const labels = {
    waiting: t("progress.status.waiting"),
    uploading: t("progress.status.uploading"),
    queued: t("progress.status.queued"),
    running: t("progress.status.running"),
    done: t("progress.status.done"),
    failed: t("progress.status.failed"),
    stopped: t("progress.status.stopped"),
  };
  const cls = status === "done" ? "done"
    : status === "failed" ? "failed"
      : status === "stopped" ? "neutral"
        : status === "running" || status === "uploading" ? "running" : "queued";
  return '<span class="badge ' + cls + '">' + esc(labels[status] || status) + "</span>";
}

export function renderBatch() {
  const box = $("#batchList");
  if (!box) return;
  const items = state.batchItems;
  if (!items.length) {
    box.innerHTML = '<div class="empty">' + esc(t("progress.empty")) + "</div>";
    return;
  }
  const rows = items.map((item) => {
    const active = ["uploading", "queued", "running"].includes(item.status);
    const progress = item.status === "uploading"
      ? t("progress.uploadPct", { pct: item.uploadPct || 0 })
      : item.status === "running"
        ? (item.progress || 0) + "%"
        : item.stage || "";
    const action = item.task_id && active
      ? '<button class="icon-btn danger" type="button" data-batch-stop="' + esc(item.task_id) +
        '" title="' + esc(t("progress.stop")) + '" aria-label="' + esc(t("progress.stop")) + '">' +
        icon("stop") + "</button>"
      : "";
    return (
      "<tr>" +
        '<td><div class="batch-file"><span>' + esc(item.file.name) + '</span>' +
          '<span class="mono">' + fmtSize(item.file.size) + (item.task_id ? " · " + esc(item.task_id) : "") + "</span></div></td>" +
        "<td>" + batchStatusBadge(item.status) + "</td>" +
        '<td class="right" style="color:var(--muted)">' + esc(progress) + "</td>" +
        "<td><div class='history-actions'>" + action + "</div></td>" +
      "</tr>"
    );
  }).join("");
  box.innerHTML =
    "<table><tr><th>" + esc(t("progress.file")) + "</th><th>" + esc(t("progress.status")) +
    "</th><th class='right'>" + esc(t("progress.progress")) + "</th><th></th></tr>" +
    rows + "</table>";
}

function setBatchSummary() {
  const items = state.batchItems;
  const finished = items.filter((item) => ["done", "failed", "stopped"].includes(item.status)).length;
  const failed = items.filter((item) => item.status === "failed").length;
  $("#batchSummary").textContent = items.length
    ? t("progress.summary", { done: finished, total: items.length }) + (failed ? t("progress.failed", { failed }) : "")
    : "";
}

export function clearUI() {
  clearInterval(state.pollTimer);
  state.pollTimer = null;
  clearInterval(state.batchTimer);
  state.batchTimer = null;
  $("#progressCard").hidden = true;
  $("#batchBox").hidden = true;
  $("#errBox").textContent = "";
  $("#errBox").className = "notice err";
  $("#warnBox").textContent = "";
  $("#errActions").hidden = true;
  $("#batchList").innerHTML = "";
  $("#batchSummary").textContent = "";
  state.batchIds = [];
  state.batchItems = [];
  state.batchTasks = {};
}

export function fullReset() {
  clearUI();
  state.selectedFiles = [];
  state.fileDurations = {};
  state.taskId = null;
  state.clientDuration = null;
  $("#fileInput").value = "";
  $("#fileInfo").style.display = "none";
  $("#fileInfo").innerHTML = "";
  $("#outputRow").hidden = true;
  $("#btnUpload").disabled = true;
  $("#btnReset").disabled = true;
  $("#uploadHint").textContent = "";
  syncRichTextAvailability();
}

export async function startUpload() {
  const files = state.selectedFiles.slice();
  if (!files.length) return;
  clearUI();
  state.taskId = null;
  // The selected files move into the progress table. Clear the picker so a
  // later upload does not look like it still contains the running batch.
  state.selectedFiles = [];
  state.fileDurations = {};
  $("#fileInfo").style.display = "none";
  $("#fileInfo").innerHTML = "";
  $("#outputRow").hidden = true;
  $("#warnBox").textContent = "";
  $("#fileInput").value = "";
  $("#btnUpload").disabled = true;
  $("#btnReset").disabled = false;
  $("#progressCard").hidden = false;
  $("#batchBox").hidden = false;
  const richChecked = !!($("#richText") && $("#richText").checked && !$("#richText").disabled);
  state.batchItems = files.map((file) => {
    const mode = detectKind(file) === "video" ? $("#outputMode").value : "text";
    return {
      file, status: "waiting", stage: t("progress.stage.waiting"), progress: 0, uploadPct: 0,
      task_id: null, error: "", mode, rich: richChecked && mode !== "audio",
    };
  });
  renderBatch();
  setBatchSummary();

  for (let index = 0; index < state.batchItems.length; index += 1) {
    const item = state.batchItems[index];
    item.status = "uploading";
    item.stage = t("progress.stage.uploading");
    renderBatch();
    try {
      const data = await uploadOne(item.file, item.mode, item.rich, (pct) => {
        item.uploadPct = pct;
        $("#uploadHint").textContent = t("progress.uploadCount", {
          index: index + 1, total: files.length, pct,
        });
        renderBatch();
      });
      item.task_id = data.task_id;
      item.status = data.status || "queued";
      item.stage = t("progress.stage.queued");
      item.uploadPct = 100;
      state.batchIds.push(data.task_id);
      state.batchTasks[data.task_id] = item;
      state.taskId = data.task_id;
    } catch (err) {
      item.status = "failed";
      item.stage = err.message || t("progress.uploadFailed");
      item.error = err.message || String(err);
      if (err.status === 401) {
        showError(err);
        break;
      }
    }
    renderBatch();
    setBatchSummary();
  }
  $("#uploadHint").textContent = "";
  if (!state.batchIds.length) {
    $("#btnUpload").disabled = state.selectedFiles.length === 0;
    setBatchSummary();
    return;
  }
  await pollBatch();
}

async function pollBatch() {
  clearInterval(state.batchTimer);
  let running = false;
  let finished = false;
  const tick = async () => {
    if (running) return;
    running = true;
    try {
      const list = await api("/api/tasks?limit=200");
      const byId = {};
      (list.tasks || []).forEach((task) => { byId[task.task_id] = task; });
      let active = 0;
      state.batchItems.forEach((item) => {
        if (!item.task_id) return;
        const task = byId[item.task_id];
        if (!task) return;
        item.status = task.status;
        item.stage = translateStage(task.stage);
        item.progress = task.progress || 0;
        if (task.status === "queued" || task.status === "running") active += 1;
        if (task.status === "failed") item.error = task.error || t("progress.taskFailed");
      });
      renderBatch();
      setBatchSummary();
      if (active === 0) {
        finished = true;
        clearInterval(state.batchTimer);
        state.batchTimer = null;
        $("#btnUpload").disabled = state.selectedFiles.length === 0;
        loadEnv();
        loadStorage();
        await loadHistory();
        const done = state.batchItems.filter((item) => item.status === "done").length;
        const failed = state.batchItems.filter((item) => item.status === "failed");
        if (done) toast(t("progress.historyToast", { done }), "ok");
        if (failed.length) {
          toast(t("progress.failedToast", { failed: failed.length }), "err");
        }
      }
    } catch (err) {
      finished = true;
      clearInterval(state.batchTimer);
      state.batchTimer = null;
      showError(err);
      $("#btnUpload").disabled = state.selectedFiles.length === 0;
    } finally {
      running = false;
    }
  };
  await tick();
  if (!finished) {
    state.batchTimer = setInterval(tick, 1500);
  }
}

export function bindBatchActions() {
  $("#batchList").addEventListener("click", (event) => {
    const stop = event.target.closest("[data-batch-stop]");
    if (stop) stopTask(stop.dataset.batchStop);
  });
  const modeEl = $("#outputMode");
  if (modeEl) modeEl.addEventListener("change", syncRichTextAvailability);
  syncRichTextAvailability();
}
