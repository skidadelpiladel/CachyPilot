import test from "node:test";
import assert from "node:assert/strict";
import { access, readFile } from "node:fs/promises";
import { getTotal, sampleSnapshot } from "./demo/sample-data.js";

const page = new URL("./index.html", import.meta.url);
const html = await readFile(page, "utf8");
const release = "https://github.com/skidadelpiladel/CachyPilot/releases";
const tag = "v0.1.1-beta.1";
const filename = "cachypilot-0.1.1beta1-1-any.pkg.tar.zst";
const packageUrl = `${release}/download/${tag}/${filename}`;

test("landing page points to the exact published beta, checksum, and notes", () => {
  assert.ok(html.includes(`class="button primary" href="${packageUrl}"`));
  assert.ok(html.includes(`href="${packageUrl}.sha256"`));
  assert.ok(html.includes(`href="${release}/tag/${tag}"`));
  assert.match(html, /60,726 bytes/);
  assert.match(html, /physical desktop smoke test.*pending/);
  assert.doesNotMatch(html, /is not published yet|0\.1\.0|releases\/latest/);
});

test("local links resolve and screenshots describe the actual app", async () => {
  for (const [, url] of html.matchAll(/(?:href|src)="([^"]+)"/g)) {
    if (url.startsWith("#")) {
      assert.ok(html.includes(`id="${url.slice(1)}"`), `missing anchor ${url}`);
    } else if (!URL.canParse(url)) {
      await access(new URL(url.endsWith("/") ? url + "index.html" : url, page));
    }
  }
  assert.equal([...html.matchAll(/<img [^>]+ alt="[^"]+"/g)].length, 4);
  assert.match(html, /illustrative sample data/);
  assert.match(html, /Upcoming desktop UI preview · sample data · not in Beta 1/);
  const previews = [...html.matchAll(/<a class="screenshot" href="([^"]+)"[^>]*>\s*<img src="([^"]+)" width="(\d+)" height="(\d+)"/g)];
  assert.equal(previews.length, 4);
  for (const [, href, src, width, height] of previews) {
    assert.equal(href, src);
    const png = await readFile(new URL(src, page));
    assert.equal(png.readUInt32BE(16), Number(width), src);
    assert.equal(png.readUInt32BE(20), Number(height), src);
  }
});

test("demo sample data is deterministic and includes an unavailable source", () => {
  assert.deepEqual(sampleSnapshot.sources.map((source) => source.id), ["pacman", "aur", "flatpak"]);
  assert.equal(getTotal(sampleSnapshot), 16);
  assert.equal(sampleSnapshot.sources[2].status, "unavailable");
});
