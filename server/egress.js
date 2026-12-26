import dns from "node:dns/promises";
import http from "node:http";
import https from "node:https";
import net from "node:net";
import { assertPublicHttpUrl, isPrivateIp, parseHttpUrl } from "./safety.js";

const MAX_HOPS = 5;
let proxyUrl = "";

export function setProxyUrl(url) {
  proxyUrl = url || "";
}

export function getProxyUrl() {
  return proxyUrl;
}

export function egressEnv(extra = {}) {
  const env = { ...process.env, ...extra };
  if (proxyUrl) {
    env.http_proxy = proxyUrl;
    env.https_proxy = proxyUrl;
    env.HTTP_PROXY = proxyUrl;
    env.HTTPS_PROXY = proxyUrl;
    env.NO_PROXY = "";
    env.no_proxy = "";
  }
  return env;
}

function hostName(hostname) {
  return String(hostname || "").replace(/^\[|\]$/g, "");
}

function blockedError() {
  const err = new Error("blocked_url");
  err.code = "blocked_url";
  return err;
}

export async function pinPublicHost(hostname) {
  const host = hostName(hostname).toLowerCase();
  parseHttpUrl(`https://${host.includes(":") ? `[${host}]` : host}/`);
  if (net.isIP(host)) {
    if (isPrivateIp(host)) throw blockedError();
    return { address: host, family: net.isIP(host) };
  }
  let records;
  try {
    records = await dns.lookup(host, { all: true, verbatim: true });
  } catch {
    const err = new Error("unresolved_host");
    err.code = "unresolved_host";
    throw err;
  }
  if (!records.length || records.some((row) => isPrivateIp(row.address))) throw blockedError();
  return { address: records[0].address, family: records[0].family };
}

function pinnedLookup(hostname, options, callback) {
  pinPublicHost(hostname)
    .then((pinned) => {
      if (options?.all) callback(null, [{ address: pinned.address, family: pinned.family }]);
      else callback(null, pinned.address, pinned.family);
    })
    .catch((error) => callback(error));
}

function requestPinned(url, { method, timeoutMs, headers }) {
  return new Promise((resolve, reject) => {
    const lib = url.protocol === "https:" ? https : http;
    const req = lib.request(
      {
        protocol: url.protocol,
        hostname: hostName(url.hostname),
        port: url.port || (url.protocol === "https:" ? 443 : 80),
        path: `${url.pathname}${url.search}`,
        method,
        headers: {
          "User-Agent": "UltraDownloaderWeb/1.0",
          Host: url.host,
          ...headers,
        },
        lookup: pinnedLookup,
        servername: hostName(url.hostname),
      },
      resolve,
    );
    const timer = setTimeout(() => {
      req.destroy(Object.assign(new Error("timeout"), { code: "timeout" }));
    }, timeoutMs);
    req.on("error", (error) => {
      clearTimeout(timer);
      reject(error);
    });
    req.on("close", () => clearTimeout(timer));
    req.end();
  });
}

async function readLimited(stream, maxBytes) {
  const chunks = [];
  let size = 0;
  for await (const chunk of stream) {
    size += chunk.length;
    if (size > maxBytes) {
      stream.destroy();
      const err = new Error("too_large");
      err.code = "too_large";
      throw err;
    }
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

export async function fetchPublic(raw, { method = "GET", timeoutMs = 12000, maxBytes = 6 * 1024 * 1024, headers = {}, maxLength = 2048 } = {}) {
  let current = await assertPublicHttpUrl(raw, maxLength);
  for (let hop = 0; hop <= MAX_HOPS; hop += 1) {
    const response = await requestPinned(current, { method, timeoutMs, headers });
    const status = response.statusCode || 0;
    if (status >= 300 && status < 400) {
      response.resume();
      const location = response.headers.location;
      if (!location || hop === MAX_HOPS) throw blockedError();
      current = await assertPublicHttpUrl(new URL(location, current.href).href, maxLength);
      continue;
    }
    const body = method === "HEAD" ? Buffer.alloc(0) : await readLimited(response, maxBytes);
    if (method === "HEAD") response.resume();
    return {
      status,
      headers: response.headers,
      body,
      url: current,
    };
  }
  throw blockedError();
}

function allowedPort(port, protocol) {
  const value = Number(port) || (protocol === "https:" ? 443 : 80);
  return value === 80 || value === 443;
}

function splitConnectTarget(value) {
  const raw = String(value || "");
  if (raw.startsWith("[")) {
    const end = raw.indexOf("]");
    const host = raw.slice(1, end);
    const port = raw.slice(end + 2) || "443";
    return { host, port };
  }
  const idx = raw.lastIndexOf(":");
  if (idx === -1) return { host: raw, port: "443" };
  return { host: raw.slice(0, idx), port: raw.slice(idx + 1) };
}

export function startEgressProxy() {
  const server = http.createServer((req, res) => {
    handleProxyHttp(req, res).catch(() => {
      if (!res.headersSent) res.writeHead(403);
      res.end();
    });
  });

  server.on("connect", (req, socket, head) => {
    handleProxyConnect(req, socket, head).catch(() => {
      socket.end("HTTP/1.1 403 Forbidden\r\n\r\n");
    });
  });

  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const url = `http://127.0.0.1:${address.port}`;
      setProxyUrl(url);
      resolve({ url, close: () => server.close() });
    });
  });
}

async function handleProxyHttp(req, res) {
  const target = await assertPublicHttpUrl(req.url);
  if (!allowedPort(target.port, target.protocol)) throw blockedError();
  const upstream = await requestPinned(target, {
    method: req.method || "GET",
    timeoutMs: 30000,
    headers: filterRequestHeaders(req.headers),
  });
  res.writeHead(upstream.statusCode || 502, filterResponseHeaders(upstream.headers));
  upstream.pipe(res);
}

async function handleProxyConnect(req, socket, head) {
  const { host, port } = splitConnectTarget(req.url);
  if (!allowedPort(port, "https")) throw blockedError();
  const pinned = await pinPublicHost(host);
  await new Promise((resolve, reject) => {
    const upstream = net.connect(Number(port), pinned.address, () => {
      socket.write("HTTP/1.1 200 Connection Established\r\n\r\n");
      if (head?.length) upstream.write(head);
      upstream.pipe(socket);
      socket.pipe(upstream);
      resolve();
    });
    upstream.on("error", reject);
    socket.on("error", reject);
  });
}

function filterRequestHeaders(headers) {
  const out = {};
  for (const [key, value] of Object.entries(headers)) {
    const name = key.toLowerCase();
    if (["host", "proxy-connection", "connection", "keep-alive", "transfer-encoding", "upgrade"].includes(name)) continue;
    out[key] = value;
  }
  return out;
}

function filterResponseHeaders(headers) {
  const out = {};
  for (const [key, value] of Object.entries(headers)) {
    const name = key.toLowerCase();
    if (["connection", "keep-alive", "transfer-encoding", "proxy-authenticate", "proxy-authorization"].includes(name)) continue;
    out[key] = value;
  }
  return out;
}
