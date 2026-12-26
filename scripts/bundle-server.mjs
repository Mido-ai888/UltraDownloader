import { build } from "esbuild";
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
};

function walk(dir, prefix = "") {
  const out = {};
  for (const name of fs.readdirSync(dir)) {
    const full = path.join(dir, name);
    const relative = prefix ? `${prefix}/${name}` : name;
    if (fs.statSync(full).isDirectory()) Object.assign(out, walk(full, relative));
    else {
      out[relative] = {
        type: TYPES[path.extname(name)] || "application/octet-stream",
        body: fs.readFileSync(full).toString("base64"),
      };
    }
  }
  return out;
}

const assets = walk(publicDir);
const banner = `globalThis.__ULTRA_STATIC__ = ${JSON.stringify(assets)};`;

await build({
  entryPoints: [path.join(root, "server/hosted.js")],
  bundle: true,
  platform: "node",
  format: "esm",
  outfile: path.join(root, "server.js"),
  external: ["express"],
  banner: { js: banner },
  logLevel: "info",
});
