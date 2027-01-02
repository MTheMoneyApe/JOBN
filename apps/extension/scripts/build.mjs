import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dist = path.join(root, "dist");

function stripModuleSyntax(source) {
  return source
    .replace(/^import\s+type\s+[\s\S]*?;\n/gm, "")
    .replace(/^import\s+[\s\S]*?;\n/gm, "")
    .replace(/^export\s+/gm, "");
}

fs.rmSync(dist, { recursive: true, force: true });
fs.mkdirSync(dist, { recursive: true });

const tsc = spawnSync(
  "npx",
  [
    "tsc",
    "--pretty",
    "false",
    "--strict",
    "--target",
    "ES2022",
    "--module",
    "ES2022",
    "--moduleResolution",
    "bundler",
    "--lib",
    "ES2022,DOM,DOM.Iterable",
    "--rewriteRelativeImportExtensions",
    "--outDir",
    dist,
    "--rootDir",
    path.join(root, "src"),
    "--skipLibCheck",
    "--declaration",
    "false",
    path.join(root, "src/chrome.d.ts"),
    path.join(root, "src/background.ts"),
    path.join(root, "src/popup.ts"),
    path.join(root, "src/content.ts"),
  ],
  { cwd: root, stdio: "inherit" },
);
if (tsc.status !== 0) {
  process.exit(tsc.status ?? 1);
}

const contentBundle = [
  "lib/sanitize.js",
  "lib/sensitive.js",
  "lib/no-submit.js",
  "lib/extract.js",
  "lib/forms.js",
  "lib/captcha.js",
  "lib/bulk-fill.js",
  "content.js",
]
  .map((relative) => stripModuleSyntax(fs.readFileSync(path.join(dist, relative), "utf8")))
  .join("\n");

fs.writeFileSync(path.join(dist, "content.js"), `${contentBundle}\n`);
fs.copyFileSync(path.join(root, "manifest.json"), path.join(dist, "manifest.json"));
fs.copyFileSync(path.join(root, "popup.html"), path.join(dist, "popup.html"));
fs.copyFileSync(path.join(root, "popup.css"), path.join(dist, "popup.css"));

const manifest = JSON.parse(fs.readFileSync(path.join(dist, "manifest.json"), "utf8"));
if (manifest.manifest_version !== 3) {
  throw new Error("Manifest must be MV3");
}
console.log("JOBN extension built at apps/extension/dist");
