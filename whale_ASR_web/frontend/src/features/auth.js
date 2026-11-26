import { $ } from "../core/dom.js";
import { api, setAuthHooks, toast } from "../core/api.js";
import { t } from "../core/i18n.js";
import { state } from "../core/state.js";

const handlers = {
  onReady: () => {},
  onLogout: () => {},
};

export function initAuth(next) {
  Object.assign(handlers, next || {});
}

export async function readAuthStatus() {
  const res = await fetch("/api/auth/status", { credentials: "same-origin", cache: "no-store" });
  return res.json();
}

export function authPolicyText() {
  // The server returns a fixed Chinese policy string; use the active locale.
  return t("auth.policyDefault");
}

export function showAuth(mode, message) {
  state.authMode = mode || "login";
  state.auth = Object.assign({}, state.auth || {}, { authenticated: false });
  clearInterval(state.statsTimer);
  state.statsTimer = null;
  const gate = $("#authGate");
  if (gate) gate.hidden = false;
  if ($("#appWrap")) $("#appWrap").hidden = true;
  if ($("#authError")) { $("#authError").hidden = true; $("#authError").textContent = ""; }

  const userField = $("#authUserField");
  const currentField = $("#authCurrentField");
  const confirmField = $("#authConfirmField");
  const title = $("#authTitle");
  const hint = $("#authHint");
  const policy = $("#authPolicy");
  const submit = $("#authSubmit");
  if (!userField) return;

  userField.hidden = mode === "change";
  currentField.hidden = mode !== "change";
  confirmField.hidden = mode === "login";
  // Inline display is a fallback for cached old CSS.
  userField.style.display = mode === "change" ? "none" : "flex";
  currentField.style.display = mode === "change" ? "flex" : "none";
  confirmField.style.display = mode === "login" ? "none" : "flex";
  $("#btnForgotPassword").style.display = mode === "login" ? "inline-block" : "none";
  const sub = $("#authSub");
  if (sub) {
    sub.textContent = mode === "setup"
      ? t("auth.subtitleSetup")
      : mode === "change"
        ? t("auth.subtitleChange")
        : (state.auth && state.auth.initialized)
          ? t("auth.subtitleInitialized")
          : t("auth.subtitleDefault");
  }
  const passLabel = $("#authPasswordField label");
  if (passLabel) passLabel.textContent = mode === "login" ? t("auth.password") : t("auth.passwordLabelNew");
  $("#authPassword").autocomplete = mode === "login" ? "current-password" : "new-password";
  $("#authPassword").name = mode === "login" ? "password" : "new-password";
  $("#authConfirm").name = mode === "login" ? "confirm-password" : "new-password";
  $("#authCurrent").value = "";
  $("#authPassword").value = "";
  $("#authConfirm").value = "";
  $("#btnForgotPassword").hidden = mode !== "login";
  $("#forgotBox").hidden = true;

  if (mode === "setup") {
    title.textContent = t("auth.titleSetup");
    hint.textContent = t("auth.hintSetup");
    policy.textContent = authPolicyText();
    submit.textContent = t("auth.createSubmit");
    $("#authUsername").value = (state.auth && state.auth.username) || "admin";
    $("#authUsername").disabled = false;
    $("#authUsername").readOnly = false;
  } else if (mode === "change") {
    title.textContent = t("auth.titleChange");
    hint.textContent = t("auth.hintChange");
    policy.textContent = authPolicyText();
    submit.textContent = t("auth.changeSubmit");
    $("#authUsername").value = (state.auth && state.auth.username) || "admin";
    $("#authUsername").disabled = false;
    $("#authUsername").readOnly = false;
  } else {
    title.textContent = t("auth.titleLogin");
    hint.textContent = message || t("auth.hintLoginDefault");
    policy.textContent = "";
    submit.textContent = t("auth.login");
    $("#authUsername").value = (state.auth && state.auth.username) || "admin";
    $("#authUsername").disabled = false;
    // Only the existing account may log in once initialized.
    $("#authUsername").readOnly = !!(state.auth && state.auth.initialized);
  }
  if (message && mode !== "login") hint.textContent = message;
  setTimeout(() => {
    const field = mode === "login" ? $("#authUsername") : $("#authPassword");
    if (field) field.focus();
  }, 30);
}

/** Translate the visible auth screen in place without clearing form values. */
export function refreshAuthLanguage() {
  const gate = $("#authGate");
  if (!gate || gate.hidden || !state.auth) return;
  const mode = state.authMode || "login";
  const sub = $("#authSub");
  if (sub) {
    sub.textContent = mode === "setup"
      ? t("auth.subtitleSetup")
      : mode === "change"
        ? t("auth.subtitleChange")
        : (state.auth && state.auth.initialized)
          ? t("auth.subtitleInitialized")
          : t("auth.subtitleDefault");
  }
  const title = $("#authTitle");
  const hint = $("#authHint");
  const policy = $("#authPolicy");
  const submit = $("#authSubmit");
  const passLabel = $("#authPasswordField label");
  if (mode === "setup") {
    if (title) title.textContent = t("auth.titleSetup");
    if (hint) hint.textContent = t("auth.hintSetup");
    if (policy) policy.textContent = authPolicyText();
    if (submit) submit.textContent = t("auth.createSubmit");
  } else if (mode === "change") {
    if (title) title.textContent = t("auth.titleChange");
    if (hint) hint.textContent = t("auth.hintChange");
    if (policy) policy.textContent = authPolicyText();
    if (submit) submit.textContent = t("auth.changeSubmit");
  } else {
    if (title) title.textContent = t("auth.titleLogin");
    if (hint) hint.textContent = t("auth.hintLoginDefault");
    if (policy) policy.textContent = "";
    if (submit) submit.textContent = t("auth.login");
  }
  if (passLabel) passLabel.textContent = mode === "login" ? t("auth.password") : t("auth.passwordLabelNew");
}

function setAuthError(message) {
  const box = $("#authError");
  if (!box) return;
  box.hidden = !message;
  box.textContent = message || "";
}

export function downloadCredentials(username, password) {
  const lines = [
    t("auth.credentialsTitle"),
    t("auth.credentialsUrl", { url: location.origin || "http://127.0.0.1:12888" }),
    t("auth.credentialsUser", { username }),
    t("auth.credentialsPassword", { password }),
    t("auth.credentialsTime", { time: new Date().toLocaleString() }),
    "",
    t("auth.credentialsNote"),
    t("auth.credentialsReset"),
  ];
  const blob = new Blob([lines.join("\n") + "\n"], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = t("auth.credentialsFilename");
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function offerPasswordSave(username, password) {
  // Ask the browser's password manager to remember these credentials.
  // Requires a secure context; failures are harmless (e.g. plain LAN HTTP).
  try {
    if (window.PasswordCredential && navigator.credentials && navigator.credentials.store) {
      const credential = new PasswordCredential({ id: username, name: username, password });
      const result = navigator.credentials.store(credential);
      if (result && result.catch) result.catch(() => {});
    }
  } catch (err) {
    /* ignore unsupported browsers */
  }
}

export async function submitAuth(event) {
  event.preventDefault();
  const mode = state.authMode || "login";
  const typedUsername = $("#authUsername").value.trim() || "admin";
  const username = (mode === "login" && state.auth && state.auth.initialized && state.auth.username)
    ? state.auth.username
    : typedUsername;
  const password = $("#authPassword").value;
  const confirm = $("#authConfirm").value;
  const current = $("#authCurrent").value;
  setAuthError("");
  if (!password) { setAuthError(t("auth.errPasswordRequired")); return; }
  if (mode !== "login" && password !== confirm) { setAuthError(t("auth.errMismatch")); return; }
  const button = $("#authSubmit");
  button.disabled = true;
  button.textContent = t("auth.processing");
  try {
    if (mode === "setup") {
      const data = await api("/api/auth/setup", { method: "POST", body: { username, password, confirm } });
      state.auth = Object.assign({}, state.auth || {}, {
        initialized: true, authenticated: true, username: data.username, must_change: false,
      });
      offerPasswordSave(data.username, password);
      downloadCredentials(data.username, password);
      toast(t("auth.toastSetup"), "ok");
      handlers.onReady();
    } else if (mode === "change") {
      const data = await api("/api/auth/password", {
        method: "POST",
        body: { current_password: current, new_password: password, confirm },
      });
      state.auth = Object.assign({}, state.auth || {}, {
        authenticated: true, username: data.username, must_change: false,
      });
      offerPasswordSave(data.username, password);
      downloadCredentials(data.username, password);
      toast(t("auth.toastChanged"), "ok");
      handlers.onReady();
    } else {
      const data = await api("/api/auth/login", { method: "POST", body: { username, password } });
      state.auth = Object.assign({}, state.auth || {}, {
        initialized: true, authenticated: true, username: data.username, must_change: !!data.must_change,
      });
      if (data.must_change) {
        showAuth("change", t("auth.mustChangeFirst"));
        $("#authCurrent").value = password;
        $("#authPassword").focus();
      } else {
        offerPasswordSave(data.username, password);
        handlers.onReady();
      }
    }
  } catch (err) {
    setAuthError((err.message || String(err)) + (err.hint ? "\n" + err.hint : ""));
  } finally {
    button.disabled = false;
    button.textContent = mode === "setup" ? t("auth.createSubmit")
      : mode === "change" ? t("auth.changeSubmit") : t("auth.login");
  }
}

export async function logout() {
  try { handlers.onLogout(); } catch (err) { /* ignore */ }
  try { await api("/api/auth/logout", { method: "POST" }); } catch (err) { /* ignore */ }
  localStorage.removeItem("asr_admin_token");
  state.auth = null;
  location.reload();
}

export async function bootAuth() {
  try {
    const status = await readAuthStatus();
    state.auth = status;
    if (!status.auth_enabled || !status.initialized) {
      if (!status.auth_enabled) handlers.onReady();
      else showAuth("setup");
    } else if (!status.authenticated) {
      showAuth("login");
    } else if (status.must_change) {
      showAuth("change", t("auth.hintMustChange"));
    } else {
      handlers.onReady();
    }
  } catch (err) {
    showAuth("login", t("auth.connFailed", { message: err.message || String(err) }));
  }
}

setAuthHooks({
  onUnauthorized: (message) => showAuth("login", message || t("auth.sessionExpired")),
  onPasswordChangeRequired: (message) => showAuth("change", message || t("auth.passwordChangeRequired")),
});
