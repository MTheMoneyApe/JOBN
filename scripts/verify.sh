#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
CI=true npm_config_store_dir=${npm_config_store_dir:-/tmp/jobn-pnpm-store} XDG_DATA_HOME=${XDG_DATA_HOME:-/tmp/jobn-pnpm-data} XDG_CACHE_HOME=${XDG_CACHE_HOME:-/tmp/jobn-pnpm-cache} pnpm typecheck
CI=true npm_config_store_dir=${npm_config_store_dir:-/tmp/jobn-pnpm-store} XDG_DATA_HOME=${XDG_DATA_HOME:-/tmp/jobn-pnpm-data} XDG_CACHE_HOME=${XDG_CACHE_HOME:-/tmp/jobn-pnpm-cache} pnpm lint
CI=true npm_config_store_dir=${npm_config_store_dir:-/tmp/jobn-pnpm-store} XDG_DATA_HOME=${XDG_DATA_HOME:-/tmp/jobn-pnpm-data} XDG_CACHE_HOME=${XDG_CACHE_HOME:-/tmp/jobn-pnpm-cache} pnpm build
CI=true npm_config_store_dir=${npm_config_store_dir:-/tmp/jobn-pnpm-store} XDG_DATA_HOME=${XDG_DATA_HOME:-/tmp/jobn-pnpm-data} XDG_CACHE_HOME=${XDG_CACHE_HOME:-/tmp/jobn-pnpm-cache} pnpm --filter jobn-extension typecheck
CI=true npm_config_store_dir=${npm_config_store_dir:-/tmp/jobn-pnpm-store} XDG_DATA_HOME=${XDG_DATA_HOME:-/tmp/jobn-pnpm-data} XDG_CACHE_HOME=${XDG_CACHE_HOME:-/tmp/jobn-pnpm-cache} pnpm --filter jobn-extension build
CI=true npm_config_store_dir=${npm_config_store_dir:-/tmp/jobn-pnpm-store} XDG_DATA_HOME=${XDG_DATA_HOME:-/tmp/jobn-pnpm-data} XDG_CACHE_HOME=${XDG_CACHE_HOME:-/tmp/jobn-pnpm-cache} pnpm --filter jobn-extension test
uv run --project apps/api ruff check apps/api
uv run --project apps/api pytest -c apps/api/pyproject.toml -q
RUSTUP_HOME=${RUSTUP_HOME:-$PWD/.tooling/rustup} CARGO_HOME=${CARGO_HOME:-$PWD/.tooling/cargo} PATH="$PWD/.tooling/agave/bin:$PWD/.tooling/cargo/bin:$PATH" cargo check --manifest-path programs/license-registry/Cargo.toml
RUSTUP_HOME=${RUSTUP_HOME:-$PWD/.tooling/rustup} CARGO_HOME=${CARGO_HOME:-$PWD/.tooling/cargo} PATH="$PWD/.tooling/agave/bin:$PWD/.tooling/cargo/bin:$PATH" anchor --version
RUSTUP_HOME=${RUSTUP_HOME:-$PWD/.tooling/rustup} CARGO_HOME=${CARGO_HOME:-$PWD/.tooling/cargo} PATH="$PWD/.tooling/agave/bin:$PWD/.tooling/cargo/bin:$PATH" anchor build
