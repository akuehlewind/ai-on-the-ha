// Report catalog keys and strings in frontend modules reachable from the app entry point.
import { resolve, sep } from "node:path";
import ts from "typescript";

const root = resolve(import.meta.dirname, "../src") + sep;
const program = ts.createProgram([root + "main.tsx"], {
  module: ts.ModuleKind.ESNext,
  moduleResolution: ts.ModuleResolutionKind.Bundler,
  jsx: ts.JsxEmit.ReactJSX,
  noLib: true,
  types: [],
});
const catalog = new Set();
const messages = new Set();
for (const file of program.getSourceFiles()) {
  if (file.isDeclarationFile || !file.fileName.startsWith(root)) continue;
  const isCatalog = /^de(?:Api|App|Firmware|Setup)\.ts$/.test(
    file.fileName.slice(root.length),
  );
  const visit = (node) => {
    if (isCatalog) {
      if (ts.isPropertyAssignment(node)) catalog.add(node.name.text);
    } else if (ts.isStringLiteralLike(node) || ts.isJsxText(node)) {
      messages.add(node.text);
    } else if (ts.isPropertyAssignment(node) && ts.isIdentifier(node.name)) {
      messages.add(node.name.text);
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
}
process.stdout.write(
  JSON.stringify({ catalog: [...catalog], messages: [...messages] }),
);
