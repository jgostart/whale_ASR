import { $, esc } from "../core/dom.js";
import { api, showError, toast } from "../core/api.js";
import { fmtTime } from "../core/format.js";
import { t } from "../core/i18n.js";
import { state } from "../core/state.js";

export function maskToken(token) {
  const value = String(token || "");
  if (!value) return "";
  if (value.length <= 6) return "…";
  if (value.length <= 16) return value.slice(0, 4) + "…" + value.slice(-2);
  return value.slice(0, 10) + "…" + value.slice(-6);
}

export async function copyText(value) {
  try {
    await navigator.clipboard.writeText(value);
    toast(t("tokens.copied"), "ok");
  } catch (err) {
    window.prompt(t("tokens.copyPrompt"), value);
  }
}

export async function loadTokens() {
  if (!state.auth || state.auth.authenticated === false) return;
  try {
    const data = await api("/api/tokens");
    state.tokens = data.tokens || [];
    renderTokens();
    renderSkillTokens();
  } catch (err) {
    const box = $("#tokenList");
    if (box) box.innerHTML = '<div class="empty">' +
      esc(t("tokens.loadFailed", { message: err.message || String(err) })) + "</div>";
  }
}

function renderTokens() {
  const box = $("#tokenList");
  if (!box) return;
  $("#tokenCount").textContent = t("tokens.count", { count: state.tokens.length });
  if (!state.tokens.length) {
    box.innerHTML = '<div class="empty">' + esc(t("tokens.empty")) + "</div>";
    return;
  }
  const rows = state.tokens.map((token) => {
    const status = token.active
      ? '<span class="badge done">' + esc(t("tokens.active")) + "</span>"
      : '<span class="badge neutral">' + esc(t("tokens.revoked")) + "</span>";
    const expired = token.expires_at ? t("tokens.expiresAt", { time: fmtTime(token.expires_at) }) : "";
    const actions = [];
    if (state.tokenSecrets[token.id]) {
      actions.push('<button class="ghost small" data-copy-token="' + esc(token.id) + '">' + esc(t("tokens.copy")) + "</button>");
    }
    if (token.active) {
      actions.push('<button class="warn small" data-revoke-token="' + esc(token.id) + '">' + esc(t("tokens.revoke")) + "</button>");
    }
    actions.push('<button class="danger small" data-delete-token="' + esc(token.id) + '">' + esc(t("tokens.delete")) + "</button>");
    return (
      '<tr class="' + (token.active ? "" : "token-revoked") + '">' +
        '<td><b>' + esc(token.name) + '</b>' + (token.note ? '<div class="help">' + esc(token.note) + '</div>' : "") + '</td>' +
        '<td><div class="token-value"><code>' + esc(token.token_masked || maskToken(token.token || "")) + '</code></div></td>' +
        '<td>' + status + '</td>' +
        '<td class="right" style="color:var(--muted)">' + esc(fmtTime(token.created_at)) +
          (token.last_used_at ? '<br>' + esc(t("tokens.lastUsed", { time: fmtTime(token.last_used_at) })) : "") + expired + '</td>' +
        '<td><div class="history-actions">' + actions.join("") + '</div></td>' +
      "</tr>"
    );
  }).join("");
  box.innerHTML =
    "<table><tr><th>" + esc(t("tokens.tableName")) + "</th><th>" + esc(t("tokens.tableToken")) +
    "</th><th>" + esc(t("tokens.tableStatus")) + "</th><th class='right'>" + esc(t("tokens.tableTime")) +
    "</th><th></th></tr>" + rows + "</table>";
}

export async function createToken() {
  const name = $("#tokenName").value.trim();
  if (!name) { toast(t("tokens.nameRequired"), "err"); return; }
  try {
    const data = await api("/api/tokens", {
      method: "POST",
      body: {
        name,
        note: $("#tokenNote").value.trim(),
        expires_days: Number($("#tokenExpires").value || 0),
      },
    });
    const full = data.token.token;
    state.tokenSecrets[data.token.id] = full;
    state.skillTokenId = data.token.id;
    const box = $("#newTokenBox");
    box.hidden = false;
    box.innerHTML = esc(t("tokens.newOnce")) + "<br><span class='mono'>" + esc(full) +
      "</span><br><button class='ghost small' id='btnCopyNewToken'>" + esc(t("tokens.copyNew")) + "</button>";
    $("#btnCopyNewToken").addEventListener("click", () => copyText(full));
    $("#tokenName").value = "";
    $("#tokenNote").value = "";
    await loadTokens();
    toast(t("tokens.created"), "ok");
  } catch (err) {
    showError(err);
  }
}

export async function revokeToken(id) {
  if (!confirm(t("tokens.confirmRevoke"))) return;
  try {
    await api("/api/tokens/" + encodeURIComponent(id) + "/revoke", { method: "POST" });
    toast(t("tokens.revokedToast"), "ok");
    await loadTokens();
  } catch (err) { showError(err); }
}

export async function deleteToken(id) {
  if (!confirm(t("tokens.confirmDelete"))) return;
  try {
    await api("/api/tokens/" + encodeURIComponent(id), { method: "DELETE" });
    toast(t("tokens.deletedToast"), "ok");
    await loadTokens();
  } catch (err) { showError(err); }
}

export function renderSkillTokens() {
  const select = $("#skillTokenSelect");
  if (!select) return;
  const search = ($("#skillTokenSearch") && $("#skillTokenSearch").value || "").trim().toLowerCase();
  const current = state.skillTokenId || select.value || "";
  const active = state.tokens.filter((token) => token.active);
  const filtered = search
    ? active.filter((token) =>
        (token.name + " " + (token.note || "") + " " + token.id).toLowerCase().includes(search))
    : active;
  const options = [];
  if (!filtered.length) {
    options.push('<option value="">' + esc(t("tokens.selectToken")) + "</option>");
  }
  filtered.forEach((token) => {
    options.push('<option value="' + esc(token.id) + '">' + esc(token.name) +
      " · " + esc(token.token_masked || maskToken(token.token || "")) + "</option>");
  });
  select.innerHTML = options.join("");
  select.disabled = !filtered.length;
  const next = filtered.some((token) => token.id === current)
    ? current
    : (filtered[0] ? filtered[0].id : "");
  if (next) {
    select.value = next;
    state.skillTokenId = next;
  } else {
    state.skillTokenId = "";
  }
}

export function skillTokenId() {
  const select = $("#skillTokenSelect");
  return (select && select.value) || state.skillTokenId || "";
}
