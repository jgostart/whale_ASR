import { $, esc } from "../core/dom.js";
import { api, showError, toast } from "../core/api.js";
import { fmtSize } from "../core/format.js";
import { t } from "../core/i18n.js";
import { state } from "../core/state.js";

function pill(el, text, kind) {
  if (!el) return;
  el.textContent = text;
  el.className = "pill " + (kind || "");
}

function pathRow(label, info, hint) {
  info = info || {};
  const ok = info.is_file;
  const badge = ok
    ? '<span class="badge done">' + esc(t("env.exists")) + '</span>'
    : '<span class="badge failed">' + esc(t("env.missing")) + '</span>';
  const detail = ok
    ? '<span class="mono">' + esc(info.path) + '</span><br><span style="color:var(--muted);font-size:11.5px">' + esc(info.size_human) + "</span>"
    : '<span class="mono">' + esc(info.path || t("env.notConfigured")) + '</span><br><span style="color:var(--err);font-size:11.5px">' +
      esc(info.error || t("env.missingHint", { hint })) + "</span>";
  return '<div class="k">' + label + '</div><div class="v">' + badge + " " + detail + "</div>";
}

export async function loadEnv() {
  try {
    const env = await api("/api/env");
    state.env = env;
    renderEnv(env);
  } catch (err) {
    toast(t("env.toastEnvFailed", { message: err.message }), "err");
  }
}

function renderEnv(env) {
  const ff = env.ffmpeg || {};
  const cpu = env.cpu || {};
  const sys = env.system || {};
  const paths = env.paths || {};
  const storage = env.storage || {};
  const backend = env.backend || {};
  const accel = env.acceleration || {};
  const nvidia = accel.nvidia || {};
  const vulkan = accel.vulkan || {};

  pill($("#pillFfmpeg"), ff.found ? t("env.ffmpegPillOk") : t("env.ffmpegPillMissing"), ff.found ? "ok" : "warn");
  const modelOk = paths.model && paths.model.is_file;
  const llamaOk = paths.llama && paths.llama.is_file;
  pill($("#pillModel"), modelOk && llamaOk ? t("env.modelReady") : t("env.modelMissing"), modelOk && llamaOk ? "ok" : "err");
  const backendId = backend.backend || "cpu";
  pill($("#pillBackend"), t("env.backendPill", { backend: backendId.toUpperCase() }), backendId === "cpu" ? "warn" : "ok");
  const st = env.settings || state.settings || {};
  pill($("#pillQueue"), t("env.queuePill", {
    concurrency: st.infer_concurrency || 1,
    split: st.autosplit_enabled ? st.autosplit_threshold_min + "min" : t("env.splitOff"),
  }));

  const warnings = env.warnings || [];
  $("#envWarnings").innerHTML = warnings.length
    ? warnings.map((w) => "<div>• " + esc(w) + "</div>").join("")
    : "<div>" + esc(t("env.noProblems")) + "</div>";
  $("#envWarnings").className = warnings.length ? "notice warn" : "notice ok";

  $("#ffBadge").textContent = ff.found ? t("env.ready") : t("env.notInstalled");
  $("#ffBadge").className = "badge " + (ff.found ? "done" : "failed");
  const rows = [];
  rows.push([t("env.ffmpegStatus"), ff.found
    ? '<span class="badge done">' + esc(t("env.available")) + "</span>"
    : '<span class="badge failed">' + esc(t("env.notDetected")) + "</span>"]);
  rows.push([t("env.ffmpegPath"), ff.found ? '<span class="mono">' + esc(ff.path) + "</span>" : "-"]);
  rows.push([t("env.ffmpegVersion"), ff.found ? esc(ff.version) : "-"]);
  rows.push([t("env.ffmpegSource"), ff.found ? esc(ff.source) : "-"]);
  if (ff.ffprobe && ff.ffprobe.found) rows.push([t("env.ffmpegProbe"), '<span class="mono">' + esc(ff.ffprobe.path) + "</span>"]);
  $("#ffKv").innerHTML = rows.map(([k, v]) => '<div class="k">' + k + '</div><div class="v">' + v + "</div>").join("");

  const impact = ff.impact || {};
  const impactLines = [];
  impactLines.push("<b>" + esc(impact.title || "") + "</b>");
  if (impact.works && impact.works.length) {
    impactLines.push(t("env.impactWorks", { items: impact.works.map(esc).join(", ") }));
  }
  if (impact.unavailable && impact.unavailable.length) {
    impactLines.push(t("env.impactUnavailable", { items: impact.unavailable.map(esc).join(", ") }));
  }
  if (impact.notes && impact.notes.length) {
    impactLines.push("<ul>" + impact.notes.map((n) => "<li>" + esc(n) + "</li>").join("") + "</ul>");
  }
  $("#ffImpact").innerHTML = impactLines.join("<br>");
  $("#ffImpact").className = "notice " + (ff.found ? "ok" : "warn");

  const install = env.install || {};
  $("#btnApt").disabled = !install.apt;
  $("#btnDownload").disabled = !install.download;
  $("#btnPip").disabled = !install.pip;
  $("#btnApt").title = install.apt_root ? "" : (install.hint || t("env.aptRoot"));
  $("#btnDownload").title = install.download_url
    ? t("env.downloadUrl", { url: install.download_url })
    : (install.hint || "");

  const available = backend.available || {};
  const hardware = backend.hardware || {};
  const cooldowns = backend.cooldowns || {};
  const cpuAvx2 = cpu.avx2 === true ? t("env.cpuAvx2Supported")
    : cpu.avx2 === false ? t("env.cpuAvx2Unsupported") : t("env.cpuAvx2Unknown");
  const nvDevice = (nvidia.devices || [])[0] || null;
  const vkDevice = (vulkan.devices || []).find((d) => d.software !== "yes") || null;

  const statusBadge = (id) => {
    if (cooldowns[id]) {
      return '<span class="badge queued">' + esc(t("env.cooldown", { seconds: cooldowns[id] })) + "</span>";
    }
    if (available[id]) return '<span class="badge done">' + esc(t("env.available")) + "</span>";
    if (!hardware[id]) return '<span class="badge neutral">' + esc(t("env.hardwareMissing")) + "</span>";
    return '<span class="badge failed">' + esc(t("env.binaryMissing")) + "</span>";
  };
  const driverLabel = (device) => device
    ? device.name + (device.driver ? " / " + t("env.driver", { driver: device.driver }) : "")
    : "";

  $("#backendBadge").textContent = backendId.toUpperCase();
  $("#backendBadge").className = "badge " + (backendId === "cpu" ? "warn" : "done");
  $("#backendKv").innerHTML = [
    [t("env.currentBackend"), "<b>" + esc(backendId.toUpperCase()) + "</b> " +
      esc(t("env.requested")) + ": <b>" + esc(backend.requested || "auto") + "</b>"],
    [t("env.cpuGeneric"), statusBadge("cpu") + " AVX2: " + esc(cpuAvx2) +
      '<br><span class="mono">' + esc((paths.llama && paths.llama.path) || "") + "</span>"],
    [t("env.cpuAvx2"), statusBadge("avx2") + " " +
      (cpu.avx2 === true ? t("env.cpuSupportsAvx2") : t("env.cpuNoAvx2")) +
      '<br><span class="mono">' + esc((paths.avx2 && paths.avx2.path) || "") + "</span>"],
    [t("env.cuda"), statusBadge("cuda") + " " +
      esc(nvDevice ? driverLabel(nvDevice) : (nvidia.note || t("env.notDetected"))) +
      '<br><span class="mono">' + esc((paths.cuda && paths.cuda.path) || "") + "</span>"],
    [t("env.vulkan"), statusBadge("vulkan") + " " +
      esc(vkDevice ? driverLabel(vkDevice) : (vulkan.note || t("env.notDetected"))) +
      '<br><span class="mono">' + esc((paths.vulkan && paths.vulkan.path) || "") + "</span>"],
  ].map(([k, v]) => '<div class="k">' + k + '</div><div class="v">' + v + "</div>").join("");

  const backendNotes = [];
  if (backendId === "cpu") {
    backendNotes.push(accel.gpu_available ? t("env.noteCpuGpu") : t("env.noteCpuNoGpu"));
    if (cpu.avx2 === true) backendNotes.push(t("env.noteAvx2"));
  } else if (backendId === "avx2") {
    backendNotes.push(t("env.noteUsingAvx2"));
  } else {
    backendNotes.push(t("env.noteFallback"));
  }
  (backend.warnings || []).forEach((w) => { if (!backendNotes.includes(w)) backendNotes.push(w); });
  $("#backendNotice").innerHTML = backendNotes.map((w) => "• " + esc(w)).join("<br>");
  $("#backendNotice").className = "notice " + (backendId === "cpu" ? "warn" : "ok");

  $("#runtimeKv").innerHTML = [
    pathRow(t("env.runtimeCpu"), paths.llama, "llama-funasr-sensevoice"),
    pathRow(t("env.runtimeAvx2"), paths.avx2, "AVX2 llama-funasr-sensevoice"),
    pathRow(t("env.runtimeCuda"), paths.cuda, "CUDA llama-funasr-sensevoice"),
    pathRow(t("env.runtimeVulkan"), paths.vulkan, "Vulkan llama-funasr-sensevoice"),
    pathRow(t("env.runtimeModel"), paths.model, t("env.runtimeModelHint")),
    pathRow(t("env.runtimeVad"), paths.vad, t("env.runtimeVadHint")),
    '<div class="k">' + esc(t("env.outputDir")) + '</div><div class="v mono">' + esc((paths.data_dir && paths.data_dir.path) || "") + "</div>",
    '<div class="k">' + esc(t("env.sqlite")) + '</div><div class="v mono">' + esc((paths.db && paths.db.path) || "") + "</div>",
  ].join("");

  const avx2 = cpu.avx2 === true ? t("env.cpuAvx2Supported")
    : cpu.avx2 === false ? t("env.cpuAvx2Unsupported") : t("env.cpuAvx2Unknown");
  $("#sysKv").innerHTML = [
    [t("env.system"), sys.system + " " + (sys.release || "")],
    [t("env.arch"), cpu.arch || sys.machine || "-"],
    [t("env.cores"), String(cpu.cores || "-")],
    [t("env.avx2"), avx2],
    [t("env.python"), sys.python || "-"],
    [t("env.runtime"), sys.docker ? t("env.docker") : t("env.host")],
    [t("env.hostname"), sys.hostname || "-"],
  ].map(([k, v]) => '<div class="k">' + k + '</div><div class="v">' + esc(v) + "</div>").join("");

  const disk = storage.disk || {};
  $("#storageEnvKv").innerHTML = [
    [t("env.dir"), '<span class="mono">' + esc(storage.root || "") + "</span>"],
    [t("env.used"), esc(storage.total_human || "0 B") + " (" +
      t("env.filesCount", { count: storage.file_count || 0 }) + ")"],
    [t("env.diskFree"), esc(disk.free_human || "-") + " / " + esc(disk.total_human || "-")],
    [t("env.limit"), st.max_storage_mb ? fmtSize(st.max_storage_mb * 1024 * 1024) : t("env.unlimited")],
  ].map(([k, v]) => '<div class="k">' + k + '</div><div class="v">' + v + "</div>").join("");

  $("#ffCustomPath").placeholder = ff.found ? ff.path : t("env.customPathPlaceholder");

  const banner = $("#ffmpegBanner");
  if (ff.found) {
    banner.hidden = true;
    banner.innerHTML = "";
  } else {
    banner.hidden = false;
    banner.innerHTML = t("env.ffmpegMissingBanner");
  }
}

export async function installFfmpeg(method) {
  const labels = {
    apt: t("env.installLabelApt"),
    pip: t("env.installLabelPip"),
    download: t("env.installLabelDownload"),
  };
  const label = labels[method] || method;
  if (!confirm(t("env.installConfirm", { label }))) return;
  const log = $("#installLog");
  log.hidden = false;
  log.textContent = method === "download" ? t("env.installDownloading") : t("env.installInstalling");
  ["#btnApt", "#btnPip", "#btnDownload"].forEach((id) => { const el = $(id); if (el) el.disabled = true; });
  try {
    const data = await api("/api/ffmpeg/install", { method: "POST", body: { method } });
    log.textContent = (data.log || t("env.installNoOutput")) + "\n\n" +
      t("env.installDone", { result: data.ok ? t("env.installSuccess") : t("env.installFail") });
    if (data.ffmpeg && data.ffmpeg.found) toast(t("env.toastFfmpegReady", { path: data.ffmpeg.path }), "ok");
    else toast(t("env.installNoDetect"), "err");
    await loadEnv();
  } catch (err) {
    log.textContent = (err.message || String(err)) + (err.hint ? "\n" + err.hint : "");
    toast(t("env.installFailed", { message: err.message }), "err");
  } finally {
    ["#btnApt", "#btnPip", "#btnDownload"].forEach((id) => { const el = $(id); if (el) el.disabled = false; });
    await loadEnv().catch(() => {});
  }
}

export async function setFfmpegPath() {
  const path = $("#ffCustomPath").value.trim();
  try {
    const data = await api("/api/ffmpeg/path", { method: "POST", body: { path } });
    if (data.ffmpeg && data.ffmpeg.found) {
      toast(t("env.toastPathSaved", { version: data.ffmpeg.version }), "ok");
    } else {
      toast(t("env.toastPathNo"), "err");
    }
    await loadEnv();
  } catch (err) {
    showError(err);
    toast(t("env.toastPathFailed", { message: err.message }), "err");
  }
}

export async function resetBackend() {
  try {
    await api("/api/backend/reset", { method: "POST" });
    toast(t("env.toastBackendReset"), "ok");
    await loadEnv();
  } catch (err) {
    showError(err);
  }
}
