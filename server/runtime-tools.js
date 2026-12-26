import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";

const TOOL_DIR = path.join(os.tmpdir(), "ultra-bin");

function executable(file) {
  try {
    fs.accessSync(file, fs.constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

function whichOnPath(cmd) {
  const parts = [
    "/usr/local/bin",
    "/usr/bin",
    path.join(process.env.HOME || "", ".local", "bin"),
    TOOL_DIR,
    ...(process.env.PATH || "").split(path.delimiter),
  ];
  for (const dir of parts) {
    if (dir && executable(path.join(dir, cmd))) return path.join(dir, cmd);
  }
  return null;
}

function runs(bin, args) {
  const result = spawnSync(bin, args, { encoding: "utf8", timeout: 20000 });
  return result.status === 0;
}

async function download(url, dest) {
  const response = await fetch(url, { redirect: "follow" });
  if (!response.ok || !response.body) throw new Error(`download failed: ${response.status}`);
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  const tmp = `${dest}.part`;
  await pipeline(Readable.fromWeb(response.body), fs.createWriteStream(tmp));
  const size = fs.statSync(tmp).size;
  if (size < 1_000_000) {
    fs.rmSync(tmp, { force: true });
    throw new Error("download was too small");
  }
  fs.renameSync(tmp, dest);
  fs.chmodSync(dest, 0o755);
}

let pending = null;

export function toolDir() {
  return TOOL_DIR;
}

export function ensureRuntimeTools() {
  if (!pending) {
    pending = installTools().catch((error) => {
      pending = null;
      error.code = "missing_ytdlp";
      throw error;
    });
  }
  return pending;
}

async function installTools() {
  fs.mkdirSync(TOOL_DIR, { recursive: true });
  fs.mkdirSync(path.join(os.tmpdir(), "ultra-ytdlp"), { recursive: true });
  const arm = process.arch === "arm64";
  const ytDlp = path.join(TOOL_DIR, "yt-dlp");
  const ffmpeg = path.join(TOOL_DIR, "ffmpeg");
  const ffprobe = path.join(TOOL_DIR, "ffprobe");

  const systemYtDlp = whichOnPath("yt-dlp");
  if (!systemYtDlp || !runs(systemYtDlp, ["--version"])) {
    if (!executable(ytDlp) || !runs(ytDlp, ["--version"])) {
      const asset = arm ? "yt-dlp_linux_aarch64" : "yt-dlp_linux";
      await download(`https://github.com/yt-dlp/yt-dlp/releases/latest/download/${asset}`, ytDlp);
    }
    if (!runs(ytDlp, ["--version"])) throw new Error("yt-dlp did not start");
  }

  const systemFfmpeg = whichOnPath("ffmpeg");
  const systemFfprobe = whichOnPath("ffprobe");
  const haveFfmpeg = Boolean(systemFfmpeg && runs(systemFfmpeg, ["-version"]));
  const haveFfprobe = Boolean(systemFfprobe && runs(systemFfprobe, ["-version"]));
  if (!haveFfmpeg || !haveFfprobe) {
    const suffix = arm ? "linux-arm64" : "linux-x64";
    const jobs = [];
    if (!haveFfmpeg && (!executable(ffmpeg) || !runs(ffmpeg, ["-version"]))) {
      jobs.push(download(`https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-${suffix}`, ffmpeg));
    }
    if (!haveFfprobe && (!executable(ffprobe) || !runs(ffprobe, ["-version"]))) {
      jobs.push(download(`https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffprobe-${suffix}`, ffprobe));
    }
    await Promise.all(jobs);
    if (!haveFfmpeg && !runs(ffmpeg, ["-version"])) throw new Error("ffmpeg did not start");
    if (!haveFfprobe && !runs(ffprobe, ["-version"])) throw new Error("ffprobe did not start");
  }

  process.env.PATH = `${TOOL_DIR}${path.delimiter}${process.env.PATH || ""}`;
  process.env.TMPDIR = os.tmpdir();
  process.env.XDG_CACHE_HOME = path.join(os.tmpdir(), "ultra-cache");
  try {
    if (process.env.HOME) fs.accessSync(process.env.HOME, fs.constants.W_OK);
    else process.env.HOME = os.tmpdir();
  } catch {
    process.env.ULTRA_ORIG_HOME = process.env.HOME || "";
    process.env.HOME = os.tmpdir();
  }
  return TOOL_DIR;
}
