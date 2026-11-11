import json
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "scripts/validate-release-assets.py"


def write_member(package, name, content, mode=0o644):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | mode) << 16
    package.writestr(info, content)


class ReleaseAssetsTest(unittest.TestCase):
    def write_archive(
        self,
        assets,
        target,
        *,
        handler_mode=0o755,
        manifest_overrides=None,
        include_client_library=True,
    ):
        sdk = json.loads((ROOT / "config/sdk-version.json").read_text(encoding="utf-8"))
        source = json.loads((ROOT / "config/source-lock.json").read_text(encoding="utf-8"))
        name = (
            f"crashpad-sdk-{target['os']}-{target['arch']}-"
            f"{target['configuration']}"
        )
        manifest = {
            "schemaVersion": 3,
            "sdkVersion": sdk["sdkVersion"],
            "os": target["os"],
            "arch": target["arch"],
            "configuration": target["configuration"],
            "minimumSystemVersion": target["minimumSystemVersion"],
            "crashpadRevision": source["crashpadRevision"],
            "licenseMode": sdk["licenseMode"],
        }
        manifest.update(manifest_overrides or {})
        handler = "crashpad_handler.exe" if target["os"] == "windows" else "crashpad_handler"
        client_library = "client.lib" if target["os"] == "windows" else "libclient.a"
        database_library = "common.lib" if target["os"] == "windows" else "libcommon.a"
        with zipfile.ZipFile(assets / f"{name}.zip", "w") as package:
            write_member(package, f"{name}/manifest.json", json.dumps(manifest))
            write_member(package, f"{name}/bin/{handler}", b"handler", handler_mode)
            write_member(package, f"{name}/include/crashpad/client/client.h", b"header")
            write_member(package, f"{name}/include/mini_chromium/base/check.h", b"header")
            write_member(package, f"{name}/include/gen/build_config.h", b"header")
            if include_client_library:
                write_member(package, f"{name}/lib/obj/client/{client_library}", b"client")
            write_member(package, f"{name}/lib/obj/client/{database_library}", b"database")
            write_member(package, f"{name}/cmake/CrashpadConfig.cmake", b"config")
            write_member(package, f"{name}/cmake/CrashpadConfigVersion.cmake", b"version")
            write_member(package, f"{name}/cmake/CrashpadTargets.cmake", b"targets")
            write_member(package, f"{name}/licenses/CRASHPAD-LICENSE", b"license")

    def test_accepts_all_configuration_qualified_release_archives(self):
        matrix = json.loads(
            (ROOT / "config/platform-matrix.json").read_text(encoding="utf-8")
        )["platforms"]
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory)
            for target in matrix:
                self.write_archive(assets, target)

            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--assets", str(assets)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )

        self.assertEqual(0, result.returncode, result.stderr)

    def test_rejects_manifest_configuration_mismatch(self):
        matrix = json.loads(
            (ROOT / "config/platform-matrix.json").read_text(encoding="utf-8")
        )["platforms"]
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory)
            for target in matrix:
                self.write_archive(assets, target)
            target = next(
                item
                for item in matrix
                if item["os"] == "windows" and item["configuration"] == "debug"
            )
            self.write_archive(
                assets,
                target,
                manifest_overrides={"configuration": "release"},
            )

            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--assets", str(assets)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )

        self.assertNotEqual(0, result.returncode)
        self.assertIn("manifest configuration mismatch", result.stderr)

    def test_rejects_macos_handler_without_execute_permission(self):
        matrix = json.loads(
            (ROOT / "config/platform-matrix.json").read_text(encoding="utf-8")
        )["platforms"]
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory)
            for target in matrix:
                self.write_archive(assets, target)
            target = next(item for item in matrix if item["os"] == "macos")
            self.write_archive(assets, target, handler_mode=0o644)

            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--assets", str(assets)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )

        self.assertNotEqual(0, result.returncode)
        self.assertIn("crashpad_handler is not executable", result.stderr)

    def test_rejects_archive_without_client_library(self):
        matrix = json.loads(
            (ROOT / "config/platform-matrix.json").read_text(encoding="utf-8")
        )["platforms"]
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory)
            for target in matrix:
                self.write_archive(assets, target)
            target = matrix[0]
            self.write_archive(assets, target, include_client_library=False)

            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--assets", str(assets)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )

        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing lib/obj/client/libclient.a", result.stderr)


if __name__ == "__main__":
    unittest.main()
