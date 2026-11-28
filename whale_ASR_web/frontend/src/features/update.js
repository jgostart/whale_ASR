import { $ } from "../core/dom.js";
import { api, showError, toast } from "../core/api.js";
import { t } from "../core/i18n.js";
import { state } from "../core/state.js";

const POLL_INTERVAL = 1500;
const POLL_LIMIT = 120;
let pollTimer = null;

function setStatus(text, kind) {
  const el = $("#updateStatus");
  if (!el) return;
  el.textContent = text || "";
  el.classList.remove("ok", "warn", "err");
  if (kind) el.classList.add(kind);
}

function paintVersion(version, hasUpdate) {
  const pill = $("#pillVersion");
  if (pill) {
    pill.textContent = version ? "v" + version + (hasUpdate ? " ↑" : "") : "v—";
    pill.classList.toggle("update-available", !!hasUpdate);
    pill.title = version ? t("update.pillTitleVersion", { version }) : t("update.pillTitle");
  }
  const current = $("#updateCurrent");
  if (current && version) current.textContent = "v" + version;
}

function showNotes(notes) {
  const box = $("#updateNotes");
  if (!box) return;
  const lines = Array.isArray(notes) ? notes.filter(Boolean) : [];
  box.hidden = !lines.length;
  box.textContent = lines.length ? t("update.notesTitle") + "\n" + lines.map((line) => "· " + line).join("\n") : "";
}

export async function loadSystemInfo() {
  try {
    const info = await api("/api/system/info");
    state.systemInfo = info;
    paintVersion(info.version);
    const base = $("#setUpdateBase");
    if (base && !base.value) base.value = info.update_base_url || "";
    const auto = $("#setUpdateAuto");
    if (auto) auto.checked = info.update_auto_check !== false;
    if (info.apply_state && info.apply_state.running) {
      setStatus(t("update.applying"), "warn");
    }
    return info;
  } catch (err) {
    paintVersion(state.systemInfo && state.systemInfo.version);
    return null;
  }
}

export function syncUpdateSettings(data) {
  if (!data) return;
  const base = $("#setUpdateBase");
  if (base) base.value = data.update_base_url || "";
  const auto = $("#setUpdateAuto");
  if (auto) auto.checked = data.update_auto_check !== false;
}

export async function checkForUpdate(options) {
  const silent = !!(options && options.silent);
  const btn = $("#btnCheckUpdate");
  if (btn) btn.disabled = true;
  if (!silent) setStatus(t("update.checking"));
  try {
    const info = await api("/api/system/update/check");
    state.updateInfo = info;
    paintVersion(info.current, info.update_available);
    const latestEl = $("#updateLatest");
    if (latestEl) latestEl.textContent = "v" + info.latest;
    showNotes(info.notes);
    const applyBtn = $("#btnApplyUpdate");
    const frozen = !!(state.systemInfo && state.systemInfo.frozen);
    if (info.update_available && frozen) {
      if (applyBtn) applyBtn.hidden = true;
      setStatus(t("update.desktopOnly", { latest: info.latest }), "warn");
      return info;
    }
    if (info.update_available) {
      if (applyBtn) {
        applyBtn.hidden = false;
        applyBtn.textContent = t("update.applyTo", { version: info.latest });
      }
      const message = t("update.available", { current: info.current, latest: info.latest });
      setStatus(message, "warn");
      if (!silent) toast(message, "ok");
    } else {
      if (applyBtn) applyBtn.hidden = true;
      const message = t("update.upToDate", { version: info.current });
      setStatus(message, "ok");
      if (!silent) toast(message, "ok");
    }
    return info;
  } catch (err) {
    state.updateInfo = null;
    const applyBtn = $("#btnApplyUpdate");
    if (applyBtn) applyBtn.hidden = true;
    setStatus(t("update.checkFailed", { message: err.message || String(err) }), "err");
    if (!silent) showError(err);
    return null;
  } finally {
    if (btn) btn.disabled = false;
  }
}

export async function saveUpdateSource() {
  const base = (($("#setUpdateBase") && $("#setUpdateBase").value) || "").trim();
  const auto = !!($("#setUpdateAuto") && $("#setUpdateAuto").checked);
  try {
    const data = await api("/api/settings", {
      method: "PUT",
      body: { update_base_url: base, update_auto_check: auto },
    });
    state.settings = data.settings || state.settings;
    toast(t("update.saved"), "ok");
    setStatus("");
  } catch (err) {
    showError(err);
  }
}

function startHealthPoll(expectedVersion) {
  if (pollTimer) clearInterval(pollTimer);
  let tries = 0;
  pollTimer = setInterval(async () => {
    tries += 1;
    try {
      const res = await fetch("/health", { cache: "no-store", credentials: "same-origin" });
      if (res.ok) {
        const data = await res.json().catch(() => ({}));
        if (!expectedVersion || !data.version || data.version === expectedVersion) {
          clearInterval(pollTimer);
          pollTimer = null;
          location.reload();
          return;
        }
      }
    } catch (err) { /* still restarting */ }
    if (tries >= POLL_LIMIT) {
      clearInterval(pollTimer);
      pollTimer = null;
      setStatus(t("update.restartTimeout"), "err");
    }
  }, POLL_INTERVAL);
}

export async function applyUpdate() {
  const info = state.updateInfo;
  const version = (info && info.latest) || "?";
  if (state.systemInfo && state.systemInfo.frozen) {
    toast(t("update.desktopOnly", { latest: version }), "err");
    return;
  }
  if (!confirm(t("update.confirmApply", { version }))) return;
  const btn = $("#btnApplyUpdate");
  if (btn) btn.disabled = true;
  setStatus(t("update.applying"), "warn");
  try {
    const source = (($("#setUpdateBase") && $("#setUpdateBase").value) || "").trim();
    const result = await api("/api/system/update/apply", {
      method: "POST",
      body: { source, restart: true },
    });
    if (result.restarting) {
      setStatus(t("update.restarting", { version: result.to }), "warn");
      startHealthPoll(result.to);
    } else {
      const message = t("update.restartManual", { version: result.to });
      setStatus(message, "warn");
      toast(message, "ok");
    }
  } catch (err) {
    setStatus(t("update.failed", { message: err.message || String(err) }), "err");
    showError(err);
  } finally {
    if (btn) btn.disabled = false;
  }
}

export function bindUpdate() {
  const check = $("#btnCheckUpdate");
  if (check) check.addEventListener("click", () => checkForUpdate());
  const apply = $("#btnApplyUpdate");
  if (apply) apply.addEventListener("click", applyUpdate);
  const save = $("#btnSaveUpdateSource");
  if (save) save.addEventListener("click", saveUpdateSource);
}

/** Initialise the header pill and, when enabled, silently check the source. */
export async function initUpdate() {
  const info = await loadSystemInfo();
  if (!info) return;
  const enabled =
    info.update_auto_check !== false &&
    (info.update_base_url || "").trim() &&
    state.auth && state.auth.authenticated !== false;
  if (enabled) checkForUpdate({ silent: true });
}
