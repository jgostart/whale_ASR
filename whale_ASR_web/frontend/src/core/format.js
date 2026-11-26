export function fmtSize(bytes) {
  const n = Number(bytes || 0);
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = n;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) { value /= 1024; i += 1; }
  return (i === 0 ? value.toFixed(0) : value.toFixed(1)) + " " + units[i];
}

export function fmtHms(seconds) {
  const total = Math.max(0, Math.round(Number(seconds || 0)));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return [h, m, s].map((v) => String(v).padStart(2, "0")).join(":");
}

/** Human-readable elapsed time: "12s", "1m 23s", "1h 02m 03s". */
export function fmtElapsed(seconds) {
  const total = Math.max(0, Math.round(Number(seconds || 0)));
  if (total < 60) return total + "s";
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) {
    return h + "h " + String(m).padStart(2, "0") + "m " + String(s).padStart(2, "0") + "s";
  }
  return m + "m " + String(s).padStart(2, "0") + "s";
}

/** Player clock: "12:34" below one hour, "1:02:03" above. */
export function fmtClock(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h > 0
    ? [h, m, s].map((v) => String(v).padStart(2, "0")).join(":")
    : [m, s].map((v) => String(v).padStart(2, "0")).join(":");
}

export function fmtTime(unix) {
  if (!unix) return "-";
  try { return new Date(unix * 1000).toLocaleString(); } catch (e) { return "-"; }
}

export function suffixOf(name) {
  const idx = String(name || "").lastIndexOf(".");
  return idx >= 0 ? String(name).slice(idx).toLowerCase() : "";
}

/** "00:01:02,500" / "01:02.5" / "62.5" -> seconds */
export function parseTimecode(value) {
  const text = String(value == null ? "" : value).trim().replace(",", ".");
  if (!text) return 0;
  const parts = text.split(":").map((part) => Number(part));
  if (parts.some((part) => Number.isNaN(part))) return 0;
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  return parts[0] || 0;
}

/**
 * Parse SRT text into cues while keeping the original index and timecode
 * strings so the "SRT 原文" view can still show the untouched source.
 */
export function parseSrt(text) {
  const clean = String(text || "").replace(/\r\n/g, "\n").trim();
  if (!clean) return [];
  const cues = [];
  clean.split(/\n\s*\n/).forEach((block) => {
    const lines = block.split("\n").filter((line) => line.trim() !== "");
    if (!lines.length) return;
    const timeIndex = lines.findIndex((line) => line.includes("-->"));
    if (timeIndex < 0) return;
    const [left, right] = lines[timeIndex].split("-->").map((part) => part.trim());
    const body = lines.slice(timeIndex + 1).join("\n").trim();
    if (!body) return;
    const rawIndex = timeIndex > 0 ? lines[0].trim() : "";
    cues.push({
      index: Number(rawIndex) || cues.length + 1,
      startText: left,
      endText: right,
      start: parseTimecode(left),
      end: parseTimecode(right),
      text: body,
    });
  });
  return cues;
}

/** Normalize backend segments ({start,end,text} with SRT timecodes). */
export function segmentsToCues(segments) {
  return (segments || []).map((seg, i) => {
    const cue = {
      index: Number(seg.index) || i + 1,
      startText: String(seg.start || ""),
      endText: String(seg.end || ""),
      start: parseTimecode(seg.start),
      end: parseTimecode(seg.end),
      text: String(seg.text || ""),
    };
    ["lang", "emotion", "event", "itn", "tags"].forEach((key) => {
      if (seg[key] != null) cue[key] = seg[key];
    });
    return cue;
  });
}
