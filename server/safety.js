import dns from "node:dns/promises";
import net from "node:net";

const BLOCKED_HOSTS = new Set([
  "localhost",
  "localhost.localdomain",
  "metadata.google.internal",
  "metadata.google.com",
  "kubernetes",
  "kubernetes.default",
  "kubernetes.default.svc",
]);

export function parseHttpUrl(raw, maxLength = 2048) {
  if (typeof raw !== "string") {
    const err = new Error("invalid_url");
    err.code = "invalid_url";
    throw err;
  }
  const trimmed = raw.trim();
  if (!trimmed || trimmed.length > maxLength) {
    const err = new Error("invalid_url");
    err.code = "invalid_url";
    throw err;
  }
  let url;
  try {
    url = new URL(trimmed);
  } catch {
    const err = new Error("invalid_url");
    err.code = "invalid_url";
    throw err;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    const err = new Error("invalid_url");
    err.code = "invalid_url";
    throw err;
  }
  if (url.username || url.password) {
    const err = new Error("invalid_url");
    err.code = "invalid_url";
    throw err;
  }
  const host = url.hostname.replace(/^\[|\]$/g, "").toLowerCase();
  if (!host || BLOCKED_HOSTS.has(host) || host.endsWith(".localhost") || host.endsWith(".local") || host.endsWith(".internal")) {
    const err = new Error("blocked_url");
    err.code = "blocked_url";
    throw err;
  }
  return url;
}

export function isPrivateIp(ip) {
  if (!ip) return true;
  const value = ip.toLowerCase();
  if (value === "::1" || value === "0.0.0.0" || value === "::") return true;

  if (value.startsWith("::ffff:")) {
    return isPrivateIp(value.slice(7));
  }

  if (net.isIP(value) === 4) {
    const parts = value.split(".").map(Number);
    const [a, b] = parts;
    if (a === 10 || a === 127 || a === 0) return true;
    if (a === 169 && b === 254) return true;
    if (a === 172 && b >= 16 && b <= 31) return true;
    if (a === 192 && b === 168) return true;
    if (a === 100 && b >= 64 && b <= 127) return true;
    if (a >= 224) return true;
    return false;
  }

  if (net.isIP(value) === 6) {
    if (value.startsWith("fc") || value.startsWith("fd")) return true;
    if (value.startsWith("fe80") || value.startsWith("fe8") || value.startsWith("fe9") || value.startsWith("fea") || value.startsWith("feb")) return true;
    return false;
  }

  return true;
}

export async function assertPublicHttpUrl(raw, maxLength = 2048) {
  const url = parseHttpUrl(raw, maxLength);
  const host = url.hostname.replace(/^\[|\]$/g, "");
  if (net.isIP(host)) {
    if (isPrivateIp(host)) {
      const err = new Error("blocked_url");
      err.code = "blocked_url";
      throw err;
    }
    return url;
  }

  let records;
  try {
    records = await dns.lookup(host, { all: true, verbatim: true });
  } catch {
    const err = new Error("unresolved_host");
    err.code = "unresolved_host";
    throw err;
  }
  if (!records.length || records.some((row) => isPrivateIp(row.address))) {
    const err = new Error("blocked_url");
    err.code = "blocked_url";
    throw err;
  }
  return url;
}

const TIME_RE = /^(?:(\d{1,2}):)?([0-5]?\d):([0-5]\d)$/;

export function parseTimestamp(value) {
  if (value == null || value === "") return null;
  if (typeof value !== "string") {
    const err = new Error("invalid_time");
    err.code = "invalid_time";
    throw err;
  }
  const trimmed = value.trim();
  if (!trimmed) return null;
  const match = TIME_RE.exec(trimmed);
  if (!match) {
    const err = new Error("invalid_time");
    err.code = "invalid_time";
    throw err;
  }
  const hours = match[1] ? Number(match[1]) : 0;
  const minutes = Number(match[2]);
  const seconds = Number(match[3]);
  if (hours > 23) {
    const err = new Error("invalid_time");
    err.code = "invalid_time";
    throw err;
  }
  return hours * 3600 + minutes * 60 + seconds;
}

export function formatTimestamp(total) {
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  const mm = String(minutes).padStart(2, "0");
  const ss = String(seconds).padStart(2, "0");
  if (hours > 0) return `${String(hours).padStart(2, "0")}:${mm}:${ss}`;
  return `${mm}:${ss}`;
}

export function sanitizeFilename(name, fallback = "download") {
  const base = String(name || fallback)
    .replace(/[\u0000-\u001f<>:"/\\|?*]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 80);
  return base || fallback;
}

export function contentDisposition(filename) {
  const ascii = filename.replace(/[^\x20-\x7E]/g, "_").replace(/["\\]/g, "_") || "download";
  const encoded = encodeURIComponent(filename).replace(/['()*]/g, (ch) => `%${ch.charCodeAt(0).toString(16).toUpperCase()}`);
  return `attachment; filename="${ascii}"; filename*=UTF-8''${encoded}`;
}

export const QUALITIES = new Set(["best", "2160", "1080", "720", "480", "360"]);
export const MODES = new Set(["video", "audio", "thumbnail"]);
export const SUBTITLES = new Set(["none", "ar", "en", "both"]);
