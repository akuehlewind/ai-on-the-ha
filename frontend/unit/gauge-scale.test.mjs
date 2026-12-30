import assert from "node:assert/strict";
import test from "node:test";
import {
  addMark,
  angleTo,
  commonScale,
  radiusOf,
  turnScale,
} from "../src/gaugeScale.ts";

const size = { width: 800, height: 600 };
const near = (value, expected) =>
  assert.ok(Math.abs(value - expected) < 1e-6, `${value} is not ${expected}`);

test("turning a photo turns the scale with it", () => {
  const scale = commonScale({ x: 300, y: 250, radius: 200 }, size);
  const turned = turnScale(scale, 1, size);
  assert.deepEqual([turned.x, turned.y], [350, 300]);
  near(angleTo(turned, turned.marks[0]), 315);
  near(radiusOf(turned), radiusOf(scale));
  const back = turnScale(turned, 3, { width: 600, height: 800 });
  near(back.x, scale.x);
  near(back.marks[1].y, scale.marks[1].y);
});

test("a new number starts in the middle of the largest gap", () => {
  const scale = commonScale(null, size);
  const more = addMark(addMark(scale));
  assert.equal(more.marks.length, 4);
  assert.deepEqual(
    more.marks.map((mark) => mark.text),
    ["0", "", "", "10"],
  );
  near(angleTo(scale, addMark(scale).marks[1]), 0);
});
