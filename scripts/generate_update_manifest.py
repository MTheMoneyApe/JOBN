#!/usr/bin/env python3
"""Generate a Tauri v2 latest.json manifest and SHA256SUMS.txt.

This script never signs artifacts and never reads private keys. Signatures must
already exist as `.sig` files produced by the Tauri bundler when updater signing
is configured.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from jobn_api.updater_manifest import (
    build_latest_json,
    sha256_file,
    write_sha256sums,
)
from jobn_api.version import APP_VERSION


def _parse_platform(value: str) -> tuple[str, Path, Path, str]:
    # target=artifact_path,sig_path,https_url
    try:
        target, rest = value.split("=", 1)
        artifact, signature, url = rest.split(",", 2)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "platform must be target=artifact_path,sig_path,https_url"
        ) from exc
    return target, Path(artifact), Path(signature), url


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=APP_VERSION)
    parser.add_argument("--notes", default="JOBN Windows release")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--platform",
        action="append",
        type=_parse_platform,
        default=[],
        help="target=artifact_path,sig_path,https_url",
    )
    parser.add_argument(
        "--checksum-file",
        action="append",
        type=Path,
        default=[],
        help="Additional artifact to include in SHA256SUMS.txt",
    )
    parser.add_argument(
        "--allow-unsigned-manifest",
        action="store_true",
        help="Write SHA256SUMS.txt only; skip latest.json when updater signatures are absent",
    )
    args = parser.parse_args()

    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    checksum_paths: list[Path] = list(args.checksum_file)
    platforms: dict[str, dict[str, str]] = {}
    for target, artifact, signature_path, url in args.platform:
        if not artifact.is_file():
            raise SystemExit(f"missing artifact: {artifact}")
        checksum_paths.append(artifact)
        if not signature_path.is_file():
            if args.allow_unsigned_manifest:
                continue
            raise SystemExit(f"missing updater signature: {signature_path}")
        signature = signature_path.read_text(encoding="utf-8").strip()
        platforms[target] = {"url": url, "signature": signature}
        checksum_paths.append(signature_path)

    unique_checksums: list[Path] = []
    seen: set[Path] = set()
    for path in checksum_paths:
        resolved = path.resolve()
        if resolved in seen:
            continue
        if not resolved.is_file():
            raise SystemExit(f"missing checksum target: {path}")
        seen.add(resolved)
        unique_checksums.append(resolved)

    if not platforms:
        if not args.allow_unsigned_manifest:
            raise SystemExit("no signed updater platforms were provided")
        print("updater signatures absent; latest.json was not generated")
    else:
        manifest = build_latest_json(
            version=args.version,
            notes=args.notes,
            pub_date=datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            platforms=platforms,
        )
        manifest_path = output_dir / "latest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {manifest_path}")
        unique_checksums.append(manifest_path.resolve())

    sums_path = output_dir / "SHA256SUMS.txt"
    write_sha256sums(unique_checksums, sums_path, root=output_dir)
    print(f"wrote {sums_path}")
    for path in unique_checksums:
        print(f"{sha256_file(path)}  {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
