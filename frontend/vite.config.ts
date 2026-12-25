import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import type { Plugin as CssPlugin } from "postcss";

// Scale authored lengths once at build time. Browser APIs, pointer coordinates,
// viewport units and portaled overlays continue to share native CSS pixels.
const uiScale = 0.9;
function compactLayout(): CssPlugin {
  const scalePixels = (value: string) =>
    value.replace(
      /(-?(?:\d*\.)?\d+)px\b/g,
      (_, length) => Number((Number(length) * uiScale).toFixed(4)) + "px",
    );
  return {
    postcssPlugin: "workspace-density",
    Once(root) {
      root.walkDecls((decl) => {
        if (decl.prop === "--workspace-base-size")
          decl.value = uiScale * 100 + "%";
        else if (
          !(
            /^min-(height|width)$/.test(decl.prop) &&
            /^(24|44)px$/.test(decl.value)
          )
        ) {
          decl.value = scalePixels(decl.value);
        }
      });
      root.walkAtRules("media", (rule) => {
        rule.params = scalePixels(rule.params);
      });
    },
  };
}

// These published stubs were matched to Espressif's v1.3.0 release assets
// by decoded text, data and load addresses. Review the source on upgrades.
function verifyFlasherSources() {
  const sources = resolve("public/licenses");
  const stubs = resolve("node_modules/esptool-js/lib/targets/stub_flasher");
  const hashes: Record<string, string> = JSON.parse(
    readFileSync(resolve(sources, "flasher-sha256.json"), "utf8"),
  );
  const files = readdirSync(stubs)
    .filter((file) => file.endsWith(".json"))
    .sort();
  if (files.join() !== Object.keys(hashes).sort().join())
    throw new Error("USB stub inventory has changed");
  const verify = (path: string, expected: string) => {
    if (
      createHash("sha256").update(readFileSync(path)).digest("hex") !== expected
    )
      throw new Error("Unreviewed USB source or binary: " + path);
  };
  for (const file of files) verify(resolve(stubs, file), hashes[file]);
  verify(
    resolve(sources, "espressif-stubs-v1.3.0.tar.gz"),
    "d5f1adbf2a3ebc36424101e13d87d6fbdaba09bd5af9b68746f0deac93669c09",
  );
}

// Include the license files of dependencies actually present in emitted chunks.
function browserNotices(): Plugin {
  return {
    name: "browser-notices",
    generateBundle(_, bundle) {
      verifyFlasherSources();
      const packages = new Set<string>();
      for (const entry of Object.values(bundle)) {
        if (entry.type !== "chunk") continue;
        for (const id of Object.keys(entry.modules)) {
          const match = id
            .replaceAll("\\", "/")
            .match(/.*\/node_modules\/((?:@[^/]+\/)?[^/]+)/);
          if (match) packages.add(match[1]);
        }
      }
      const notices = [
        readFileSync(resolve("../THIRD_PARTY_NOTICES.md"), "utf8"),
      ];
      for (const name of [...packages].sort()) {
        const directory = resolve("node_modules", name);
        const metadata = JSON.parse(
          readFileSync(resolve(directory, "package.json"), "utf8"),
        );
        const files = readdirSync(directory)
          .filter((file) =>
            /^(license|licence|copying|notice)([.-]|$)/i.test(file),
          )
          .sort();
        notices.push(name + " " + metadata.version);
        if (!files.length) {
          // The empty client-only marker contains no separate license file.
          if (name !== "client-only")
            this.error("Missing license file for " + name);
          notices.push(metadata.license);
        }
        for (const file of files)
          notices.push(readFileSync(resolve(directory, file), "utf8"));
      }
      this.emitFile({
        type: "asset",
        fileName: "THIRD-PARTY-NOTICES.txt",
        source: notices.join("\n\n"),
      });
    },
  };
}

export default defineConfig({
  base: "./",
  css: { postcss: { plugins: [compactLayout()] } },
  plugins: [react(), browserNotices()],
  // An open firmware dialog can still need chunks from the previous build.
  build: { emptyOutDir: false },
  server: {
    proxy: { "/api": { target: "http://127.0.0.1:8099", changeOrigin: true } },
  },
});
