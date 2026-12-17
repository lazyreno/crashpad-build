"""Run the macOS handler contracts against the exact SDK being packaged."""
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile


def require_native_arch(sdk_arch):
    arch = {"arm64": "arm64", "x64": "x86_64"}[sdk_arch]
    host = platform.machine()
    runner = os.environ.get("RUNNER_ARCH")
    translated = subprocess.check_output(
        ["sysctl", "-in", "sysctl.proc_translated"], text=True).strip()
    if host != arch or translated == "1" or (runner and runner != sdk_arch.upper()):
        raise SystemExit(f"Expected native {arch}, got host={host}, "
                         f"runner={runner}, translated={translated or '0'}")
    print(f"Native macOS {host}, runner={runner or 'local'}", flush=True)
    return arch


def check_binary(binary, arch):
    actual = subprocess.check_output(["xcrun", "lipo", "-archs", binary], text=True).strip()
    if actual != arch:
        raise SystemExit(f"Expected {arch} in {binary}, got {actual}")


def run_crash(probe, work):
    with subprocess.Popen([probe, "crash", work]) as child:
        try:
            status = child.wait(timeout=25)
        except subprocess.TimeoutExpired:
            child.kill()
            raise
    if status != -signal.SIGABRT:
        raise SystemExit(f"Expected SIGABRT from probe {child.pid}, got status {status}")
    subprocess.run([probe, "verify", work, str(child.pid)], check=True, timeout=25)


def main(sdk):
    manifest = json.loads((sdk / "manifest.json").read_bytes())
    arch = require_native_arch(manifest["arch"])
    handler = sdk / "bin/crashpad_handler"
    check_binary(handler, arch)
    command = ["xcrun", "clang++", "-arch", arch, "-std=c++20",
               "-DNDEBUG", "-fno-rtti", "-fno-exceptions"]
    for directory in ("", "crashpad", "mini_chromium", "gen", "crashpad/compat/non_win"):
        command += ["-I", sdk / "include" / directory]
    if manifest["variant"] == "macos-sandbox":
        command.append("-DSANDBOX_HANDLER")
    command += [Path(__file__).with_name("macos_handler_test.cc"),
                *sorted((sdk / "lib").rglob("*.a")), "-lbsm"]
    for framework in ("Foundation", "Security", "CoreFoundation", "IOKit", "CoreGraphics", "CoreText"):
        command += ["-framework", framework]

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        probe = root / "probe"
        for flags, cases in ((["-DDENY_EXCEPTION_PORTS"], ("start", "service")),
                             ([], ("check-in", "restart", "crash"))):
            subprocess.run([*command, *flags, "-o", probe], check=True)
            check_binary(probe, arch)
            for case in cases:
                print(f"Testing {manifest['variant']} {case}", flush=True)
                work = root / case
                work.mkdir()
                if case in ("start", "restart", "crash"):
                    # Only this test's private copy can be signalled.
                    shutil.copy(handler, work / "handler-under-test")
                if case == "crash":
                    run_crash(probe, work)
                else:
                    subprocess.run([probe, case, work], check=True, timeout=25)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
