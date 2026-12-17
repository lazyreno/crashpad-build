#!/usr/bin/env python3
import argparse
import json
import os
import re
import subprocess
from pathlib import Path


def run(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def find_dumpbin():
    program_files = os.environ.get("ProgramFiles(x86)")
    if not program_files:
        raise SystemExit("ProgramFiles(x86) is not set; cannot locate dumpbin")
    vswhere = Path(program_files) / "Microsoft Visual Studio/Installer/vswhere.exe"
    installation = run(
        str(vswhere), "-latest", "-products", "*", "-requires",
        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"
    ).strip()
    candidates = list((Path(installation) / "VC/Tools/MSVC").glob("*/bin/Hostx64/x64/dumpbin.exe"))
    if not candidates:
        raise SystemExit("dumpbin.exe was not found in the Visual Studio installation")
    return candidates[0]


parser = argparse.ArgumentParser()
parser.add_argument("--sdk-root", required=True, type=Path)
parser.add_argument("--minimum-system-version", required=True)
args = parser.parse_args()

handler = args.sdk_root / "bin/crashpad_handler.exe"
dumpbin = str(find_dumpbin())
headers = run(dumpbin, "/headers", str(handler))
arch = json.loads((args.sdk_root / "manifest.json").read_bytes())["arch"]
expected_machine = {"arm64": "AA64", "x64": "8664"}[arch]
for binary in [handler, *(args.sdk_root / "lib").rglob("*.lib")]:
    output = headers if binary == handler else run(dumpbin, "/headers", str(binary))
    machines = re.findall(r"^\s*([0-9A-Fa-f]+) machine \(", output, re.MULTILINE)
    if {value.upper() for value in machines} != {expected_machine}:
        raise SystemExit(f"Unexpected machine type in {binary} (expected {arch})")
match = re.search(r"^\s*(\d+)\.(\d+)\s+subsystem version$", headers, re.IGNORECASE | re.MULTILINE)
if not match:
    raise SystemExit(f"Crashpad handler PE subsystem version is missing: {handler}")
actual = tuple(map(int, match.groups()))
expected = tuple(map(int, args.minimum_system_version.split(".")))
if actual > expected:
    raise SystemExit(f"{handler}: PE subsystem {match.group(0).strip()} exceeds {args.minimum_system_version}")
print(f"Windows SDK subsystem valid: {args.minimum_system_version}")
