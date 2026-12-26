import test from "node:test";
import assert from "node:assert/strict";
import {
  parseHttpUrl,
  isPrivateIp,
  parseTimestamp,
  formatTimestamp,
  sanitizeFilename,
  contentDisposition,
} from "../server/safety.js";
import { isDirectMedia } from "../server/ytdlp.js";
import { fetchPublic, pinPublicHost, startEgressProxy } from "../server/egress.js";
import { createJobStore } from "../server/jobs.js";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

test("accepts public http(s) URLs", () => {
  const url = parseHttpUrl("https://www.youtube.com/watch?v=jNQXAC9IVRw");
  assert.equal(url.hostname, "www.youtube.com");
});

test("rejects non-http schemes and local hosts", () => {
  assert.throws(() => parseHttpUrl("file:///etc/passwd"), /invalid_url/);
  assert.throws(() => parseHttpUrl("javascript:alert(1)"), /invalid_url/);
  assert.throws(() => parseHttpUrl("http://localhost/video"), /blocked_url/);
  assert.throws(() => parseHttpUrl("https://user:pass@example.com/a"), /invalid_url/);
});

test("classifies private addresses", () => {
  assert.equal(isPrivateIp("127.0.0.1"), true);
  assert.equal(isPrivateIp("10.0.0.8"), true);
  assert.equal(isPrivateIp("192.168.1.9"), true);
  assert.equal(isPrivateIp("172.16.0.2"), true);
  assert.equal(isPrivateIp("169.254.1.1"), true);
  assert.equal(isPrivateIp("8.8.8.8"), false);
  assert.equal(isPrivateIp("::1"), true);
  assert.equal(isPrivateIp("::ffff:127.0.0.1"), true);
});

test("parses clip timestamps", () => {
  assert.equal(parseTimestamp("00:15"), 15);
  assert.equal(parseTimestamp("01:30"), 90);
  assert.equal(parseTimestamp("1:02:03"), 3723);
  assert.equal(parseTimestamp(""), null);
  assert.throws(() => parseTimestamp("99:99"), /invalid_time/);
  assert.equal(formatTimestamp(90), "01:30");
});

test("recognizes direct media links", () => {
  assert.equal(isDirectMedia("video/mp4", "https://cdn.example/file"), true);
  assert.equal(isDirectMedia("application/octet-stream", "https://cdn.example/clip.mp4"), true);
  assert.equal(isDirectMedia("text/html", "https://cdn.example/watch"), false);
});

test("refuses private download targets", async () => {
  await assert.rejects(() => pinPublicHost("127.0.0.1"), /blocked_url/);
  await assert.rejects(() => fetchPublic("http://127.0.0.1/secret"), /blocked_url/);
  await assert.rejects(() => fetchPublic("http://localhost/thumb.jpg"), /blocked_url/);
});

test("caps how many downloads can wait at once", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ultra-jobs-"));
  const proxy = await startEgressProxy();
  const store = createJobStore(dir);
  try {
    for (let i = 0; i < 2; i += 1) {
      store.create({
        url: "https://download.samplelib.com/mp4/sample-5s.mp4",
        mode: "video",
        quality: "best",
        title: "clip",
        owner: "a",
      });
    }
    assert.throws(
      () => store.create({
        url: "https://download.samplelib.com/mp4/sample-5s.mp4",
        mode: "video",
        quality: "best",
        title: "clip",
        owner: "a",
      }),
      /rate_limited/,
    );
  } finally {
    proxy.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("sanitizes download names and headers", () => {
  assert.equal(sanitizeFilename('a/b:"c"'), "a b c");
  const header = contentDisposition("مقطع تجريبي.mp4");
  assert.match(header, /attachment;/);
  assert.match(header, /filename\*=UTF-8''/);
});
