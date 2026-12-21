import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const html = await readFile(new URL("./index.html", import.meta.url), "utf8");

test("landing page explains the native app and links real project destinations", () => {
  assert.match(html, /CachyOS users track available system updates/);
  assert.match(html, /No downloadable release is available yet/);
  assert.match(html, /Package target: Arch Linux and CachyOS/);
  assert.match(html, /github\.com\/skidadelpiladel\/CachyPilot\/releases/);
  assert.match(html, /id="features"/);
  assert.match(html, /id="download"/);
  assert.match(html, /id="docs"/);
  assert.match(html, /id="project"/);
  assert.doesNotMatch(html, /Simulate check|id="check-button"|WEB DEMO/);
  for (const href of ["styles.css", "#features", "#download", "#docs", "#project"]) {
    assert.ok(html.includes(`href="${href}"`), `missing link: ${href}`);
  }
  assert.match(html, /name="viewport"/);
  assert.match(html, /aria-label="Main navigation"/);
});
