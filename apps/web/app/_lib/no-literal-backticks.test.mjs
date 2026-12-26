import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(__dirname, "..");

function sourceFiles(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return sourceFiles(full);
    return /\.(tsx|ts)$/.test(entry.name) ? [full] : [];
  });
}

test("no literal markdown backticks are rendered as JSX text", () => {
  for (const file of sourceFiles(appDir)) {
    const lines = fs.readFileSync(file, "utf8").split("\n");
    lines.forEach((line, index) => {
      // JSX text lines: contain a backtick pair around a word but no template-literal syntax.
      if (/`[^`$]+`/.test(line) && !/\$\{|=>|=\s*`|\(`|,\s*`|\{`|`\)|`;|`,/.test(line) && !/^\s*(\/\/|\*)/.test(line)) {
        assert.fail(`${path.relative(appDir, file)}:${index + 1} renders literal backticks: ${line.trim()}`);
      }
    });
  }
});

test("i18n dictionaries contain no markdown backticks", () => {
  const i18n = fs.readFileSync(path.join(appDir, "_lib/i18n.ts"), "utf8");
  assert.equal(i18n.includes("`"), false);
});

test("settings dataDir uses path overflow protection and storage unlock panel has no literal backticks", () => {
  const settings = fs.readFileSync(path.join(appDir, "settings/page.tsx"), "utf8");
  assert.match(settings, /className="min-w-0 max-w-full">\s*<code className="diag-code path-code" title=\{dataDir\}>/);

  const unlockPanel = fs.readFileSync(
    path.join(appDir, "_components/storage-unlock-panel.tsx"),
    "utf8",
  );
  assert.equal(unlockPanel.includes("`.jobnbackup`"), false);
  assert.equal(unlockPanel.includes("`"), false);
});
