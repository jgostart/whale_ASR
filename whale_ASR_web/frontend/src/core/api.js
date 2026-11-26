import { $ } from "./dom.js";
import { t } from "./i18n.js";

export function adminToken() {
  return localStorage.getItem("asr_admin_token") || "";
}

export function toast(message, kind) {
  const box = $("#toast");
  if (!box) return;
  box.textContent = message;
  box.className = "show " + (kind || "");
  clearTimeout(box._timer);
  box._timer = setTimeout(() => { box.className = ""; }, 3200);
}

export function toError(status, data) {
  const detail = data && typeof data === "object" && "detail" in data ? data.detail : data;
  if (detail && typeof detail === "object") {
    const err = new Error(detail.message || detail.msg || ("HTTP " + status));
    err.status = status;
    err.code = detail.code || "";
    err.hint = detail.hint || "";
    return err;
  }
  const err = new Error(typeof detail === "string" ? detail : ("HTTP " + status));
  err.status = status;
  err.code = "";
  err.hint = "";
  return err;
}

// Auth hooks are injected by features/auth.js to avoid a circular import.
const hooks = {
  onUnauthorized: () => {},
  onPasswordChangeRequired: () => {},
};

export function setAuthHooks(next) {
  Object.assign(hooks, next || {});
}

export async function api(path, options) {
  const opts = Object.assign({}, options || {});
  const headers = Object.assign({}, opts.headers || {});
  const token = adminToken();
  if (token) headers["X-Admin-Token"] = token;
  let body = opts.body;
  if (body && !(body instanceof FormData) && typeof body !== "string") {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const res = await fetch(path, Object.assign({}, opts, {
    headers, body, credentials: "same-origin",
  }));
  const type = res.headers.get("content-type") || "";
  const data = type.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    const err = toError(res.status, data);
    if (err.status === 401 && err.code !== "bad_credentials") {
      hooks.onUnauthorized(t("api.loginExpired"));
    }
    if (err.status === 403 && err.code === "password_change_required") {
      hooks.onPasswordChangeRequired(t("api.passwordChangeRequired"));
    }
    throw err;
  }
  return data;
}

export function showError(err, target) {
  const box = target || $("#errBox");
  if (!box) { toast(err.message || String(err), "err"); return; }
  box.textContent = (err.message || String(err)) + (err.hint ? "\n\n" + err.hint : "");
  box.className = "notice err";
  const codes = ["ffmpeg_required", "unsupported_format", "ffmpeg_failed", "illegal_instruction"];
  const actions = $("#errActions");
  if (actions && codes.includes(err.code)) actions.hidden = false;
  if (err.status === 401) {
    toast(t("api.pleaseLogin"), "err");
    hooks.onUnauthorized(t("api.pleaseEnter"));
  }
}
