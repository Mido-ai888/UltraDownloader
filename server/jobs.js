import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { getProxyUrl } from "./egress.js";
import { assertPublicHttpUrl } from "./safety.js";
import {
  buildDownloadArgs,
  classifyError,
  downloadName,
  extractCoverFrame,
  finalizeOutput,
  mimeFor,
  pickOutputFile,
  resolveTools,
  runDownload,
} from "./ytdlp.js";

const JOB_TTL_MS = 20 * 60 * 1000;
const AFTER_SERVE_MS = 15 * 60 * 1000;
const MAX_CONCURRENT = 1;
const MAX_OPEN_JOBS = 4;
const MAX_OPEN_PER_OWNER = 2;
const MAX_FILE_BYTES = 250 * 1024 * 1024;

export function createJobStore(dataDir) {
  fs.mkdirSync(dataDir, { recursive: true });
  const jobs = new Map();
  let active = 0;
  const queue = [];

  function snapshot(job) {
    return {
      id: job.id,
      status: job.status,
      stage: job.stage,
      percent: job.percent,
      speed: job.speed,
      eta: job.eta,
      error: job.error,
      title: job.title,
      filename: job.filename,
      mime: job.mime,
      size: job.size,
      mode: job.mode,
      quality: job.quality,
    };
  }

  function emit(job) {
    const payload = snapshot(job);
    for (const listener of job.listeners) listener(payload);
  }

  function removeJob(id) {
    const job = jobs.get(id);
    if (!job) return;
    jobs.delete(id);
    fs.rm(job.dir, { recursive: true, force: true }, () => {});
  }

  function pump() {
    while (active < MAX_CONCURRENT && queue.length) {
      const job = queue.shift();
      if (!job || job.status === "cancelled") continue;
      active += 1;
      runJob(job).finally(() => {
        active -= 1;
        pump();
      });
    }
  }

  async function runJob(job) {
    const tools = resolveTools();
    job.status = "running";
    job.stage = "downloading";
    job.percent = 1;
    emit(job);
    try {
      if (!tools.ytdlp) {
        const err = new Error("missing_ytdlp");
        err.code = "missing_ytdlp";
        throw err;
      }
      if (!getProxyUrl()) {
        const err = new Error("proxy_unavailable");
        err.code = "failed";
        throw err;
      }
      const checked = await assertPublicHttpUrl(job.options.url);
      job.options.url = checked.href;
      const args = buildDownloadArgs({ ...job.options, outDir: job.dir, tools });
      await runDownload({
        args,
        tools,
        timeoutMs: job.options.timeoutMs,
        onProgress: (progress) => {
          job.stage = progress.stage || job.stage;
          if (typeof progress.percent === "number") job.percent = progress.percent;
          job.speed = progress.speed;
          job.eta = progress.eta;
          emit(job);
        },
      });
      job.stage = "converting";
      job.percent = Math.max(job.percent, 92);
      emit(job);
      let picked = pickOutputFile(job.dir, job.mode);
      if (!picked && job.mode === "thumbnail") {
        picked = await extractCoverFrame(tools, job.options.url, path.join(job.dir, "thumb.jpg"));
      }
      const finalFile = await finalizeOutput({
        file: picked,
        mode: job.mode,
        dir: job.dir,
        tools,
        onProgress: (progress) => {
          job.stage = progress.stage || "converting";
          if (typeof progress.percent === "number") job.percent = progress.percent;
          emit(job);
        },
      });
      const stat = fs.statSync(finalFile);
      if (stat.size > MAX_FILE_BYTES) {
        const err = new Error("too_large");
        err.code = "too_large";
        throw err;
      }
      job.file = finalFile;
      job.size = stat.size;
      job.mime = mimeFor(finalFile, job.mode);
      job.filename = downloadName(job.title, finalFile, job.mode);
      job.status = "ready";
      job.stage = "ready";
      job.percent = 100;
      job.readyAt = Date.now();
      emit(job);
    } catch (error) {
      job.status = "error";
      job.stage = "error";
      job.error = error.code || classifyError(error.stderr || error.message);
      emit(job);
    }
  }

  function openCounts(owner) {
    let total = 0;
    let mine = 0;
    for (const job of jobs.values()) {
      if (job.status !== "queued" && job.status !== "running") continue;
      total += 1;
      if (owner && job.owner === owner) mine += 1;
    }
    return { total, mine };
  }

  function create(options) {
    const owner = options.owner || "unknown";
    const open = openCounts(owner);
    if (open.total >= MAX_OPEN_JOBS || open.mine >= MAX_OPEN_PER_OWNER) {
      const err = new Error("rate_limited");
      err.code = "rate_limited";
      throw err;
    }
    const id = crypto.randomUUID();
    const token = crypto.randomBytes(24).toString("hex");
    const dir = path.join(dataDir, id);
    fs.mkdirSync(dir, { recursive: true });
    const job = {
      id,
      token,
      dir,
      owner,
      options,
      title: options.title || "download",
      mode: options.mode,
      quality: options.quality,
      status: "queued",
      stage: "queued",
      percent: 0,
      speed: null,
      eta: null,
      error: null,
      file: null,
      filename: null,
      mime: null,
      size: null,
      createdAt: Date.now(),
      readyAt: null,
      servedAt: null,
      listeners: new Set(),
    };
    jobs.set(id, job);
    queue.push(job);
    pump();
    return snapshot(job);
  }

  function get(id) {
    const job = jobs.get(id);
    return job ? snapshot(job) : null;
  }

  function wait(id) {
    return new Promise((resolve) => {
      const job = jobs.get(id);
      if (!job) return resolve(null);
      if (job.status === "ready" || job.status === "error") return resolve(snapshot(job));
      const listener = (payload) => {
        if (payload.status === "ready" || payload.status === "error") {
          job.listeners.delete(listener);
          resolve(payload);
        }
      };
      job.listeners.add(listener);
    });
  }

  function getInternal(id) {
    return jobs.get(id) || null;
  }

  function subscribe(id, listener) {
    const job = jobs.get(id);
    if (!job) return () => {};
    job.listeners.add(listener);
    listener(snapshot(job));
    return () => job.listeners.delete(listener);
  }

  function markServed(id) {
    const job = jobs.get(id);
    if (!job) return;
    job.servedAt = Date.now();
  }

  function sweep() {
    const now = Date.now();
    for (const job of jobs.values()) {
      const age = now - job.createdAt;
      const servedAge = job.servedAt ? now - job.servedAt : 0;
      if (job.servedAt && servedAge > AFTER_SERVE_MS) removeJob(job.id);
      else if (age > JOB_TTL_MS) removeJob(job.id);
    }
  }

  const timer = setInterval(sweep, 30_000);
  timer.unref?.();

  function wipe() {
    for (const id of [...jobs.keys()]) removeJob(id);
    fs.rm(dataDir, { recursive: true, force: true }, () => {});
    fs.mkdirSync(dataDir, { recursive: true });
  }

  fs.mkdirSync(dataDir, { recursive: true });

  return { create, get, getInternal, subscribe, markServed, sweep, snapshot, wait };
}
