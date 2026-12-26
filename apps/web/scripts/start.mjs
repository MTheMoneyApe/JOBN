import { cpSync, existsSync, mkdirSync, rmSync } from "node:fs";
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const webRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost"]);

function readOption(argv, index, names) {
  const arg = argv[index];
  for (const name of names) {
    if (arg === name) {
      return { value: argv[index + 1], consumed: 1 };
    }
    if (arg.startsWith(`${name}=`)) {
      return { value: arg.slice(name.length + 1), consumed: 0 };
    }
  }
  return null;
}

function parseListenTarget(argv) {
  let hostname = process.env.JOBN_WEB_HOST || "127.0.0.1";
  let port = process.env.JOBN_WEB_PORT || process.env.PORT || "3000";

  for (let i = 0; i < argv.length; i += 1) {
    const hostOption = readOption(argv, i, ["-H", "--hostname"]);
    if (hostOption) {
      hostname = hostOption.value;
      i += hostOption.consumed;
      continue;
    }
    const portOption = readOption(argv, i, ["-p", "--port"]);
    if (portOption) {
      port = portOption.value;
      i += portOption.consumed;
    }
  }

  return { hostname, port: String(port) };
}

function fail(message) {
  console.error(message);
  process.exit(1);
}

if (process.env.JOBN_DESKTOP_EXPORT === "1") {
  fail(
    "JOBN_DESKTOP_EXPORT=1 produces a static export in apps/web/out for Tauri Desktop. Use `pnpm --filter web build` without that flag, then `pnpm --filter web start` for local web mode.",
  );
}

const { hostname, port } = parseListenTarget(process.argv.slice(2));
if (!LOOPBACK_HOSTS.has(hostname)) {
  fail(`Refusing to bind the JOBN frontend to non-loopback host: ${hostname}`);
}
if (!/^[0-9]+$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
  fail(`Invalid frontend port: ${port}`);
}

const standaloneAppDir = path.join(webRoot, ".next", "standalone", "apps", "web");
const serverJs = path.join(standaloneAppDir, "server.js");
const staticSrc = path.join(webRoot, ".next", "static");
const staticDest = path.join(standaloneAppDir, ".next", "static");
const publicSrc = path.join(webRoot, "public");
const publicDest = path.join(standaloneAppDir, "public");

if (!existsSync(serverJs)) {
  fail(
    "Missing standalone server at apps/web/.next/standalone/apps/web/server.js. Run `pnpm --filter web build` first without JOBN_DESKTOP_EXPORT=1.",
  );
}
if (!existsSync(staticSrc)) {
  fail("Missing apps/web/.next/static. Run `pnpm --filter web build` first.");
}

mkdirSync(path.dirname(staticDest), { recursive: true });
rmSync(staticDest, { recursive: true, force: true });
cpSync(staticSrc, staticDest, { recursive: true });
if (existsSync(publicSrc)) {
  rmSync(publicDest, { recursive: true, force: true });
  cpSync(publicSrc, publicDest, { recursive: true });
}

const child = spawn(process.execPath, [serverJs], {
  cwd: standaloneAppDir,
  stdio: "inherit",
  env: {
    ...process.env,
    NODE_ENV: "production",
    HOSTNAME: hostname,
    PORT: port,
  },
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    if (!child.killed) {
      child.kill(signal);
    }
  });
}

child.on("exit", (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
    return;
  }
  process.exit(code ?? 1);
});
