import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// Include the license files of dependencies actually present in emitted chunks.
function browserNotices(): Plugin {
  return {
    name: "browser-notices",
    generateBundle(_, bundle) {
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
  plugins: [react(), browserNotices()],
  // An open firmware dialog can still need chunks from the previous build.
  build: { emptyOutDir: false },
  server: {
    proxy: { "/api": { target: "http://127.0.0.1:8099", changeOrigin: true } },
  },
});
