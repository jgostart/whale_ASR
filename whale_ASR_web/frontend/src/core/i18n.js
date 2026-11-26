// Lightweight i18n for the WhaleASR web UI.
// Locale packs live in src/locales/<code>.js and are loaded on demand.

export const SUPPORTED_LANGS = ["zh", "yue", "en", "ja", "ko"];

const STORAGE_KEY = "whaleasr_lang";

const LOADERS = {
  zh: () => import("../locales/zh.js"),
  yue: () => import("../locales/yue.js"),
  en: () => import("../locales/en.js"),
  ja: () => import("../locales/ja.js"),
  ko: () => import("../locales/ko.js"),
};

const HTML_LANG = {
  zh: "zh-CN",
  yue: "zh-HK",
  en: "en",
  ja: "ja",
  ko: "ko",
};

const listeners = new Set();
let messages = {};
let current = "zh";

function normalizeLang(value) {
  const raw = String(value || "").trim().toLowerCase();
  if (!raw) return "";
  if (SUPPORTED_LANGS.includes(raw)) return raw;
  if (raw.startsWith("zh-hk") || raw.startsWith("zh-mo") || raw.includes("yue")) return "yue";
  if (raw.startsWith("zh")) return "zh";
  if (raw.startsWith("en")) return "en";
  if (raw.startsWith("ja")) return "ja";
  if (raw.startsWith("ko")) return "ko";
  return "";
}

/** Pick a default language from the browser, with zh-HK / zh-MO mapped to Cantonese. */
export function detectLanguage() {
  const candidates = (navigator.languages && navigator.languages.length)
    ? navigator.languages
    : [navigator.language || ""];
  for (const candidate of candidates) {
    const lang = normalizeLang(candidate);
    if (lang) return lang;
  }
  return "zh";
}

export function getStoredLanguage() {
  try {
    return normalizeLang(localStorage.getItem(STORAGE_KEY));
  } catch (err) {
    return "";
  }
}

export function storeLanguage(lang) {
  try {
    if (normalizeLang(lang)) localStorage.setItem(STORAGE_KEY, normalizeLang(lang));
  } catch (err) {
    /* localStorage may be disabled */
  }
}

export function getLanguage() {
  return current;
}

export function t(key, vars) {
  let text = messages[key];
  if (text == null) text = key;
  if (vars) {
    text = String(text).replace(/\{(\w+)\}/g, (match, name) => (
      Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : match
    ));
  }
  return text;
}

// The backend records stages as Chinese text. Translate the stable ones on the
// client so a non-Chinese UI does not mix languages in progress rows.
const STAGE_KEYS = {
  "排队中": "progress.status.queued",
  "准备": "stage.preparing",
  "提取视频音轨": "stage.extractVideo",
  "音频已提取": "stage.audioExtracted",
  "转换为 16k wav": "stage.convert16k",
  "准备输入": "stage.prepareInput",
  "转换为 wav（切分准备）": "stage.convertWavSplit",
  "切分音频": "stage.splitting",
  "写结果": "stage.writing",
  "完成": "stage.done",
  "已完成": "stage.done",
  "已停止": "stage.stopped",
  "失败": "stage.failed",
  "恢复排队（服务重启）": "stage.resumeRestart",
  "正在停止": "stage.stopping",
  "重新排队": "stage.requeue",
  "转写中": "stage.transcribing",
  "转写完成": "stage.done",
  "处理完成": "stage.done",
  "使用断点结果": "stage.useCheckpoint",
};

export function translateStage(stage) {
  const text = String(stage == null ? "" : stage).trim();
  if (!text) return "";
  if (STAGE_KEYS[text]) return t(STAGE_KEYS[text]);
  let match = text.match(/^转写第\s*(\d+)\/(\d+)\s*段$/);
  if (match) return t("stage.transcribingChunk", { index: match[1], total: match[2] });
  match = text.match(/^跳过已完成第\s*(\d+)\/(\d+)\s*段$/);
  if (match) return t("stage.skipChunk", { index: match[1], total: match[2] });
  return text;
}

export function applyTranslations(root = document) {
  root.querySelectorAll("[data-i18n]").forEach((el) => {
    const value = t(el.dataset.i18n);
    if (el.tagName === "OPTION") el.textContent = value;
    else el.textContent = value;
  });
  root.querySelectorAll("[data-i18n-html]").forEach((el) => {
    el.innerHTML = t(el.dataset.i18nHtml);
  });
  root.querySelectorAll("[data-i18n-title]").forEach((el) => {
    el.title = t(el.dataset.i18nTitle);
  });
  root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    el.placeholder = t(el.dataset.i18nPlaceholder);
  });
  root.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    el.setAttribute("aria-label", t(el.dataset.i18nAria));
  });
  const titleEl = document.querySelector("title[data-i18n]");
  if (titleEl) document.title = t(titleEl.dataset.i18n);
}

export function onLanguageChange(callback) {
  listeners.add(callback);
  return () => listeners.delete(callback);
}

export async function setLanguage(lang, options = {}) {
  const next = normalizeLang(lang) || "zh";
  const loader = LOADERS[next] || LOADERS.zh;
  const module = await loader();
  messages = (module && module.default) || {};
  current = next;
  document.documentElement.lang = HTML_LANG[next] || next;
  applyTranslations();
  syncLanguageControls();
  if (options.persist !== false) storeLanguage(next);
  listeners.forEach((callback) => {
    try { callback(next); } catch (err) { /* keep other listeners alive */ }
  });
  return next;
}

export function syncLanguageControls() {
  document.querySelectorAll("[data-lang-select]").forEach((el) => {
    el.value = current;
  });
}

export async function initI18n(preferred) {
  const lang = normalizeLang(preferred) || getStoredLanguage() || detectLanguage();
  return setLanguage(lang, { persist: false });
}
