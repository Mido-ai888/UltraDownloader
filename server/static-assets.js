import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const publicDir = path.join(root, "public");

const TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".svg": "image/svg+xml",
  ".ttf": "font/ttf",
  ".webmanifest": "application/manifest+json",
};

function embedded() {
  return globalThis.__ULTRA_STATIC__ || {};
}

function safeName(urlPath) {
  const clean = decodeURIComponent(String(urlPath || "/").split("?")[0]);
  if (clean === "/" || clean === "") return "index.html";
  const relative = clean.replace(/^\/+/, "");
  if (!relative || relative.includes("..") || path.isAbsolute(relative)) return null;
  return relative;
}

export function readStatic(urlPath) {
  const name = safeName(urlPath);
  if (!name) return null;
  const disk = path.join(publicDir, name);
  if (disk.startsWith(publicDir + path.sep) && fs.existsSync(disk) && fs.statSync(disk).isFile()) {
    return { body: fs.readFileSync(disk), type: TYPES[path.extname(disk)] || "application/octet-stream", name };
  }
  const packed = embedded()[name];
  if (!packed) return null;
  return {
    body: Buffer.from(packed.body, "base64"),
    type: packed.type || TYPES[path.extname(name)] || "application/octet-stream",
    name,
  };
}

export function sendStatic(req, res, next) {
  if (req.method !== "GET" && req.method !== "HEAD") return next();
  const file = readStatic(req.path);
  if (!file) return next();
  res.setHeader("Content-Type", file.type);
  if (file.name === "sw.js" || file.name === "manifest.json") res.setHeader("Cache-Control", "no-cache");
  if (req.method === "HEAD") return res.end();
  res.end(file.body);
}
