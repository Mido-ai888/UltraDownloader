import { spawn } from "node:child_process";
import express from "express";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ensureRuntimeTools } from "./runtime-tools.js";
import { readStatic, sendStatic } from "./static-assets.js";
import { createJobStore } from "./jobs.js";
import {
  MODES,
  QUALITIES,
  SUBTITLES,
  assertPublicHttpUrl,
  contentDisposition,
  parseTimestamp,
} from "./safety.js";
import crypto from "node:crypto";
import { fetchPublic, getProxyUrl, startEgressProxy } from "./egress.js";
import { classifyError, inspectPlaylist, inspectUrl, previewFilePath, resolveTools } from "./ytdlp.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const publicDir = path.join(root, "public");
function writableDataDir() {
  const preferred = path.join(root, "data", "jobs");
  try {
    fs.mkdirSync(preferred, { recursive: true });
    fs.accessSync(preferred, fs.constants.W_OK);
    return preferred;
  } catch {
    return path.join(os.tmpdir(), "ultra-jobs");
  }
}
const dataDir = writableDataDir();
const port = Number(process.env.PORT) || 43147;

process.env.PATH = `${path.join(process.env.HOME || "", ".deno", "bin")}${path.delimiter}${path.join(process.env.HOME || "", ".local", "bin")}${path.delimiter}${path.join(root, "bin")}${path.delimiter}${process.env.PATH || ""}`;

const app = express();
const jobs = createJobStore(dataDir);
const hits = new Map();
let proxyReady = null;

async function ensureProxy() {
  if (getProxyUrl()) return;
  if (!proxyReady) {
    proxyReady = startEgressProxy().catch((error) => {
      proxyReady = null;
      console.error(`download proxy: ${error.message}`);
      throw error;
    });
  }
  await proxyReady;
  if (!getProxyUrl()) {
    const err = new Error("proxy_unavailable");
    err.code = "failed";
    throw err;
  }
}

function readJobToken(req) {
  return String(req.get("x-job-token") || req.query.token || "");
}

function tokensMatch(left, right) {
  const a = Buffer.from(String(left || ""));
  const b = Buffer.from(String(right || ""));
  if (!a.length || a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

function authorizedJob(req) {
  if (!/^[0-9a-f-]{36}$/i.test(req.params.id)) return { error: [400, "invalid_job"] };
  const job = jobs.getInternal(req.params.id);
  if (!job || !tokensMatch(readJobToken(req), job.token)) return { error: [404, "missing_job"] };
  return { job };
}

app.disable("x-powered-by");
app.use(express.json({ limit: "32kb" }));

function clientIp(req) {
  return req.socket.remoteAddress || "unknown";
}

function rateLimit(key, limit, windowMs) {
  const now = Date.now();
  const row = hits.get(key) || [];
  const recent = row.filter((t) => now - t < windowMs);
  if (recent.length >= limit) {
    hits.set(key, recent);
    return false;
  }
  recent.push(now);
  hits.set(key, recent);
  return true;
}

function sendError(res, status, code) {
  res.status(status).json({ ok: false, error: code });
}

function mapInspectError(error) {
  if (error.code === "invalid_url" || error.code === "blocked_url") return [400, error.code];
  if (error.code === "unresolved_host") return [400, "unresolved_host"];
  if (error.code === "missing_ytdlp") return [503, "missing_ytdlp"];
  if (error.code === "timeout") return [504, "timeout"];
  const code = classifyError(error.stderr || error.message);
  return [422, code];
}

app.get("/api/health", async (_req, res) => {
  try {
    await ensureRuntimeTools();
  } catch (error) {
    console.error(`download tools: ${error.message}`);
  }
  const tools = resolveTools();
  res.json({
    ok: Boolean(tools.ytdlp && tools.ffmpeg && tools.ffprobe),
    ytdlp: Boolean(tools.ytdlp),
    ffmpeg: Boolean(tools.ffmpeg),
    ffprobe: Boolean(tools.ffprobe),
  });
});

ensureRuntimeTools().catch((error) => {
  console.error(`download tools: ${error.message}`);
});

app.post("/api/inspect", async (req, res) => {
  if (!rateLimit(`inspect:${clientIp(req)}`, 12, 60_000)) return sendError(res, 429, "rate_limited");
  try {
    await ensureRuntimeTools();
    await ensureProxy();
    const url = await assertPublicHttpUrl(req.body?.url);
    const playlist = Boolean(req.body?.playlist) || undefined;
    const info = playlist ? await inspectPlaylist(url.href) : await inspectUrl(url.href);
    res.json({ ok: true, info });
  } catch (error) {
    console.error(`inspect: ${error.stderr || error.message}`);
    const [status, code] = mapInspectError(error);
    sendError(res, status, code);
  }
});

function writeDownloadLine(res, payload) {
  res.write(`${JSON.stringify(payload)}\n`);
}

function beginDownloadStream(res) {
  res.status(200);
  res.setHeader("Content-Type", "application/x-ultra-download");
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.flushHeaders?.();
  writeDownloadLine(res, { t: "progress", stage: "downloading", percent: 2 });
}

function streamJobFile(res, job) {
  const resolved = path.resolve(job.file);
  if (!resolved.startsWith(path.resolve(job.dir) + path.sep) || !fs.existsSync(resolved)) {
    writeDownloadLine(res, { t: "error", error: "missing_job" });
    res.end();
    return;
  }
  writeDownloadLine(res, {
    t: "file",
    id: job.id,
    token: job.token,
    filename: job.filename || "download",
    mime: job.mime || "application/octet-stream",
    size: job.size || fs.statSync(resolved).size,
    mode: job.mode || "video",
    title: job.title || "",
  });
  const stream = fs.createReadStream(resolved);
  stream.on("error", () => res.end());
  stream.pipe(res);
  res.on("finish", () => jobs.markServed(job.id));
}

app.post("/api/jobs", async (req, res) => {
  if (!rateLimit(`jobs:${clientIp(req)}`, 8, 60_000)) return sendError(res, 429, "rate_limited");
  let beat = null;
  let unsubscribe = () => {};
  try {
    const url = await assertPublicHttpUrl(req.body?.url);
    const mode = MODES.has(req.body?.mode) ? req.body.mode : "video";
    const quality = QUALITIES.has(String(req.body?.quality || "best")) ? String(req.body.quality || "best") : "best";
    const subtitles = SUBTITLES.has(req.body?.subtitles) ? req.body.subtitles : "none";
    const clipStart = parseTimestamp(req.body?.clipStart || "");
    const clipEnd = parseTimestamp(req.body?.clipEnd || "");
    if (clipStart != null && clipEnd != null && clipEnd <= clipStart) {
      return sendError(res, 400, "invalid_time");
    }
    const title = typeof req.body?.title === "string" ? req.body.title.slice(0, 180) : "download";
    beginDownloadStream(res);
    let lastProgress = { stage: "downloading", percent: 2 };
    beat = setInterval(() => {
      if (!res.writableEnded) writeDownloadLine(res, { t: "progress", ...lastProgress });
    }, 2000);
    await ensureRuntimeTools();
    await ensureProxy();
    const job = jobs.create({
      url: url.href,
      mode,
      quality,
      subtitles: mode === "video" ? subtitles : "none",
      clipStart: mode === "thumbnail" ? null : clipStart,
      clipEnd: mode === "thumbnail" ? null : clipEnd,
      title,
      owner: clientIp(req),
      timeoutMs: 240_000,
    });
    unsubscribe = jobs.subscribe(job.id, (payload) => {
      if (payload.status === "ready" || payload.status === "error") return;
      lastProgress = {
        stage: payload.stage || "downloading",
        percent: Math.max(3, Math.min(95, Math.round(payload.percent || 3))),
      };
      writeDownloadLine(res, { t: "progress", ...lastProgress });
    });
    const done = await jobs.wait(job.id);
    clearInterval(beat);
    beat = null;
    unsubscribe();
    if (!done || done.status !== "ready") {
      writeDownloadLine(res, { t: "error", error: done?.error || "failed" });
      res.end();
      return;
    }
    const ready = jobs.getInternal(job.id);
    if (!ready?.file) {
      writeDownloadLine(res, { t: "error", error: "missing_job" });
      res.end();
      return;
    }
    streamJobFile(res, ready);
  } catch (error) {
    if (beat) clearInterval(beat);
    unsubscribe();
    if (res.headersSent) {
      const code = error.code === "timeout" ? "timeout" : error.code || "failed";
      writeDownloadLine(res, { t: "error", error: code });
      res.end();
      return;
    }
    if (error.code === "rate_limited") return sendError(res, 429, "rate_limited");
    if (error.code === "invalid_time") return sendError(res, 400, "invalid_time");
    if (error.code === "invalid_url" || error.code === "blocked_url" || error.code === "unresolved_host") {
      return sendError(res, 400, error.code);
    }
    console.error(`job: ${error.stderr || error.message}`);
    sendError(res, 500, "failed");
  }
});

app.get("/api/jobs/:id", (req, res) => {
  const access = authorizedJob(req);
  if (access.error) return sendError(res, access.error[0], access.error[1]);
  res.json({ ok: true, job: jobs.get(req.params.id) });
});

app.get("/api/jobs/:id/events", (req, res) => {
  const access = authorizedJob(req);
  if (access.error) return sendError(res, access.error[0], access.error[1]);
  const job = jobs.get(req.params.id);
  if (!job) return sendError(res, 404, "missing_job");
  res.writeHead(200, {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache, no-transform",
    Connection: "keep-alive",
  });
  const send = (payload) => {
    res.write(`data: ${JSON.stringify(payload)}\n\n`);
    if (payload.status === "ready" || payload.status === "error") {
      res.end();
    }
  };
  const unsubscribe = jobs.subscribe(req.params.id, send);
  req.on("close", unsubscribe);
});

app.get("/api/jobs/:id/file", (req, res) => {
  if (!rateLimit(`file:${clientIp(req)}`, 20, 60_000)) return sendError(res, 429, "rate_limited");
  const access = authorizedJob(req);
  if (access.error) return sendError(res, access.error[0], access.error[1]);
  const job = access.job;
  if (job.status !== "ready" || !job.file) return sendError(res, 404, "missing_job");
  const resolved = path.resolve(job.file);
  if (!resolved.startsWith(path.resolve(job.dir) + path.sep)) return sendError(res, 400, "invalid_job");
  if (!fs.existsSync(resolved)) return sendError(res, 404, "missing_job");
  res.setHeader("Content-Type", job.mime || "application/octet-stream");
  res.setHeader("Content-Disposition", contentDisposition(job.filename || "download"));
  res.setHeader("Content-Length", String(job.size || fs.statSync(resolved).size));
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  const stream = fs.createReadStream(resolved);
  stream.on("error", () => {
    if (!res.headersSent) sendError(res, 500, "failed");
    else res.end();
  });
  stream.pipe(res);
  res.on("finish", () => jobs.markServed(job.id));
});

app.get("/api/preview/:name", (req, res) => {
  const id = String(req.params.name || "").replace(/\.jpg$/i, "");
  const file = previewFilePath(id);
  if (!file || !fs.existsSync(file)) return sendError(res, 404, "unavailable");
  res.setHeader("Content-Type", "image/jpeg");
  res.setHeader("Cache-Control", "public, max-age=3600");
  res.setHeader("X-Content-Type-Options", "nosniff");
  fs.createReadStream(file).pipe(res);
});

function thumbRequestHeaders(raw) {
  try {
    const host = new URL(String(raw || "")).hostname.toLowerCase();
    if (host.includes("tiktok") || host.includes("tiktokcdn") || host.includes("musical.ly")) {
      return {
        Referer: "https://www.tiktok.com/",
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
        Accept: "image/jpeg,image/png,image/webp,image/*;q=0.8",
      };
    }
  } catch {
    /* use the default fetch headers */
  }
  return {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    Accept: "image/jpeg,image/png,image/webp,image/*;q=0.8",
  };
}

async function jpegThumbnail(buffer, type) {
  const mime = String(type || "").split(";")[0].trim().toLowerCase();
  if (mime === "image/jpeg" || mime === "image/png") return { body: buffer, type: mime };
  await ensureRuntimeTools();
  const tools = resolveTools();
  if (!tools.ffmpeg) return null;
  const input = path.join(os.tmpdir(), `ultra-thumb-${crypto.randomBytes(6).toString("hex")}`);
  const output = `${input}.jpg`;
  fs.writeFileSync(input, buffer);
  try {
    await new Promise((resolve, reject) => {
      const child = spawn(tools.ffmpeg, ["-y", "-i", input, "-frames:v", "1", "-q:v", "3", output], {
        stdio: ["ignore", "ignore", "pipe"],
      });
      child.on("error", reject);
      child.on("close", (code) => (code === 0 ? resolve() : reject(new Error("convert_failed"))));
    });
    return { body: fs.readFileSync(output), type: "image/jpeg" };
  } finally {
    fs.rmSync(input, { force: true });
    fs.rmSync(output, { force: true });
  }
}

app.get("/api/thumb", async (req, res) => {
  if (!rateLimit(`thumb:${clientIp(req)}`, 30, 60_000)) return sendError(res, 429, "rate_limited");
  try {
    const src = String(req.query.src || "");
    const fetched = await fetchPublic(src, {
      maxBytes: 6 * 1024 * 1024,
      maxLength: 8192,
      headers: thumbRequestHeaders(src),
    });
    if (fetched.status < 200 || fetched.status >= 300) return sendError(res, 404, "unavailable");
    const type = String(fetched.headers["content-type"] || "");
    const jpegMagic = fetched.body.length > 3 && fetched.body[0] === 0xff && fetched.body[1] === 0xd8;
    const pngMagic = fetched.body.length > 8 && fetched.body[0] === 0x89 && fetched.body[1] === 0x50;
    if (!type.startsWith("image/") && !jpegMagic && !pngMagic) return sendError(res, 415, "unsupported");
    const ready = jpegMagic
      ? { body: fetched.body, type: "image/jpeg" }
      : pngMagic
        ? { body: fetched.body, type: "image/png" }
        : await jpegThumbnail(fetched.body, type);
    if (!ready) return sendError(res, 415, "unsupported");
    res.setHeader("Content-Type", ready.type);
    res.setHeader("Cache-Control", "public, max-age=3600");
    res.setHeader("X-Content-Type-Options", "nosniff");
    res.send(ready.body);
  } catch (error) {
    if (error.code === "too_large") return sendError(res, 413, "too_large");
    sendError(res, 400, "invalid_url");
  }
});

app.use(sendStatic);

app.get("*", (_req, res) => {
  const file = readStatic("/");
  if (!file) return res.status(500).json({ ok: false, error: "failed" });
  res.setHeader("Content-Type", file.type);
  res.end(file.body);
});

export { app };

export async function startServer() {
  try {
    await ensureProxy();
  } catch (error) {
    console.error(`download proxy: ${error.message}`);
  }
  ensureRuntimeTools().catch((error) => {
    console.error(`download tools: ${error.message}`);
  });
  app.listen(port, "0.0.0.0", () => {
    const tools = resolveTools();
    console.log(`Ultra Downloader Web on http://127.0.0.1:${port}`);
    console.log(`yt-dlp=${tools.ytdlp || "missing"} ffmpeg=${tools.ffmpeg || "missing"}`);
  });
}

