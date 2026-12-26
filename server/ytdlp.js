import { spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { egressEnv, fetchPublic, getProxyUrl } from "./egress.js";
import { assertPublicHttpUrl, formatTimestamp, sanitizeFilename } from "./safety.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function which(cmd) {
  const extra = [
    "/usr/local/bin",
    "/usr/bin",
    path.join(process.env.HOME || "", ".deno", "bin"),
    path.join(process.env.HOME || "", ".local", "bin"),
    path.join(root, "bin"),
    path.join("/tmp", "ultra-bin"),
  ];
  for (const dir of [...extra, ...(process.env.PATH || "").split(path.delimiter)]) {
    if (!dir) continue;
    const full = path.join(dir, cmd);
    try {
      fs.accessSync(full, fs.constants.X_OK);
      return full;
    } catch {
      /* next */
    }
  }
  return null;
}

export function resolveTools() {
  return {
    ytdlp: which("yt-dlp"),
    ffmpeg: which("ffmpeg"),
    ffprobe: which("ffprobe"),
  };
}

function runCapture(bin, args, { timeoutMs = 60000, cwd } = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(bin, args, {
      cwd,
      stdio: ["ignore", "pipe", "pipe"],
      env: toolEnv(),
    });
    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      const err = new Error("timeout");
      err.code = "timeout";
      reject(err);
    }, timeoutMs);
    child.stdout.on("data", (chunk) => {
      stdout += chunk.toString("utf8");
      if (stdout.length > 12_000_000) child.kill("SIGKILL");
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk.toString("utf8");
      if (stderr.length > 400_000) stderr = stderr.slice(-200_000);
    });
    child.on("error", (error) => {
      clearTimeout(timer);
      reject(error);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code === 0) resolve({ stdout, stderr });
      else {
        const err = new Error(stderr || stdout || `exit ${code}`);
        err.code = "ytdlp_failed";
        err.stderr = stderr;
        err.stdout = stdout;
        reject(err);
      }
    });
  });
}

export function classifyError(text) {
  const t = String(text || "").toLowerCase();
  if (/not a bot|sign in|log in|login required|cookies|confirm your age|private video|members-only|this video is only available/.test(t)) {
    return "login";
  }
  if (/not available in your country|geo|blocked in your country/.test(t)) return "geo";
  if (/unsupported url|no video|unable to extract/.test(t)) return "unsupported";
  if (/video unavailable|has been removed|does not exist|not found|http error 404/.test(t)) return "unavailable";
  if (/timed out|timeout|network|temporary failure|unable to download|connection/.test(t)) return "network";
  return "failed";
}

function platformName(info) {
  const raw = String(info.extractor_key || info.extractor || info.webpage_url_domain || "").toLowerCase();
  if (raw.includes("youtube")) return "YouTube";
  if (raw.includes("tiktok")) return "TikTok";
  if (raw.includes("twitter") || raw.includes("x.com")) return "X";
  if (raw.includes("instagram")) return "Instagram";
  if (raw.includes("facebook")) return "Facebook";
  if (raw.includes("dailymotion")) return "Dailymotion";
  if (raw.includes("vimeo")) return "Vimeo";
  if (String(info.extractor_key || "").toLowerCase() === "generic") return "رابط";
  if (info.extractor_key) return info.extractor_key;
  try {
    return new URL(info.webpage_url || info.original_url || "").hostname.replace(/^www\./, "");
  } catch {
    return "Web";
  }
}

function bestThumb(info) {
  if (info.thumbnail) return info.thumbnail;
  const thumbs = Array.isArray(info.thumbnails) ? info.thumbnails : [];
  const ranked = [...thumbs].sort((a, b) => (b.width || 0) * (b.height || 0) - (a.width || 0) * (a.height || 0));
  return ranked[0]?.url || null;
}

function formatSize(fmt) {
  return fmt.filesize || fmt.filesize_approx || null;
}

function estimateQualities(info) {
  const formats = Array.isArray(info.formats) ? info.formats : [];
  const heights = [2160, 1080, 720, 480, 360];
  const audio = formats
    .filter((f) => f.acodec && f.acodec !== "none" && (!f.vcodec || f.vcodec === "none"))
    .sort((a, b) => (b.abr || 0) - (a.abr || 0))[0];
  const audioSize = audio ? formatSize(audio) : null;

  const videoAt = (maxHeight) => {
    const candidates = formats.filter((f) => {
      if (!f.vcodec || f.vcodec === "none") return false;
      if (!f.height) return maxHeight == null;
      return maxHeight == null || f.height <= maxHeight;
    });
    candidates.sort((a, b) => {
      const ah = a.height || 0;
      const bh = b.height || 0;
      if (bh !== ah) return bh - ah;
      const aAvc = String(a.vcodec || "").startsWith("avc1") ? 1 : 0;
      const bAvc = String(b.vcodec || "").startsWith("avc1") ? 1 : 0;
      if (bAvc !== aAvc) return bAvc - aAvc;
      return (b.tbr || 0) - (a.tbr || 0);
    });
    return candidates[0] || null;
  };

  const pack = (id, video) => {
    if (!video && id !== "best") return null;
    const vSize = video ? formatSize(video) : null;
    const progressive = video && video.acodec && video.acodec !== "none";
    let size = null;
    let approx = true;
    if (vSize && (progressive || !audioSize)) {
      size = vSize;
      approx = !video.filesize;
    } else if (vSize && audioSize) {
      size = vSize + audioSize;
      approx = !(video.filesize && audio?.filesize);
    }
    return {
      id,
      height: video?.height || null,
      size,
      approx,
    };
  };

  const bestVideo = videoAt(null);
  const qualities = [pack("best", bestVideo)].filter(Boolean);
  for (const height of heights) {
    const video = videoAt(height);
    if (!video) continue;
    if (video.height && video.height < height && height !== 360) {
      // still offer the cap if a lower stream exists
    }
    const row = pack(String(height), video);
    if (row) qualities.push(row);
  }
  return qualities;
}

function subtitleAvailability(info) {
  const langs = new Set([
    ...Object.keys(info.subtitles || {}),
    ...Object.keys(info.automatic_captions || {}),
  ]);
  const has = (prefix) => [...langs].some((lang) => lang === prefix || lang.startsWith(`${prefix}-`) || lang.startsWith(`${prefix}.`));
  return { ar: has("ar"), en: has("en") };
}

function looksLikePlaylistUrl(url) {
  const href = url.href.toLowerCase();
  if (href.includes("/playlist?") || href.includes("youtube.com/playlist")) return true;
  if (/[?&]list=/.test(href) && !/[?&]v=/.test(href) && !href.includes("/shorts/")) return true;
  if (href.includes("/sets/") || href.includes("/album/")) return true;
  return false;
}

export function playlistIdFromUrl(url) {
  return url.searchParams.get("list");
}

function writableHome() {
  const home = process.env.HOME;
  try {
    if (home) {
      fs.accessSync(home, fs.constants.W_OK);
      return home;
    }
  } catch {
    /* fall through to the temp folder */
  }
  return os.tmpdir();
}

function toolEnv(extra = {}) {
  const home = writableHome();
  const env = {
    PYTHONUNBUFFERED: "1",
    HOME: home,
    TMPDIR: os.tmpdir(),
    XDG_CACHE_HOME: path.join(os.tmpdir(), "ultra-cache"),
    ...extra,
  };
  const originalHome = process.env.ULTRA_ORIG_HOME;
  if (originalHome && home !== originalHome) {
    env.PYTHONUSERBASE = path.join(originalHome, ".local");
  }
  return egressEnv(env);
}

function youtubeArgs() {
  return ["--extractor-args", "youtube:player_client=android_vr,tv,web_embedded,ios,android,web"];
}

function commonArgs(tools) {
  const args = [
    "--no-warnings",
    "--no-colors",
    "--no-progress",
    "--socket-timeout",
    "20",
    "--retries",
    "3",
    "--cache-dir",
    path.join(os.tmpdir(), "ultra-ytdlp"),
    ...youtubeArgs(),
  ];
  if (tools.ffmpeg) args.push("--ffmpeg-location", path.dirname(tools.ffmpeg));
  const proxy = getProxyUrl();
  if (!proxy) {
    const err = new Error("proxy_unavailable");
    err.code = "failed";
    throw err;
  }
  args.push("--proxy", proxy);
  return args;
}

export async function inspectUrl(rawUrl) {
  const tools = resolveTools();
  if (!tools.ytdlp) {
    const err = new Error("missing_ytdlp");
    err.code = "missing_ytdlp";
    throw err;
  }
  const checked = await assertPublicHttpUrl(rawUrl);
  const url = new URL(checked.href);
  if (looksLikePlaylistUrl(url)) {
    return inspectPlaylist(checked.href);
  }

  const { stdout } = await runCapture(
    tools.ytdlp,
    [...commonArgs(tools), "--no-playlist", "-J", "--skip-download", checked.href],
    { timeoutMs: 70000 },
  );
  const info = JSON.parse(stdout);
  if (info._type === "playlist" && Array.isArray(info.entries)) {
    return playlistFromInfo(info, checked.href);
  }

  const duration = Number(info.duration) || null;
  const preview = {
    kind: "video",
    id: info.id || null,
    title: info.title || info.fulltitle || "Untitled",
    duration,
    durationLabel: duration ? formatTimestamp(Math.round(duration)) : null,
    thumbnail: bestThumb(info),
    platform: platformName(info),
    webpageUrl: info.webpage_url || checked.href,
    qualities: estimateQualities(info),
    hasAudio: true,
    subtitles: subtitleAvailability(info),
    playlistId: playlistIdFromUrl(url),
    playlistUrl: playlistIdFromUrl(url) ? `https://www.youtube.com/playlist?list=${playlistIdFromUrl(url)}` : null,
  };
  return enrichDirectPreview(preview, checked.href);
}

function playlistFromInfo(info, rawUrl) {
  const entries = (info.entries || [])
    .filter(Boolean)
    .slice(0, 150)
    .map((entry, index) => {
      const id = entry.id || null;
      const duration = Number(entry.duration) || null;
      let thumb = entry.thumbnail || (Array.isArray(entry.thumbnails) ? entry.thumbnails.at(-1)?.url : null);
      if (!thumb && id && String(info.extractor_key || "").toLowerCase().includes("youtube")) {
        thumb = `https://i.ytimg.com/vi/${id}/hqdefault.jpg`;
      }
      const webpage = entry.url && /^https?:/i.test(entry.url)
        ? entry.url
        : entry.webpage_url || (id ? `https://www.youtube.com/watch?v=${id}` : rawUrl);
      return {
        index: index + 1,
        id,
        title: entry.title || `Video ${index + 1}`,
        duration,
        durationLabel: duration ? formatTimestamp(Math.round(duration)) : null,
        thumbnail: thumb,
        url: webpage,
      };
    });
  return {
    kind: "playlist",
    id: info.id || null,
    title: info.title || "Playlist",
    platform: platformName(info),
    thumbnail: bestThumb(info) || entries[0]?.thumbnail || null,
    webpageUrl: info.webpage_url || rawUrl,
    count: entries.length,
    truncated: (info.entries || []).filter(Boolean).length > entries.length,
    entries,
  };
}

export async function inspectPlaylist(rawUrl) {
  const tools = resolveTools();
  if (!tools.ytdlp) {
    const err = new Error("missing_ytdlp");
    err.code = "missing_ytdlp";
    throw err;
  }
  const checked = await assertPublicHttpUrl(rawUrl);
  const { stdout } = await runCapture(
    tools.ytdlp,
    [...commonArgs(tools), "--flat-playlist", "--yes-playlist", "-J", "--skip-download", checked.href],
    { timeoutMs: 90000 },
  );
  const info = JSON.parse(stdout);
  if (info._type !== "playlist" && !Array.isArray(info.entries)) {
    return inspectUrl(checked.href);
  }
  return playlistFromInfo(info, checked.href);
}

function videoFormat(quality) {
  const cap = quality && quality !== "best" ? `[height<=${quality}]` : "";
  return [
    `bv*${cap}[vcodec^=avc1]+ba[acodec^=mp4a]`,
    `bv*${cap}[ext=mp4]+ba[ext=m4a]`,
    `b${cap}[ext=mp4]`,
    `bv*${cap}+ba`,
    `b${cap}`,
    "bv*+ba",
    "b",
  ].join("/");
}

function subtitleLangs(choice) {
  if (choice === "ar") return "ar.*,ar";
  if (choice === "en") return "en.*,en";
  if (choice === "both") return "ar.*,ar,en.*,en";
  return null;
}

export function buildDownloadArgs({ url, mode, quality, clipStart, clipEnd, subtitles, outDir, tools }) {
  const output = path.join(outDir, "media.%(ext)s");
  const args = [
    "--no-warnings",
    "--no-colors",
    "--newline",
    "--progress",
    "--no-playlist",
    "--socket-timeout",
    "20",
    "--retries",
    "3",
    "--cache-dir",
    path.join(os.tmpdir(), "ultra-ytdlp"),
    ...youtubeArgs(),
    "-o",
    output,
    "--restrict-filenames",
  ];
  if (tools.ffmpeg) args.push("--ffmpeg-location", path.dirname(tools.ffmpeg));
  const proxy = getProxyUrl();
  if (!proxy) {
    const err = new Error("proxy_unavailable");
    err.code = "failed";
    throw err;
  }
  args.push("--proxy", proxy);
  args.push("--max-filesize", "250M");

  if (clipStart != null || clipEnd != null) {
    const start = clipStart != null ? formatTimestamp(clipStart) : "00:00";
    const end = clipEnd != null ? formatTimestamp(clipEnd) : "inf";
    args.push("--download-sections", `*${start}-${end}`, "--force-keyframes-at-cuts");
  }

  if (mode === "audio") {
    args.push("-f", "ba/b", "-x", "--audio-format", "mp3", "--audio-quality", "0");
  } else if (mode === "thumbnail") {
    args.push("--skip-download", "--write-thumbnail", "--convert-thumbnails", "jpg");
  } else {
    args.push("-f", videoFormat(quality), "--merge-output-format", "mp4");
    const langs = subtitleLangs(subtitles);
    if (langs) {
      args.push("--write-subs", "--write-auto-subs", "--sub-langs", langs, "--embed-subs", "--convert-subs", "srt");
    }
  }

  args.push(url);
  return args;
}

function parseProgress(line, state) {
  const percent = line.match(/(\d{1,3}(?:\.\d+)?)%/);
  if (percent) state.percent = Math.max(0, Math.min(100, Number(percent[1])));
  const speed = line.match(/at\s+([0-9.]+\s*[KMG]i?B\/s)/i);
  if (speed) state.speed = speed[1].replace(/\s+/g, "");
  const eta = line.match(/ETA\s+([0-9:]+)/i);
  if (eta) state.eta = eta[1];
  if (/\[Merger\]|Merging formats|\[ExtractAudio\]|\[VideoConvertor\]|\[EmbedSubtitle\]|\[SubtitlesConvertor\]|\[ThumbnailsConvertor\]/i.test(line)) {
    state.stage = "converting";
  } else if (/\[download\]/i.test(line) && state.stage !== "converting") {
    state.stage = "downloading";
  }
}

export function runDownload({ args, tools, onProgress, timeoutMs = 15 * 60 * 1000 }) {
  return new Promise((resolve, reject) => {
    const child = spawn(tools.ytdlp, args, {
      stdio: ["ignore", "pipe", "pipe"],
      env: toolEnv(),
    });
    const state = { stage: "downloading", percent: 0, speed: null, eta: null };
    let stderr = "";
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      const err = new Error("timeout");
      err.code = "timeout";
      reject(err);
    }, timeoutMs);

    const handle = (chunk) => {
      const text = chunk.toString("utf8");
      stderr += text;
      if (stderr.length > 300_000) stderr = stderr.slice(-150_000);
      for (const line of text.split(/\r|\n/)) {
        if (!line.trim()) continue;
        parseProgress(line, state);
        onProgress?.({ ...state });
      }
    };
    child.stdout.on("data", handle);
    child.stderr.on("data", handle);
    child.on("error", (error) => {
      clearTimeout(timer);
      reject(error);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code === 0) resolve({ stderr });
      else {
        const err = new Error(stderr || `exit ${code}`);
        err.code = classifyError(stderr);
        err.stderr = stderr;
        reject(err);
      }
    });
    child.killProcess = () => child.kill("SIGKILL");
  });
}

function listMediaFiles(dir) {
  return fs
    .readdirSync(dir)
    .filter((name) => !name.endsWith(".part") && !name.endsWith(".ytdl") && !name.startsWith("."))
    .map((name) => path.join(dir, name));
}

export function pickOutputFile(dir, mode) {
  const files = listMediaFiles(dir);
  const prefer = mode === "audio" ? [".mp3"] : mode === "thumbnail" ? [".jpg", ".jpeg", ".png", ".webp"] : [".mp4", ".mkv", ".webm", ".mov"];
  for (const ext of prefer) {
    const hit = files.find((file) => file.toLowerCase().endsWith(ext));
    if (hit) return hit;
  }
  return files.sort((a, b) => fs.statSync(b).size - fs.statSync(a).size)[0] || null;
}

function writablePreviewDir() {
  const preferred = path.join(root, "data", "previews");
  try {
    fs.mkdirSync(preferred, { recursive: true });
    fs.accessSync(preferred, fs.constants.W_OK);
    return preferred;
  } catch {
    return path.join(os.tmpdir(), "ultra-previews");
  }
}
const previewDir = writablePreviewDir();
const PREVIEW_TTL_MS = 7 * 24 * 60 * 60 * 1000;

export function isDirectMedia(type, href) {
  const mime = String(type || "").split(";")[0].trim().toLowerCase();
  if (mime.startsWith("video/") || mime.startsWith("audio/")) return true;
  if (mime === "application/mp4" || mime === "application/ogg") return true;
  if (!mime || mime === "application/octet-stream" || mime === "binary/octet-stream") {
    return /\.(mp4|m4v|mov|webm|mkv|mp3|m4a|aac|wav)(?:$|\?)/i.test(String(href || ""));
  }
  return false;
}

export async function resolvePublicMedia(rawUrl) {
  let response = await fetchPublic(rawUrl, { method: "HEAD", maxBytes: 0 });
  if (response.status === 405 || response.status === 403 || response.status === 501 || response.status === 400) {
    response = await fetchPublic(rawUrl, { method: "GET", headers: { Range: "bytes=0-0" }, maxBytes: 64 * 1024 });
  }
  const type = response.headers["content-type"] || "";
  if (response.status !== 200 && response.status !== 206) return null;
  if (!isDirectMedia(type, response.url.href)) return null;
  return { href: response.url.href, type };
}

async function materializeRemote(url, maxBytes = 80 * 1024 * 1024) {
  const fetched = await fetchPublic(url, { maxBytes, timeoutMs: 60000 });
  if (fetched.status !== 200 && fetched.status !== 206) return null;
  const file = path.join(os.tmpdir(), `ultra-media-${crypto.randomBytes(8).toString("hex")}`);
  fs.writeFileSync(file, fetched.body);
  return file;
}

function probeTarget(tools, target, timeoutMs = 20000) {
  return new Promise((resolve) => {
    if (!tools.ffprobe) return resolve(null);
    const child = spawn(tools.ffprobe, ["-v", "error", "-show_streams", "-show_format", "-of", "json", target], {
      stdio: ["ignore", "pipe", "pipe"],
      env: toolEnv(),
    });
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      resolve(null);
    }, timeoutMs);
    let stdout = "";
    child.stdout.on("data", (chunk) => {
      stdout += chunk.toString("utf8");
    });
    child.on("close", () => {
      clearTimeout(timer);
      try {
        resolve(JSON.parse(stdout));
      } catch {
        resolve(null);
      }
    });
    child.on("error", () => {
      clearTimeout(timer);
      resolve(null);
    });
  });
}

function sweepPreviews() {
  try {
    fs.mkdirSync(previewDir, { recursive: true });
    const now = Date.now();
    for (const name of fs.readdirSync(previewDir)) {
      const file = path.join(previewDir, name);
      try {
        if (now - fs.statSync(file).mtimeMs > PREVIEW_TTL_MS) fs.rmSync(file, { force: true });
      } catch {
        /* ignore */
      }
    }
  } catch {
    /* ignore */
  }
}

export function previewFilePath(id) {
  if (!/^[a-f0-9]{32}$/.test(id)) return null;
  const file = path.join(previewDir, `${id}.jpg`);
  return file.startsWith(previewDir + path.sep) ? file : null;
}

export async function extractCoverFrame(tools, sourceUrl, dest) {
  if (!tools.ffmpeg) return null;
  const media = await resolvePublicMedia(sourceUrl);
  if (!media) return null;
  let local = null;
  try {
    local = await materializeRemote(media.href);
  } catch {
    return null;
  }
  if (!local) return null;
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  const attempts = [
    ["-y", "-ss", "1", "-i", local, "-frames:v", "1", "-vf", "scale=720:-2", "-q:v", "4", dest],
    ["-y", "-i", local, "-frames:v", "1", "-vf", "scale=720:-2", "-q:v", "4", dest],
  ];
  try {
    for (const args of attempts) {
      try {
        await ffmpegRun(tools, args, 25000);
        if (fs.existsSync(dest) && fs.statSync(dest).size > 32) return dest;
      } catch {
        /* try the next seek */
      }
    }
    return null;
  } finally {
    fs.rmSync(local, { force: true });
  }
}

async function cachePreviewFrame(tools, sourceUrl) {
  sweepPreviews();
  const id = crypto.createHash("sha256").update(sourceUrl).digest("hex").slice(0, 32);
  const dest = previewFilePath(id);
  if (dest && fs.existsSync(dest) && fs.statSync(dest).size > 32) return id;
  const written = await extractCoverFrame(tools, sourceUrl, dest);
  return written ? id : null;
}

async function enrichDirectPreview(info, rawUrl) {
  if (info.duration && info.thumbnail) return info;
  const tools = resolveTools();
  const candidates = [...new Set([rawUrl, info.webpageUrl].filter(Boolean))];
  for (const candidate of candidates) {
    let media = null;
    try {
      media = await resolvePublicMedia(candidate);
    } catch {
      media = null;
    }
    if (!media) continue;
    if (!info.duration) {
      let local = null;
      try {
        local = await materializeRemote(media.href);
      } catch {
        local = null;
      }
      const probed = local ? await probeTarget(tools, local) : null;
      if (local) fs.rmSync(local, { force: true });
      const duration = Number(probed?.format?.duration) || null;
      if (duration) {
        info.duration = duration;
        info.durationLabel = formatTimestamp(Math.max(1, Math.round(duration)));
      }
      const video = (probed?.streams || []).find((stream) => stream.codec_type === "video");
      if (video?.height && Array.isArray(info.qualities) && info.qualities[0]) {
        info.qualities = info.qualities.map((row) => (row.id === "best" ? { ...row, height: video.height } : row));
      }
    }
    if (!info.thumbnail) {
      const id = await cachePreviewFrame(tools, media.href);
      if (id) info.thumbnail = `/api/preview/${id}.jpg`;
    }
    break;
  }
  return info;
}

function probe(tools, file) {
  return new Promise((resolve) => {
    if (!tools.ffprobe) return resolve(null);
    const child = spawn(tools.ffprobe, ["-v", "error", "-show_streams", "-show_format", "-of", "json", file], {
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stdout = "";
    child.stdout.on("data", (c) => {
      stdout += c.toString("utf8");
    });
    child.on("close", () => {
      try {
        resolve(JSON.parse(stdout));
      } catch {
        resolve(null);
      }
    });
    child.on("error", () => resolve(null));
  });
}

function ffmpegRun(tools, args, timeoutMs = 0) {
  return new Promise((resolve, reject) => {
    const child = spawn(tools.ffmpeg, args, { stdio: ["ignore", "ignore", "pipe"], env: toolEnv() });
    let stderr = "";
    const timer = timeoutMs
      ? setTimeout(() => {
          child.kill("SIGKILL");
          const err = new Error("timeout");
          err.code = "timeout";
          reject(err);
        }, timeoutMs)
      : null;
    child.stderr.on("data", (c) => {
      stderr += c.toString("utf8");
    });
    child.on("error", (error) => {
      if (timer) clearTimeout(timer);
      reject(error);
    });
    child.on("close", (code) => {
      if (timer) clearTimeout(timer);
      if (code === 0) resolve();
      else {
        const err = new Error(stderr || "ffmpeg failed");
        err.code = "convert_failed";
        reject(err);
      }
    });
  });
}

function photosVideoReady(info, file) {
  if (!file.toLowerCase().endsWith(".mp4")) return false;
  const streams = info?.streams || [];
  const video = streams.find((s) => s.codec_type === "video");
  const audio = streams.find((s) => s.codec_type === "audio");
  if (!video || video.codec_name !== "h264") return false;
  const tag = String(video.codec_tag_string || "").toLowerCase();
  if (tag && tag !== "avc1") return false;
  if (video.pix_fmt && video.pix_fmt !== "yuv420p" && video.pix_fmt !== "yuvj420p") return false;
  if (audio && audio.codec_name !== "aac") return false;
  const audioTag = String(audio?.codec_tag_string || "").toLowerCase();
  if (audio && audioTag && audioTag !== "mp4a") return false;
  return true;
}

async function transcodePhotosMp4(tools, file, dest, video, audio) {
  const args = ["-y", "-i", file];
  if (video) {
    args.push(
      "-c:v", "libx264",
      "-profile:v", "high",
      "-level", "4.1",
      "-pix_fmt", "yuv420p",
      "-preset", "veryfast",
      "-crf", "20",
      "-tag:v", "avc1",
    );
  } else {
    args.push("-vn");
  }
  if (audio) args.push("-c:a", "aac", "-b:a", "160k", "-ac", "2", "-tag:a", "mp4a");
  else args.push("-an");
  args.push("-movflags", "+faststart", dest);
  await ffmpegRun(tools, args);
}

export async function finalizeOutput({ file, mode, dir, tools, onProgress }) {
  if (!file) {
    const err = new Error("no_output");
    err.code = "failed";
    throw err;
  }
  if (mode === "thumbnail") {
    const ext = path.extname(file).toLowerCase();
    if (ext === ".jpg" || ext === ".jpeg") return file;
    if (ext === ".png") return file;
    if (!tools.ffmpeg) {
      const err = new Error("convert_failed");
      err.code = "convert_failed";
      throw err;
    }
    const dest = path.join(dir, "thumb.jpg");
    onProgress?.({ stage: "converting", percent: 96 });
    await ffmpegRun(tools, ["-y", "-i", file, "-frames:v", "1", dest]);
    return dest;
  }
  if (mode === "audio") {
    if (file.toLowerCase().endsWith(".mp3")) return file;
    if (!tools.ffmpeg) return file;
    const dest = path.join(dir, "audio.mp3");
    onProgress?.({ stage: "converting", percent: 96 });
    await ffmpegRun(tools, ["-y", "-i", file, "-vn", "-c:a", "libmp3lame", "-q:a", "2", dest]);
    return dest;
  }

  if (!tools.ffmpeg) {
    const err = new Error("convert_failed");
    err.code = "convert_failed";
    throw err;
  }

  const info = await probe(tools, file);
  const streams = info?.streams || [];
  const video = streams.find((s) => s.codec_type === "video");
  const audio = streams.find((s) => s.codec_type === "audio");
  const dest = path.join(dir, "final.mp4");
  onProgress?.({ stage: "converting", percent: 94 });

  if (photosVideoReady(info, file)) {
    try {
      const remuxArgs = ["-y", "-i", file, "-c", "copy", "-tag:v", "avc1"];
      if (audio) remuxArgs.push("-tag:a", "mp4a");
      remuxArgs.push("-movflags", "+faststart", dest);
      await ffmpegRun(tools, remuxArgs);
      const remuxed = await probe(tools, dest);
      if (photosVideoReady(remuxed, dest)) return dest;
    } catch {
      /* fall through to a full transcode */
    }
  }

  await transcodePhotosMp4(tools, file, dest, video, audio);
  const checked = await probe(tools, dest);
  if (!photosVideoReady(checked, dest)) {
    const err = new Error("convert_failed");
    err.code = "convert_failed";
    throw err;
  }
  return dest;
}

export function mimeFor(file, mode) {
  const ext = path.extname(file).toLowerCase();
  if (mode === "audio" || ext === ".mp3") return "audio/mpeg";
  if (mode === "thumbnail" || ext === ".png" || ext === ".jpg" || ext === ".jpeg") {
    return ext === ".png" ? "image/png" : "image/jpeg";
  }
  return "video/mp4";
}

export function downloadName(title, file, mode) {
  const ext = mode === "audio" ? ".mp3" : mode === "thumbnail" ? (path.extname(file).toLowerCase() === ".png" ? ".png" : ".jpg") : ".mp4";
  return `${sanitizeFilename(title, "ultra-download")}${ext}`;
}
