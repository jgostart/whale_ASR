import { $ } from "../core/dom.js";
import { api, toast } from "../core/api.js";
import { t } from "../core/i18n.js";
import { skillTokenId } from "./tokens.js";

function skillBaseUrl() {
  const value = $("#skillBaseUrl").value.trim();
  return (value || "http://127.0.0.1:12888").replace(/\/+$/, "");
}

function skillTokenParams(params) {
  const tokenId = skillTokenId();
  const manual = $("#skillToken").value.trim();
  if (!tokenId && !manual) {
    toast(t("skill.mustSelect"), "err");
    return false;
  }
  // Prefer the token id: the raw secret never needs to appear in the URL.
  // A pasted token explicitly overrides the dropdown selection.
  if (manual) params.set("token", manual);
  else params.set("token_id", tokenId);
  return true;
}

export function downloadSkill() {
  const params = new URLSearchParams({
    base_url: skillBaseUrl(),
    timeout: String(Number($("#skillTimeout").value || 1800)),
  });
  if (!skillTokenParams(params)) return;
  window.location.href = "/api/skill.zip?" + params.toString();
  toast(t("skill.downloadStarted"), "ok");
}

export async function previewSkill() {
  const box = $("#skillPreview");
  box.hidden = false;
  box.textContent = t("skill.loading");
  try {
    const params = new URLSearchParams({ base_url: skillBaseUrl() });
    const tokenId = skillTokenId();
    const manual = $("#skillToken").value.trim();
    if (manual) params.set("token", manual);
    else if (tokenId) params.set("token_id", tokenId);
    const text = await api("/api/skill/preview?" + params.toString());
    box.textContent = text;
  } catch (err) {
    box.textContent = err.message || String(err);
  }
}
