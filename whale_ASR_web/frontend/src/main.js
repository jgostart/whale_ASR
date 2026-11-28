import "./styles/base.css";
import "./styles/layout.css";
import "./styles/auth.css";
import "./styles/transcript.css";
import "./styles/history.css";
import "./styles/misc.css";

import { $, $$ } from "./core/dom.js";
import { api, toast } from "./core/api.js";
import { state } from "./core/state.js";
import { initI18n, onLanguageChange, setLanguage, syncLanguageControls, t } from "./core/i18n.js";

import { bootAuth, initAuth, logout, refreshAuthLanguage, submitAuth } from "./features/auth.js";
import { installFfmpeg, loadEnv, resetBackend, setFfmpegPath } from "./features/env.js";
import { loadSettings, saveSettings, changePassword } from "./features/settings.js";
import {
  clearStorageSelection, deleteSelectedStorage, deleteStorageDay, deleteStorageFile,
  loadStorage, runCleanup, saveQuota, selectAllStorage, toggleStorageDay, toggleStorageFile,
} from "./features/storage.js";
import { loadTokens, createToken, revokeToken, deleteToken, renderSkillTokens, copyText } from "./features/tokens.js";
import { downloadSkill, previewSkill } from "./features/skill.js";
import { bindUpdate, initUpdate } from "./features/update.js";
import {
  bindBatchActions, clearUI, fullReset, removeSelectedFile, renderBatch, renderFileInfo,
  startUpload, validateFiles,
} from "./features/transcribe.js";
import {
  clearHistorySelection, deleteSelectedHistory, loadHistory, pauseAllHistory,
  refreshHistoryLanguage, selectAllHistory,
} from "./features/history.js";

function hasApp() {
  return !!$("#appWrap") && !$("#appWrap").hidden;
}

async function refreshLanguageUI() {
  if (!hasApp()) return;
  renderFileInfo();
  renderBatch();
  refreshHistoryLanguage();
  loadEnv();
  loadSettings({ applyLanguage: false });
  loadStorage();
  loadHistory();
  loadTokens();
}

async function changeLanguage(lang) {
  if (state.auth && state.auth.authenticated) {
    try {
      const data = await api("/api/settings", { method: "PUT", body: { ui_language: lang } });
      state.settings = data.settings || state.settings;
    } catch (err) { /* keep the local choice even if the server call fails */ }
  }
  await setLanguage(lang);
  syncLanguageControls();
}

// ---------------------------------------------------------------- tabs
function showTab(name) {
  if (!name) name = "transcribe";
  const gate = $("#authGate");
  if (gate && !gate.hidden) return;
  $$(".tabs button[data-tab]").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === name));
  $$("section.tab").forEach((sec) => sec.classList.toggle("active", sec.id === "tab-" + name));
  if (location.hash.slice(1) !== name) history.replaceState(null, "", "#" + name);
  if (name === "env") loadEnv();
  if (name === "storage") loadStorage();
  if (name === "settings") loadSettings();
  if (name === "tokens") loadTokens();
  if (name === "skill") loadTokens();
  if (name === "transcribe") loadHistory();
}

async function loadStats() {
  try {
    const data = await api("/stats");
    if (state.env) {
      const pill = $("#pillQueue");
      if (pill) pill.textContent = t("app.queuePill", {
        queue: data.queue_size || 0,
        running: data.running || 0,
        concurrency: data.concurrency || 1,
      });
    }
  } catch (err) { /* ignore */ }
}

function stopAllPlayback() {
  pauseAllHistory();
}

// ---------------------------------------------------------------- bind
function bind() {
  $$(".tabs button[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => showTab(btn.dataset.tab));
  });
  window.addEventListener("hashchange", () => showTab(location.hash.slice(1)));

  $("#authForm").addEventListener("submit", submitAuth);
  $("#btnForgotPassword").addEventListener("click", () => {
    const box = $("#forgotBox");
    box.hidden = !box.hidden;
    if (!box.hidden) box.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
  $("#btnHeaderLogout").addEventListener("click", () => {
    if (confirm(t("app.logoutConfirm"))) logout();
  });
  $("#btnLogout").addEventListener("click", () => {
    if (confirm(t("app.logoutConfirm"))) logout();
  });

  $$("[data-lang-select]").forEach((el) => {
    el.addEventListener("change", () => changeLanguage(el.value));
  });
  onLanguageChange(() => {
    syncLanguageControls();
    refreshAuthLanguage();
    refreshLanguageUI();
  });

  // ------------------------------------------------------------ upload
  const drop = $("#drop");
  const input = $("#fileInput");
  drop.addEventListener("click", () => input.click());
  drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    drop.classList.remove("over");
    const files = event.dataTransfer.files;
    if (files && files.length) validateFiles(files);
  });
  input.addEventListener("change", () => {
    if (input.files && input.files.length) validateFiles(input.files);
    input.value = "";
  });

  $("#fileInfo").addEventListener("click", (event) => {
    const remove = event.target.closest("[data-remove-file]");
    if (!remove) return;
    removeSelectedFile(Number(remove.dataset.removeFile));
  });
  $("#btnUpload").addEventListener("click", startUpload);
  $("#btnReset").addEventListener("click", fullReset);
  $("#btnGoEnv").addEventListener("click", () => showTab("env"));
  bindBatchActions();

  // -------------------------------------------------------------- history
  $("#btnHistoryRefresh").addEventListener("click", loadHistory);
  $("#historySearch").addEventListener("input", () => {
    clearTimeout(state.historySearchTimer);
    state.historySearchTimer = setTimeout(loadHistory, 250);
  });
  $("#historySelectAll").addEventListener("change", (event) => selectAllHistory(event.target.checked));
  $("#btnHistoryDelete").addEventListener("click", deleteSelectedHistory);
  $("#btnHistoryClear").addEventListener("click", clearHistorySelection);

  // --------------------------------------------------------------- tokens
  $("#btnCreateToken").addEventListener("click", createToken);
  $("#btnRefreshTokens").addEventListener("click", loadTokens);
  $("#tokenList").addEventListener("click", (event) => {
    const copy = event.target.closest("[data-copy-token]");
    const revoke = event.target.closest("[data-revoke-token]");
    const del = event.target.closest("[data-delete-token]");
    if (copy) {
      const secret = state.tokenSecrets[copy.dataset.copyToken];
      if (secret) copyText(secret);
      else toast(t("tokens.copyOldUnavailable"), "err");
    } else if (revoke) {
      revokeToken(revoke.dataset.revokeToken);
    } else if (del) {
      deleteToken(del.dataset.deleteToken);
    }
  });
  $("#skillTokenSearch").addEventListener("input", renderSkillTokens);
  $("#skillTokenSelect").addEventListener("change", () => {
    state.skillTokenId = $("#skillTokenSelect").value;
  });
  $("#btnSkillDownload").addEventListener("click", downloadSkill);
  $("#btnSkillPreview").addEventListener("click", previewSkill);

  // ------------------------------------------------------------------ env
  $("#btnApt").addEventListener("click", () => installFfmpeg("apt"));
  $("#btnPip").addEventListener("click", () => installFfmpeg("pip"));
  $("#btnDownload").addEventListener("click", () => installFfmpeg("download"));
  $("#btnReDetect").addEventListener("click", loadEnv);
  $("#btnRefreshEnv").addEventListener("click", loadEnv);
  $("#btnSetPath").addEventListener("click", setFfmpegPath);
  $("#btnResetBackend").addEventListener("click", resetBackend);

  // -------------------------------------------------------------- storage
  $("#btnStorageRefresh").addEventListener("click", loadStorage);
  $("#btnSaveQuota").addEventListener("click", saveQuota);
  $("#btnCleanupDry").addEventListener("click", () => runCleanup(true));
  $("#btnCleanupRun").addEventListener("click", () => {
    if (confirm(t("storage.confirmRun"))) runCleanup(false);
  });
  $("#storageSelectAll").addEventListener("change", (event) => selectAllStorage(event.target.checked));
  $("#btnStorageDeleteSel").addEventListener("click", deleteSelectedStorage);
  $("#btnStorageClearSel").addEventListener("click", clearStorageSelection);
  $("#storageTree").addEventListener("click", (event) => {
    const fileBtn = event.target.closest("[data-del-file]");
    const dayBtn = event.target.closest("[data-del-day]");
    if (fileBtn) deleteStorageFile(fileBtn.dataset.delFile, fileBtn.dataset.name);
    else if (dayBtn) deleteStorageDay(dayBtn.dataset.delDay);
  });
  $("#storageTree").addEventListener("change", (event) => {
    const fileCheck = event.target.closest("[data-select-file]");
    const dayCheck = event.target.closest("[data-day-select]");
    if (fileCheck) {
      toggleStorageFile(fileCheck.dataset.selectFile, fileCheck.dataset.name, fileCheck.checked);
    } else if (dayCheck) {
      toggleStorageDay(dayCheck.dataset.daySelect, dayCheck.checked);
    }
  });

  // ------------------------------------------------------------- settings
  $("#btnSaveSettings").addEventListener("click", saveSettings);
  $("#btnChangePassword").addEventListener("click", changePassword);

  $("#skillBaseUrl").value = location.origin && location.origin !== "null"
    ? location.origin
    : "http://127.0.0.1:12888";

  bindUpdate();
}

// ---------------------------------------------------------------- bootstrap
function startApp() {
  $("#authGate").hidden = true;
  $("#appWrap").hidden = false;
  $("#btnHeaderLogout").hidden = !!(state.auth && state.auth.auth_enabled === false);
  if ($("#accountName")) {
    $("#accountName").textContent = state.auth && state.auth.username
      ? t("settings.accountName", { name: state.auth.username }) : "";
  }
  showTab(location.hash.slice(1) || "transcribe");
  loadEnv();
  loadSettings();
  loadStorage();
  loadStats();
  loadHistory();
  loadTokens();
  initUpdate();
  clearInterval(state.statsTimer);
  state.statsTimer = setInterval(() => {
    loadStats();
    if (document.querySelector("#tab-transcribe.active")) loadHistory();
  }, 5000);
}

async function init() {
  await initI18n();
  bind();
  initAuth({
    onReady: startApp,
    onLogout: () => {
      stopAllPlayback();
      clearUI();
    },
  });
  await bootAuth();
}

document.addEventListener("DOMContentLoaded", init);
