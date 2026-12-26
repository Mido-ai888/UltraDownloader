import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const binDir = path.join(root, "bin");

function which(cmd) {
  const extra = [
    path.join(process.env.HOME || "", ".local", "bin"),
    binDir,
    "/usr/local/bin",
    "/usr/bin",
  ];
  const parts = [...extra, ...(process.env.PATH || "").split(path.delimiter)];
  for (const dir of parts) {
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

function run(cmd, args, opts = {}) {
  return spawnSync(cmd, args, { encoding: "utf8", ...opts });
}

function ensureYtDlp() {
  const existing = which("yt-dlp");
  if (existing) {
    const ver = run(existing, ["--version"]);
    console.log(`yt-dlp: ${existing} (${(ver.stdout || "").trim() || "ok"})`);
    return existing;
  }

  console.log("yt-dlp not found; installing…");
  const pip = run("python3", ["-m", "pip", "install", "--user", "-U", "yt-dlp"], {
    stdio: "inherit",
  });
  if (pip.status === 0 && which("yt-dlp")) {
    console.log(`yt-dlp installed: ${which("yt-dlp")}`);
    return which("yt-dlp");
  }

  fs.mkdirSync(binDir, { recursive: true });
  const dest = path.join(binDir, "yt-dlp");
  const url = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux";
  const curl = run("curl", ["-fsSL", "-o", dest, url], { stdio: "inherit" });
  if (curl.status !== 0) {
    console.error("Failed to install yt-dlp.");
    process.exitCode = 1;
    return null;
  }
  fs.chmodSync(dest, 0o755);
  console.log(`yt-dlp downloaded: ${dest}`);
  return dest;
}

function ensureTool(name) {
  const found = which(name);
  if (found) {
    console.log(`${name}: ${found}`);
    return found;
  }
  console.warn(`${name} was not found on PATH. Video merge, MP3 conversion, and clipping need ffmpeg.`);
  return null;
}

function ensureDeno() {
  const existing = which("deno") || (fs.existsSync(path.join(process.env.HOME || "", ".deno", "bin", "deno"))
    ? path.join(process.env.HOME, ".deno", "bin", "deno")
    : null);
  if (existing) {
    console.log(`deno: ${existing}`);
    return existing;
  }
  console.log("deno not found; installing the JavaScript runtime yt-dlp uses for YouTube…");
  const install = run("sh", ["-c", "curl -fsSL https://deno.land/install.sh | sh"], { stdio: "inherit" });
  const dest = path.join(process.env.HOME || "", ".deno", "bin", "deno");
  if (install.status === 0 && fs.existsSync(dest)) {
    console.log(`deno installed: ${dest}`);
    return dest;
  }
  console.warn("deno was not installed. Some YouTube formats may be missing.");
  return null;
}

ensureYtDlp();
ensureTool("ffmpeg");
ensureTool("ffprobe");
ensureDeno();
run("python3", ["-m", "pip", "install", "--user", "-U", "curl_cffi"], { stdio: "inherit" });
