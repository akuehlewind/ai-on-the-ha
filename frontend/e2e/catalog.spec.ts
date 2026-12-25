import { test, expect } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";
import ts from "typescript";
import { deApp } from "../src/deApp";
import { deSetup } from "../src/deSetup";
import { deApi } from "../src/deApi";
import { deFirmware } from "../src/deFirmware";

test("German messages preserve placeholders and cover literal UI keys", () => {
  const catalog = { ...deApp, ...deSetup, ...deApi, ...deFirmware };
  const placeholders = (value: string) =>
    (value.match(/\{\w+\}/g) ?? []).sort();
  for (const [key, value] of Object.entries(catalog)) {
    expect(placeholders(value), key).toEqual(placeholders(key));
  }
  const missing = new Set<string>();
  for (const name of readdirSync("src").filter((file) =>
    file.endsWith(".tsx"),
  )) {
    const file = ts.createSourceFile(
      name,
      readFileSync("src/" + name, "utf8"),
      ts.ScriptTarget.Latest,
    );
    const visit = (node: ts.Node) => {
      if (
        ts.isCallExpression(node) &&
        ts.isIdentifier(node.expression) &&
        node.expression.text === "t" &&
        ts.isStringLiteral(node.arguments[0]) &&
        !Object.hasOwn(catalog, node.arguments[0].text)
      )
        missing.add(node.arguments[0].text);
      ts.forEachChild(node, visit);
    };
    visit(file);
  }
  expect([...missing]).toEqual([]);
});
