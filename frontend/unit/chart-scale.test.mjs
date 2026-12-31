import assert from "node:assert/strict";
import test from "node:test";
import { roundSteps } from "../src/chartScale.ts";

test("lines lie at round values up to the highest one", () => {
  assert.deepEqual(roundSteps(106.3), [50, 100]);
  assert.deepEqual(roundSteps(16.2), [5, 10, 15]);
  assert.deepEqual(roundSteps(89.1), [20, 40, 60, 80]);
  assert.deepEqual(roundSteps(100), [50, 100]);
  assert.deepEqual(roundSteps(1), [0.5, 1]);
  assert.deepEqual(roundSteps(0.3), [0.1, 0.2, 0.3]);
  assert.deepEqual(roundSteps(0.0007), [0.0002, 0.0004, 0.0006]);
});

test("every scale has two to five lines", () => {
  for (let max = 0.0001; max < 1e6; max *= 1.07) {
    const steps = roundSteps(max);
    assert.ok(steps.length >= 2 && steps.length <= 5, `${max}: ${steps}`);
    assert.ok(steps[steps.length - 1] <= max * 1.000001);
  }
});

test("a chart without consumption has no lines", () => {
  for (const max of [0, -1, NaN, Infinity])
    assert.deepEqual(roundSteps(max), []);
});
