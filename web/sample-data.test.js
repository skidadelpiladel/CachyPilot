import test from "node:test";
import assert from "node:assert/strict";
import { getTotal, sampleSnapshot } from "./sample-data.js";

test("sample data is deterministic and includes each package source", () => {
  assert.deepEqual(sampleSnapshot.sources.map((source) => source.id), ["pacman", "aur", "flatpak"]);
  assert.equal(getTotal(sampleSnapshot), 16);
  assert.equal(sampleSnapshot.sources[2].status, "unavailable");
});
