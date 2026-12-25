import assert from "node:assert/strict";
import test from "node:test";
import { readWorkspaceRoute, workspaceHash } from "../src/workspaceRoute.ts";

test("navigation preserves the active meter and its settings on reload", (t) => {
  const location = { hash: "" };
  Object.defineProperty(globalThis, "window", {
    value: { location },
    configurable: true,
  });
  t.after(() => {
    delete globalThis.window;
  });
  for (const [tab, meter, settings, hash] of [
    ["overview", "", false, "#/overview"],
    ["device", "", false, "#/cameras"],
    ["settings", "", false, "#/settings"],
    ["meter", "meter-3", false, "#/meters/meter-3"],
    ["meter", "meter-3", true, "#/meters/meter-3/settings"],
  ]) {
    location.hash = workspaceHash(tab, meter, settings, false);
    assert.equal(location.hash, hash);
    assert.deepEqual(readWorkspaceRoute(), {
      tab,
      meter,
      settings,
      calibration: settings,
    });
  }
  location.hash = "#/meters/meter-3/settings/reading-setup";
  assert.equal(readWorkspaceRoute().calibration, true);
  assert.equal(workspaceHash("meter", "", true, true), "#/overview");
  location.hash = "#/meters/";
  assert.equal(readWorkspaceRoute().tab, "overview");
});
