import test from "node:test";
import assert from "node:assert/strict";

test("the demo check stays focusable and rejects repeat activation while busy", async () => {
  const elements = new Map();
  const timers = [];
  globalThis.location = { hash: "" };
  globalThis.document = {
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, {
        style: {},
        attributes: new Map(),
        setAttribute(name, value) { this.attributes.set(name, value); },
        addEventListener(_event, handler) { this.click = handler; },
      });
      return elements.get(selector);
    },
    querySelectorAll: () => [],
  };
  globalThis.window = {
    addEventListener() {},
    setTimeout(handler) { timers.push(handler); },
  };

  await import("./app.js");
  const button = elements.get("#check-button");
  button.click();
  assert.ok(!button.disabled);
  assert.equal(button.attributes.get("aria-disabled"), "true");
  button.click();
  assert.equal(timers.length, 1);
  timers.shift()();
  assert.equal(button.attributes.get("aria-disabled"), "false");
  assert.equal(button.textContent, "Simulate check");
});
