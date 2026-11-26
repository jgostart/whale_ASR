import { $, esc } from "../core/dom.js";
import { fmtClock, fmtElapsed, fmtHms, fmtSize, parseSrt, segmentsToCues } from "../core/format.js";
import { icon } from "../core/icons.js";
import { toast } from "../core/api.js";
import { t } from "../core/i18n.js";

const SPEEDS = [1, 1.25, 1.5, 2, 0.75];
const RICH_DOWNLOAD_KEY = "whaleasr_rich_download";

function storedRichDownload() {
  try {
    return localStorage.getItem(RICH_DOWNLOAD_KEY) === "1";
  } catch (err) {
    return false;
  }
}

function storeRichDownload(value) {
  try { localStorage.setItem(RICH_DOWNLOAD_KEY, value ? "1" : "0"); } catch (err) { /* ignore */ }
}

// Only one transcript plays at a time, even with many expanded rows.
const playingViews = new Set();

function pauseOthers(view) {
  playingViews.forEach((other) => {
    if (other !== view) other.pause();
  });
}

function richExportUrl(taskId, fmt, rich) {
  if (!taskId) return "";
  return "/api/tasks/" + encodeURIComponent(taskId) + "/export/" + fmt + "?rich=" + (rich ? "1" : "0");
}

function downloadLinks(dl, rich, taskId) {
  const items = [];
  const add = (href, label, cls, kind) => {
    if (!href) return;
    items.push(`<a class="${cls || ""}" href="${esc(href)}"${kind ? ' data-dl-kind="' + kind + '"' : ""} download>${esc(label)}</a>`);
  };
  // Plain downloads keep using the original files; the export endpoint is only
  // needed when tags have to be written back into SRT/TXT.
  const srt = (rich && richExportUrl(taskId, "srt", true)) || dl.srt;
  const txt = (rich && richExportUrl(taskId, "txt", true)) || dl.txt;
  add(dl.srt ? srt : "", t("transcript.downloadSrt"), "alt", "srt");
  add(dl.txt ? txt : "", t("transcript.downloadTxt"), "", "txt");
  add(dl.json, t("transcript.downloadJson"));
  add(dl.audio, t("transcript.downloadSource"), "ghost");
  add(dl.extracted_audio, t("transcript.downloadExtracted"), "ghost");
  return items.join("");
}

function richBadge(cue) {
  const bits = [];
  const lang = String(cue.lang || "").toLowerCase();
  if (lang) bits.push(lang.toUpperCase());
  const emotion = String(cue.emotion || "").toUpperCase();
  if (emotion && emotion !== "EMO_UNKNOWN") bits.push(emotion);
  const event = String(cue.event || "");
  if (event && event.toLowerCase() !== "speech") bits.push(event);
  if (!bits.length) return "";
  return '<span class="tx-rich">' + esc(bits.join(" · ")) + "</span>";
}

function metaHtmlFor(data) {
  const input = data.input || {};
  const output = data.output || {};
  const items = [];
  if (data.message) items.push(esc(data.message));
  if (input.duration_sec) items.push(t("transcript.metaDuration", { value: esc(fmtHms(input.duration_sec)) }));
  if (output.backend) items.push(t("transcript.metaBackend", { value: esc(String(output.backend).toUpperCase()) }));
  if (output.chunks_total) {
    items.push(t("transcript.metaChunks", {
      done: output.chunks_done || 0, total: output.chunks_total,
    }));
  }
  if (output.rich_text) items.push(t("transcript.metaRich"));
  if (output.elapsed_sec != null) {
    items.push(t("transcript.metaElapsed", { value: esc(fmtElapsed(output.elapsed_sec)) }));
  }
  if (input.size_bytes) items.push(t("transcript.metaSize", { value: fmtSize(input.size_bytes) }));
  (data.warnings || []).forEach((w) => items.push('<span class="warn-text">' + esc(w) + "</span>"));
  if (data.error) items.push('<span style="color:var(--err)">' + esc(data.error) + "</span>");
  return items.join('<span class="dotsep"> · </span>');
}

export class TranscriptView {
  /**
   * @param {HTMLElement} container
   * @param {object} data task detail payload
   * @param {object} options { audioUrl, title, collapsible, startCollapsed, onPlayChange }
   */
  constructor(container, data, options = {}) {
    this.container = container;
    this.data = data || {};
    this.options = Object.assign({
      audioUrl: this.data.audio_url || "",
      title: (this.data.input && this.data.input.original_filename) || this.data.title || t("transcript.titleFallback"),
      collapsible: false,
      startCollapsed: false,
      onPlayChange: null,
      onCollapseChange: null,
    }, options || {});

    this.cues = segmentsToCues(this.data.segments);
    if (!this.cues.length && this.data.srt_text) this.cues = parseSrt(this.data.srt_text);
    this.activeIndex = -1;
    this.follow = true;
    this.collapsed = !!this.options.startCollapsed;
    this.speedIndex = 0;
    this.dragging = false;
    this.destroyed = false;
    this.tab = "lines";
    this.duration = Number((this.data.input && this.data.input.duration_sec) || 0);
    this.audioOnly = !!(this.data.input && this.data.input.output_mode === "audio");
    this.richDownload = storedRichDownload();

    this.render();
    this.bind();
    this.setTab(this.cues.length ? "lines" : "plain");
    this.syncActive(true);
    this.loadSource();
  }

  // ------------------------------------------------------------------ render
  render() {
    const audioOnly = this.audioOnly;
    const hasText = this.cues.length || this.data.text || this.data.srt_text;
    const meta = this.options.metaHtml || metaHtmlFor(this.data);
    const dl = this.data.download || {};
    const links = downloadLinks(dl, this.richDownload, this.data.task_id);
    const title = this.options.title;
    const richToggle = (dl.srt || dl.txt)
      ? `<label class="tx-rich-toggle${this.richDownload ? " on" : ""}" title="${esc(t("transcript.richDownloadTitle"))}">` +
          `<input type="checkbox" data-role="rich-download"${this.richDownload ? " checked" : ""} />` +
          `<span>${esc(t("transcript.richDownload"))}</span>` +
        "</label>"
      : "";

    const lineHtml = this.cues.map((cue, i) => (
      `<div class="tx-line" data-i="${i}" data-start="${cue.start}" title="${esc(t("transcript.clickSeek", { time: fmtClock(cue.start) }))}">` +
        `<span class="t">${esc(fmtClock(cue.start))}</span>` +
        `<span class="x">${richBadge(cue)}${esc(cue.text)}</span>` +
      "</div>"
    )).join("");

    const cueHtml = this.cues.map((cue, i) => (
      `<div class="tx-cue" data-i="${i}" data-start="${cue.start}" title="${esc(t("transcript.clickSeek", { time: fmtClock(cue.start) }))}">` +
        `<div class="tx-cue-head"><span class="tx-cue-index">${cue.index}</span>` +
          `<span class="tx-cue-time">${esc(cue.startText)} --&gt; ${esc(cue.endText)}</span>` +
          `${richBadge(cue)}</div>` +
        `<div class="tx-cue-text">${esc(cue.text)}</div>` +
      "</div>"
    )).join("");

    const rawSrt = this.data.srt_text || "";
    const srtPanelHtml = cueHtml
      ? `<div class="tx-srt">${cueHtml}</div>`
      : `<pre class="tx-plain">${esc(rawSrt || t("transcript.empty"))}</pre>`;

    const playerHtml = this.options.audioUrl
      ? `<div class="tx-player">` +
          `<button class="tx-play" type="button" data-role="toggle" aria-label="${esc(t("transcript.play"))}">${icon("play")}</button>` +
          `<div class="tx-player-main">` +
            `<div class="tx-player-head">` +
              `<span class="tx-player-title" title="${esc(title)}">${esc(title)}</span>` +
              `<span class="tx-player-state" data-role="state">${esc(t("transcript.state.ready"))}</span>` +
            "</div>" +
            `<div class="tx-seek-row">` +
              `<span class="tx-time" data-role="cur">00:00</span>` +
              `<div class="tx-seek"><input type="range" min="0" max="1000" step="1" value="0" data-role="seek" aria-label="${esc(t("transcript.playProgress"))}" /></div>` +
              `<span class="tx-time total" data-role="dur">${esc(this.duration ? fmtClock(this.duration) : "--:--")}</span>` +
            "</div>" +
          "</div>" +
          `<button class="tx-chip" type="button" data-role="speed" title="${esc(t("transcript.speed"))}">1×</button>` +
        "</div>"
      : `<div class="tx-audio-missing">${esc(t("transcript.audioMissing"))}</div>`;

    this.container.innerHTML =
      `<div class="tx${this.collapsed ? " collapsed" : ""}">` +
        playerHtml +
        (meta ? `<div class="tx-meta">${meta}</div>` : "") +
        (audioOnly
          ? `<div class="tx-note">${esc(t("transcript.audioOnlyNote"))}</div>`
          : hasText
            ? `<div class="tx-toolbar">` +
                `<div class="tx-tabs">` +
                  `<button class="tx-tab active" type="button" data-tab="lines">${esc(t("transcript.tabLines"))}</button>` +
                  `<button class="tx-tab" type="button" data-tab="srt">${esc(t("transcript.tabSrt"))}</button>` +
                  `<button class="tx-tab" type="button" data-tab="plain">${esc(t("transcript.tabPlain"))}</button>` +
                  `<button class="tx-tab" type="button" data-tab="json">${esc(t("transcript.tabJson"))}</button>` +
                "</div>" +
                `<span class="spacer"></span>` +
                `<button class="tx-chip on" type="button" data-role="follow" title="${esc(t("transcript.followTitle"))}">${esc(t("transcript.follow"))}</button>` +
                (this.options.collapsible
                  ? `<button class="tx-chip" type="button" data-role="collapse">${esc(this.collapsed ? t("transcript.expand") : t("transcript.collapse"))}</button>`
                  : "") +
              "</div>" +
              `<div class="tx-body-wrap">` +
                `<div class="tx-scroll" data-role="scroll">` +
                  `<div data-panel="lines"><div class="tx-lines">${lineHtml}</div></div>` +
                  `<div data-panel="srt" hidden>${srtPanelHtml}</div>` +
                  `<div data-panel="plain" hidden><pre class="tx-plain">${esc(this.data.text || t("transcript.empty"))}</pre></div>` +
                  `<div data-panel="json" hidden><pre class="tx-json">${esc(this.jsonText())}</pre></div>` +
                "</div>" +
                `<button class="tx-chip tx-resume" type="button" data-role="resume" hidden>${esc(t("transcript.resume"))}</button>` +
              "</div>"
            : `<div class="tx-note">${esc(t("transcript.noText"))}</div>`) +
        (links || richToggle ? `<div class="tx-actions actions">${richToggle}${links}</div>` : "") +
        `<audio preload="metadata"></audio>` +
      "</div>";

    this.root = $(".tx", this.container);
    this.audio = $("audio", this.container);
    this.lineEls = Array.from(this.container.querySelectorAll(".tx-line"));
    this.cueEls = Array.from(this.container.querySelectorAll(".tx-cue"));
    this.scrollEl = $('[data-role="scroll"]', this.container);
    this.toggleBtn = $('[data-role="toggle"]', this.container);
    this.stateEl = $('[data-role="state"]', this.container);
    this.curEl = $('[data-role="cur"]', this.container);
    this.durEl = $('[data-role="dur"]', this.container);
    this.seekEl = $('[data-role="seek"]', this.container);
    this.speedEl = $('[data-role="speed"]', this.container);
    this.followEl = $('[data-role="follow"]', this.container);
    this.collapseEl = $('[data-role="collapse"]', this.container);
    this.resumeEl = $('[data-role="resume"]', this.container);
    this.richEl = $('[data-role="rich-download"]', this.container);
  }

  loadSource() {
    if (!this.options.audioUrl) return;
    this.audio.src = this.options.audioUrl;
    this.audio.load();
  }

  applyRichLinks() {
    const dl = this.data.download || {};
    this.container.querySelectorAll("[data-dl-kind]").forEach((el) => {
      const kind = el.dataset.dlKind;
      if (kind !== "srt" && kind !== "txt") return;
      el.href = this.richDownload
        ? (richExportUrl(this.data.task_id, kind, true) || dl[kind] || el.href)
        : (dl[kind] || el.href);
    });
  }

  jsonText() {
    const d = this.data;
    return JSON.stringify({
      task_id: d.task_id,
      status: d.status,
      input: d.input,
      output: d.output,
      text: d.text,
      segments: d.segments,
      srt: d.srt_text,
      warnings: d.warnings,
      error: d.error,
    }, null, 2);
  }

  // -------------------------------------------------------------------- bind
  bind() {
    const audio = this.audio;

    if (this.toggleBtn) this.toggleBtn.addEventListener("click", () => this.toggle());

    if (this.seekEl) {
      this.seekEl.addEventListener("input", () => {
        this.dragging = true;
        const ratio = Number(this.seekEl.value) / 1000;
        const total = this.totalDuration();
        if (total > 0) this.audio.currentTime = ratio * total;
        this.paintProgress();
      });
      const endSeek = () => {
        this.dragging = false;
        this.paintProgress();
      };
      this.seekEl.addEventListener("change", endSeek);
      this.seekEl.addEventListener("pointerup", endSeek);
      this.seekEl.addEventListener("touchend", endSeek);
    }

    if (this.speedEl) {
      this.speedEl.addEventListener("click", () => {
        this.speedIndex = (this.speedIndex + 1) % SPEEDS.length;
        const speed = SPEEDS[this.speedIndex];
        this.audio.playbackRate = speed;
        this.speedEl.textContent = speed + "×";
        this.speedEl.classList.toggle("on", speed !== 1);
      });
    }

    if (this.followEl) {
      this.followEl.addEventListener("click", () => {
        this.follow = !this.follow;
        this.followEl.classList.toggle("on", this.follow);
        if (this.follow) this.scrollToActive();
        this.updateResumeButton();
      });
    }
    if (this.collapseEl) {
      this.collapseEl.addEventListener("click", () => this.toggleCollapsed());
    }
    if (this.richEl) {
      this.richEl.addEventListener("change", () => {
        this.richDownload = !!this.richEl.checked;
        storeRichDownload(this.richDownload);
        this.applyRichLinks();
        const label = this.richEl.closest(".tx-rich-toggle");
        if (label) label.classList.toggle("on", this.richDownload);
      });
    }
    if (this.resumeEl) {
      this.resumeEl.addEventListener("click", () => {
        this.follow = true;
        if (this.followEl) this.followEl.classList.add("on");
        this.scrollToActive(true);
        this.updateResumeButton();
      });
    }

    this.container.querySelectorAll(".tx-tab").forEach((btn) => {
      btn.addEventListener("click", () => this.setTab(btn.dataset.tab));
    });

    // Clicking a lyric line or SRT cue seeks to that moment.
    this.lineEls.forEach((el) => {
      el.addEventListener("click", () => this.seekTo(Number(el.dataset.start)));
    });
    this.cueEls.forEach((el) => {
      el.addEventListener("click", () => this.seekTo(Number(el.dataset.start)));
    });

    if (this.scrollEl) {
      const onUserScroll = () => {
        if (this.collapsed || !this.follow) return;
        this.follow = false;
        if (this.followEl) this.followEl.classList.remove("on");
        this.updateResumeButton();
      };
      this.scrollEl.addEventListener("wheel", onUserScroll, { passive: true });
      this.scrollEl.addEventListener("touchmove", onUserScroll, { passive: true });
    }

    audio.addEventListener("play", () => {
      pauseOthers(this);
      playingViews.add(this);
      this.renderPlayState();
      if (this.follow) this.scrollToActive(true);
      this.options.onPlayChange && this.options.onPlayChange(this, true);
    });
    audio.addEventListener("pause", () => {
      playingViews.delete(this);
      this.renderPlayState();
      this.options.onPlayChange && this.options.onPlayChange(this, false);
    });
    audio.addEventListener("ended", () => {
      playingViews.delete(this);
      this.renderPlayState();
      this.setState(t("transcript.state.ended"));
      this.options.onPlayChange && this.options.onPlayChange(this, false);
    });
    audio.addEventListener("timeupdate", () => {
      if (this.dragging) return;
      this.paintProgress();
      this.syncActive();
    });
    audio.addEventListener("loadedmetadata", () => {
      if (isFinite(audio.duration) && audio.duration > 0) this.duration = audio.duration;
      this.paintProgress();
    });
    audio.addEventListener("durationchange", () => {
      if (isFinite(audio.duration) && audio.duration > 0) this.duration = audio.duration;
      this.paintProgress();
    });
    audio.addEventListener("loadstart", () => this.setState(t("transcript.state.loading")));
    audio.addEventListener("waiting", () => this.setState(t("transcript.state.buffering")));
    audio.addEventListener("playing", () => this.setState(t("transcript.state.playing"), true));
    audio.addEventListener("canplay", () => {
      const label = this.stateEl ? this.stateEl.textContent : "";
      if (!this.isPlaying() && (label === t("transcript.state.loading") || label === t("transcript.state.buffering"))) {
        this.setState(t("transcript.state.ready"));
      }
    });
    audio.addEventListener("error", () => {
      this.setState(t("transcript.state.unavailable"));
      if (this.toggleBtn) this.toggleBtn.disabled = true;
    });
  }

  // ------------------------------------------------------------------- state
  isPlaying() {
    return !!this.audio && !this.audio.paused && !this.audio.ended;
  }

  toggle() {
    if (!this.audio || !this.options.audioUrl) return;
    if (this.audio.paused || this.audio.ended) this.play();
    else this.pause();
  }

  play() {
    if (!this.audio || !this.options.audioUrl) return;
    if (this.audio.ended) this.audio.currentTime = 0;
    if (this.collapsed) this.toggleCollapsed(false);
    const promise = this.audio.play();
    if (promise && promise.catch) {
      promise.catch((err) => {
        this.setState(t("transcript.cannotPlay"));
        toast(t("transcript.cannotPlayDetail", { message: err.message || String(err) }), "err");
      });
    }
  }

  pause() {
    if (this.audio) this.audio.pause();
  }

  destroy() {
    this.destroyed = true;
    playingViews.delete(this);
    if (this.audio) {
      this.audio.pause();
      this.audio.removeAttribute("src");
      try { this.audio.load(); } catch (e) { /* ignore */ }
    }
    this.container.innerHTML = "";
  }

  renderPlayState() {
    const playing = this.isPlaying();
    if (this.toggleBtn) {
      this.toggleBtn.innerHTML = icon(playing ? "pause" : "play");
      this.toggleBtn.setAttribute("aria-label", playing ? t("transcript.pause") : t("transcript.play"));
    }
    if (playing) this.setState(t("transcript.state.playing"), true);
    else if (this.audio && this.audio.ended) this.setState(t("transcript.state.ended"));
    else this.setState(t("transcript.state.paused"));
    if (this.root) this.root.classList.toggle("playing", playing);
  }

  setState(text, live) {
    if (!this.stateEl) return;
    this.stateEl.textContent = text;
    this.stateEl.classList.toggle("live", !!live);
  }

  totalDuration() {
    if (this.audio && isFinite(this.audio.duration) && this.audio.duration > 0) return this.audio.duration;
    return this.duration || 0;
  }

  currentTime() {
    return this.audio && isFinite(this.audio.currentTime) ? this.audio.currentTime : 0;
  }

  paintProgress() {
    if (!this.seekEl) return;
    const total = this.totalDuration();
    const current = this.currentTime();
    const ratio = total > 0 ? Math.min(1, Math.max(0, current / total)) : 0;
    if (!this.dragging) this.seekEl.value = String(Math.round(ratio * 1000));
    this.seekEl.style.setProperty("--p", (ratio * 100).toFixed(2) + "%");
    if (this.curEl) this.curEl.textContent = fmtClock(current);
    if (this.durEl) this.durEl.textContent = total > 0 ? fmtClock(total) : "--:--";
  }

  seekTo(seconds) {
    if (!this.audio || !this.options.audioUrl) return;
    this.audio.currentTime = Math.max(0, Number(seconds) || 0);
    this.paintProgress();
    this.syncActive(true);
    if (!this.isPlaying()) this.play();
  }

  toggleCollapsed(next) {
    const value = typeof next === "boolean" ? next : !this.collapsed;
    this.collapsed = value;
    if (this.root) this.root.classList.toggle("collapsed", value);
    if (this.collapseEl) this.collapseEl.textContent = value ? t("transcript.expand") : t("transcript.collapse");
    if (!value) {
      if (this.follow) this.scrollToActive(true);
    }
    if (this.options.onCollapseChange) this.options.onCollapseChange(this, value);
  }

  setTab(name) {
    this.tab = name;
    this.container.querySelectorAll(".tx-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === name);
    });
    this.container.querySelectorAll("[data-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.panel !== name;
    });
    if (this.follow && (name === "lines" || name === "srt")) this.scrollToActive(true);
    this.updateResumeButton();
  }

  // ---------------------------------------------------------------- highlight
  findIndex(time) {
    const cues = this.cues;
    if (!cues.length) return -1;
    let low = 0;
    let high = cues.length - 1;
    let found = -1;
    while (low <= high) {
      const mid = (low + high) >> 1;
      if (cues[mid].start <= time + 0.001) { found = mid; low = mid + 1; }
      else high = mid - 1;
    }
    if (found < 0) return -1;
    // Stay on the finished line during small gaps between cues.
    if (cues[found].end && time > cues[found].end + 0.6) {
      const next = cues[found + 1];
      if (!next || time < next.start) return -1;
    }
    return found;
  }

  syncActive(force) {
    if (!this.cues.length) return;
    const index = this.findIndex(this.currentTime());
    if (index === this.activeIndex && !force) return;
    this.activeIndex = index;
    const apply = (els) => {
      els.forEach((el, i) => {
        el.classList.toggle("active", i === index);
        el.classList.toggle("past", index >= 0 && i < index);
      });
    };
    apply(this.lineEls);
    apply(this.cueEls);
    if (index >= 0 && this.follow && (this.tab === "lines" || this.tab === "srt")) this.scrollToActive();
    this.updateResumeButton();
  }

  activeEl() {
    const els = this.tab === "srt" ? this.cueEls : this.lineEls;
    return els[this.activeIndex] || null;
  }

  scrollToActive(force) {
    if (!this.scrollEl || this.collapsed) return;
    if (this.tab !== "lines" && this.tab !== "srt") return;
    if (!this.follow && !force) return;
    const el = this.activeEl();
    if (!el || typeof el.getBoundingClientRect !== "function") return;
    const elRect = el.getBoundingClientRect();
    const boxRect = this.scrollEl.getBoundingClientRect();
    const top = elRect.top - boxRect.top + this.scrollEl.scrollTop
      - this.scrollEl.clientHeight / 2 + elRect.height / 2;
    const target = Math.max(0, top);
    if (typeof this.scrollEl.scrollTo === "function") {
      this.scrollEl.scrollTo({ top: target, behavior: force ? "auto" : "smooth" });
    } else {
      this.scrollEl.scrollTop = target;
    }
  }

  updateResumeButton() {
    if (!this.resumeEl) return;
    const visibleTab = this.tab === "lines" || this.tab === "srt";
    const show = !this.follow && this.activeIndex >= 0 && !this.collapsed && visibleTab;
    this.resumeEl.hidden = !show;
  }
}
