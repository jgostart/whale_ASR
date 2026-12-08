import { $ } from "../core/dom.js";
import { api, showError, toast } from "../core/api.js";
import { getLanguage, setLanguage, t } from "../core/i18n.js";
import { state } from "../core/state.js";
import { loadEnv } from "./env.js";
import { loadStorage } from "./storage.js";
import { downloadCredentials } from "./auth.js";
import { syncUpdateSettings } from "./update.js";

export async function loadSettings(options) {
  const applyLanguage = !(options && options.applyLanguage === false);
  try {
    const data = await api("/api/settings");
    state.settings = data;
    const serverLang = data.ui_language || "";
    if (applyLanguage && serverLang && serverLang !== getLanguage()) {
      await setLanguage(serverLang);
    } else if (applyLanguage && !serverLang && state.auth && state.auth.authenticated) {
      // First visit: remember the browser-detected language on the server.
      try {
        const saved = await api("/api/settings", {
          method: "PUT", body: { ui_language: getLanguage() },
        });
        data.ui_language = getLanguage();
        state.settings = saved.settings || data;
      } catch (err) { /* local choice is still stored in localStorage */ }
    }
    const eff = data.effective || {};
    $("#setAutosplit").checked = data.autosplit_enabled !== false;
    $("#setThreshold").value = data.autosplit_threshold_min || 30;
    $("#setChunk").value = data.autosplit_chunk_min || 30;
    $("#setTimeout").value = data.infer_timeout_sec || 1800;
    $("#setConcurrency").value = data.infer_concurrency || 1;
    $("#setMaxUpload").value = data.max_upload_mb || 4096;
    $("#setKeepWav").checked = !!data.keep_converted_wav;
    $("#setAllowInstall").checked = data.allow_web_install !== false;
    $("#setRichText").checked = data.rich_text_default === true;
    const perTaskRich = $("#richText");
    if (perTaskRich) perTaskRich.checked = data.rich_text_default === true && !perTaskRich.disabled;
    $("#setBackend").value = data.inference_backend || "auto";
    $("#setLlama").value = data.llama_bin || "";
    const autoPlaceholder = t("settings.placeholderAuto");
    $("#setLlama").placeholder = eff.llama_bin || autoPlaceholder;
    $("#setLlamaAvx2").value = data.llama_bin_avx2 || "";
    $("#setLlamaAvx2").placeholder = eff.llama_bin_avx2 || autoPlaceholder;
    $("#setLlamaCuda").value = data.llama_bin_cuda || "";
    $("#setLlamaCuda").placeholder = eff.llama_bin_cuda || autoPlaceholder;
    $("#setLlamaVulkan").value = data.llama_bin_vulkan || "";
    $("#setLlamaVulkan").placeholder = eff.llama_bin_vulkan || autoPlaceholder;
    $("#setModel").value = data.model_path || "";
    $("#setModel").placeholder = eff.model_path || autoPlaceholder;
    $("#setVad").value = data.vad_path || "";
    $("#setVad").placeholder = eff.vad_path || autoPlaceholder;
    const streamBin = $("#setStreamBin");
    if (streamBin) {
      streamBin.value = data.stream_bin || "";
      streamBin.placeholder = eff.stream_bin || autoPlaceholder;
    }
    const streamBackend = $("#setStreamBackend");
    if (streamBackend) streamBackend.value = data.stream_backend || "auto";
    $("#setDataDir").value = data.data_dir || "";
    $("#setDataDir").placeholder = eff.data_dir || autoPlaceholder;
    $("#setDbPath").value = data.db_path || "";
    $("#setDbPath").placeholder = eff.db_path || autoPlaceholder;
    $("#setAuthEnabled").checked = data.auth_enabled !== false;
    $("#accountName").textContent = state.auth && state.auth.username
      ? t("settings.accountName", { name: state.auth.username }) : "";
    $("#settingsFile").textContent = data.settings_file || "";
    syncUpdateSettings(data);
    const currentVersion = $("#updateCurrent");
    if (currentVersion && state.systemInfo && state.systemInfo.version) {
      currentVersion.textContent = "v" + state.systemInfo.version;
    }
  } catch (err) {
    toast(t("settings.loadFailed", { message: err.message }), "err");
  }
}

export async function saveSettings() {
  const body = {
    autosplit_enabled: $("#setAutosplit").checked,
    autosplit_threshold_min: Number($("#setThreshold").value || 30),
    autosplit_chunk_min: Number($("#setChunk").value || 30),
    infer_timeout_sec: Number($("#setTimeout").value || 1800),
    infer_concurrency: Number($("#setConcurrency").value || 1),
    max_upload_mb: Number($("#setMaxUpload").value || 4096),
    keep_converted_wav: $("#setKeepWav").checked,
    allow_web_install: $("#setAllowInstall").checked,
    rich_text_default: $("#setRichText").checked,
    ui_language: getLanguage(),
    auth_enabled: $("#setAuthEnabled").checked,
    inference_backend: $("#setBackend").value,
    llama_bin: $("#setLlama").value.trim(),
    llama_bin_avx2: $("#setLlamaAvx2").value.trim(),
    llama_bin_cuda: $("#setLlamaCuda").value.trim(),
    llama_bin_vulkan: $("#setLlamaVulkan").value.trim(),
    model_path: $("#setModel").value.trim(),
    vad_path: $("#setVad").value.trim(),
    stream_bin: $("#setStreamBin") ? $("#setStreamBin").value.trim() : "",
    stream_backend: $("#setStreamBackend") ? $("#setStreamBackend").value : "auto",
    data_dir: $("#setDataDir").value.trim(),
    db_path: $("#setDbPath").value.trim(),
    update_base_url: $("#setUpdateBase").value.trim(),
    update_auto_check: $("#setUpdateAuto").checked,
  };

  try {
    const data = await api("/api/settings", { method: "PUT", body });
    state.settings = data.settings;
    toast(t("settings.saved"), "ok");
    await Promise.all([loadEnv(), loadSettings(), loadStorage()]);
  } catch (err) {
    showError(err);
    toast(t("settings.saveFailed", { message: err.message }), "err");
  }
}

export async function changePassword() {
  const current = $("#setCurrentPassword").value;
  const next = $("#setNewPassword").value;
  const confirmValue = $("#setConfirmPassword").value;
  if (!next) { toast(t("settings.passwordRequired"), "err"); return; }
  if (next !== confirmValue) { toast(t("settings.passwordMismatch"), "err"); return; }
  try {
    const data = await api("/api/auth/password", {
      method: "POST",
      body: { current_password: current, new_password: next, confirm: confirmValue },
    });
    downloadCredentials(data.username, next);
    $("#setCurrentPassword").value = "";
    $("#setNewPassword").value = "";
    $("#setConfirmPassword").value = "";
    toast(t("settings.passwordChanged"), "ok");
  } catch (err) {
    showError(err);
  }
}
