import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const settingsPage = fs.readFileSync(
  path.resolve(__dirname, "../settings/page.tsx"),
  "utf8",
);
const dashboardPage = fs.readFileSync(path.resolve(__dirname, "../page.tsx"), "utf8");
const localApi = fs.readFileSync(path.resolve(__dirname, "./local-api.ts"), "utf8");

test("settings page shows the resolved active data_dir from system status", () => {
  assert.equal(settingsPage.includes("Directorio de datos activo"), true);
  assert.equal(settingsPage.includes("/api/status"), true);
  assert.equal(settingsPage.includes("data_dir"), true);
  assert.equal(settingsPage.includes("%LOCALAPPDATA%\\com.jobn.desktop"), true);
  assert.equal(settingsPage.includes("app_local_data_dir()"), true);
  assert.equal(settingsPage.includes("dangerouslySetInnerHTML"), false);
});

test("settings page has an opt-in browser extension pairing card", () => {
  assert.equal(settingsPage.includes("Emparejamiento de la extensión del navegador"), true);
  assert.equal(settingsPage.includes("URL loopback activa"), true);
  assert.equal(settingsPage.includes("Revelar / Copiar token de sesión para la extensión"), true);
  assert.equal(settingsPage.includes("tokenRevealed"), true);
  assert.equal(settingsPage.includes("getLocalApiBaseUrl"), true);
  assert.equal(settingsPage.includes("127.0.0.1"), true);
  assert.equal(settingsPage.includes("/api/session"), true);
  assert.equal(settingsPage.includes("loopback"), true);
  assert.equal(settingsPage.includes("puerto"), true);
  assert.equal(settingsPage.includes("efímero"), true);
  assert.equal(settingsPage.includes("Copiar URL y token"), true);
  assert.equal(settingsPage.includes("Copy URL and token"), true);
});

test("settings pairing never persists or logs the session token", () => {
  assert.equal(settingsPage.includes("localStorage"), false);
  assert.equal(settingsPage.includes("sessionStorage"), false);
  assert.equal(settingsPage.includes("console.log"), false);
  assert.equal(settingsPage.includes("console.debug"), false);
  assert.equal(/\btokenRevealed \? token : maskedToken\b/.test(settingsPage), true);
  assert.equal(settingsPage.includes("disabled={busy || !token || !tokenRevealed}"), true);
});

test("dashboard hides raw data directory and settings wraps it in closed-by-default diagnostics", () => {
  assert.equal(dashboardPage.includes("Directorio de datos"), false);
  assert.equal(dashboardPage.includes("system.data_dir"), false);
  assert.equal(dashboardPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(dashboardPage.includes('href="/settings"'), true);
  assert.equal(settingsPage.includes('<details className="diagnostics-accordion">'), true);
  assert.equal(/<details[^>]*\bopen\b/.test(settingsPage), false);
  assert.equal(settingsPage.includes("settings.diagnosticsTitle"), true);
});

test("local API helper exposes the active loopback base URL", () => {
  assert.equal(localApi.includes("export async function getLocalApiBaseUrl"), true);
  assert.equal(localApi.includes("http://127.0.0.1:8000"), true);
  assert.equal(localApi.includes("localStorage"), false);
  assert.equal(localApi.includes("sessionStorage"), false);
});
