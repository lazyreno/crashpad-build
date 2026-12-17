#!/usr/bin/env python3
import argparse
import hashlib
import stat
from sdk_variant import archive_name, sdk_hashes
import json
import sys
import zipfile
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description="Validate Crashpad release ZIP contents.")
    parser.add_argument("--assets", type=Path, required=True)
    args = parser.parse_args()
    matrix = json.loads(
        (ROOT / "config/platform-matrix.json").read_text(encoding="utf-8")
    )["platforms"]
    sdk = json.loads((ROOT / "config/sdk-version.json").read_text(encoding="utf-8"))
    source = json.loads((ROOT / "config/source-lock.json").read_text(encoding="utf-8"))
    index = json.loads((args.assets / "artifact-index.json").read_bytes())
    indexed = {item["file"]: item for item in index["artifacts"]}
    if (index.get("schemaVersion") != 4 or len(indexed) != len(index["artifacts"]) or
            set(indexed) != {archive_name(t) + ".zip" for t in matrix}):
        raise SystemExit("artifact index does not match SDK matrix")
    errors = []
    for target in matrix:
        name = archive_name(target) + ".zip"
        archive = args.assets / name
        try:
            with zipfile.ZipFile(archive) as package:
                root = archive.stem
                members = {info.filename: info for info in package.infolist() if not info.is_dir()}
                if (len(members) != len([i for i in package.infolist() if not i.is_dir()])
                        or any(stat.S_ISLNK(i.external_attr >> 16) for i in package.infolist())):
                    raise ValueError("duplicate file or symbolic link")
                roots = {PurePosixPath(member).parts[0] for member in members}
                if roots != {root}:
                    errors.append(f"{name}: expected one SDK root directory named {root}")
                handler_name = (
                    "crashpad_handler.exe" if target["os"] == "windows" else "crashpad_handler"
                )
                client_library = (
                    "client.lib" if target["os"] == "windows" else "libclient.a"
                )
                database_library = (
                    "common.lib" if target["os"] == "windows" else "libcommon.a"
                )
                required = (
                    "manifest.json",
                    f"bin/{handler_name}",
                    f"lib/obj/client/{client_library}",
                    f"lib/obj/client/{database_library}",
                    "cmake/CrashpadConfig.cmake",
                    "cmake/CrashpadConfigVersion.cmake",
                    "cmake/CrashpadTargets.cmake",
                    "licenses/CRASHPAD-LICENSE",
                )
                for relative in required:
                    if f"{root}/{relative}" not in members:
                        errors.append(f"{name}: missing {relative}")
                for prefix in ("include/crashpad/", "include/mini_chromium/", "include/gen/"):
                    if not any(member.startswith(f"{root}/{prefix}") for member in members):
                        errors.append(f"{name}: missing {prefix}")

                manifest_path = f"{root}/manifest.json"
                if manifest_path in members:
                    raw = package.read(manifest_path)
                    if hashlib.sha256(raw).hexdigest() != indexed[name].get("manifestSha256"):
                        errors.append(f"{name}: manifest digest mismatch")
                    manifest = json.loads(raw)
                    expected_manifest = {
                        "schemaVersion": 4,
                        "variant": target["variant"],
                        "sdkVersion": sdk["sdkVersion"],
                        "os": target["os"],
                        "arch": target["arch"],
                        "configuration": target["configuration"],
                        "minimumSystemVersion": target["minimumSystemVersion"],
                        "crashpadRevision": source["crashpadRevision"],
                        "licenseMode": sdk["licenseMode"],
                    }
                    expected_manifest["files"] = sdk_hashes(
                        (member[len(root)+1:] for member in members),
                        lambda path: package.read(f"{root}/{path}"))
                    for key, value in expected_manifest.items():
                        if manifest.get(key) != value:
                            errors.append(f"{name}: manifest {key} mismatch")

                handler_path = f"{root}/bin/{handler_name}"
                if target["os"] == "macos" and handler_path in members:
                    handler = members[handler_path]
                    if not ((handler.external_attr >> 16) & 0o111):
                        errors.append(f"{name}: crashpad_handler is not executable")
        except (OSError, zipfile.BadZipFile, KeyError, ValueError) as error:
            errors.append(f"{name}: unreadable release archive: {error}")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
