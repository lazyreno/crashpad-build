"""Exercise the actual staging and publication contract without a network."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from sdk_variant import archive_name

ROOT = Path(__file__).resolve().parents[1]


class IntegrityTest(unittest.TestCase):
    def test_all_targets_and_manifest_authentication(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            targets = json.loads((ROOT / 'config/platform-matrix.json').read_text())['platforms']
            for target in targets:
                with self.subTest(target=target):
                    self.stage(target, work)
            if not all((work / (archive_name(t) + '.zip')).exists() for t in targets):
                return
            index = work / 'artifact-index.json'
            subprocess.run([sys.executable, 'scripts/generate-artifact-index.py',
                            '--release-assets', work, '--output', index,
                            '--base-url', 'https://example.org', '--release-tag', 'vtest'],
                           cwd=ROOT, check=True)
            data = json.loads(index.read_text())
            self.assertEqual(data['schemaVersion'], 4)
            for item in data['artifacts']:
                path = work / item['file']
                with zipfile.ZipFile(path) as archive:
                    manifest = archive.read(path.stem + '/manifest.json')
                self.assertEqual(item['manifestSha256'], hashlib.sha256(manifest).hexdigest())
            validate = [sys.executable, 'scripts/validate-release-assets.py', '--assets', work]
            subprocess.run(validate, cwd=ROOT, check=True)
            data['artifacts'][0]['manifestSha256'] = '0' * 64
            index.write_text(json.dumps(data))
            self.assertNotEqual(subprocess.run(validate, cwd=ROOT, capture_output=True).returncode, 0)

    def stage(self, t, work):
        name = archive_name(t)
        src, sdk = work / (name + '-src'), work / name
        windows = t['os'] == 'windows'
        handler = 'crashpad_handler.exe' if windows else 'crashpad_handler'
        lib = 'obj/client/common.lib' if windows else 'obj/client/libcommon.a'
        client = 'obj/client/client.lib' if windows else 'obj/client/libclient.a'
        build = src / 'out' / (t['configuration'].capitalize() + '-' + t['arch'])
        for component in ('client', 'compat', 'util', 'minidump', 'snapshot',
                          'third_party/mini_chromium/mini_chromium', build / 'gen', build / 'obj/client'):
            path = src / component
            path.mkdir(parents=True)
            (path / 'example.h').write_bytes(b'header')
        pack = src / 'third_party/mini_chromium/mini_chromium/.git/objects/pack'
        pack.mkdir(parents=True)
        index = pack / 'pack.idx'
        index.write_bytes(b'private git metadata')
        index.chmod(0o444)
        pack.chmod(0o555)
        (src / 'LICENSE').write_text('BSD')
        (build / handler).write_bytes(b'handler')
        (build / handler).chmod(0o755)
        (build / 'sdk-libraries.txt').write_text(f'{lib}\n{client}\n')
        for path in (lib, client, 'test.lib' if windows else 'libtest.a'):
            (build / path).write_bytes(b'library')
        env = dict(os.environ, SDK_STAGE=str(sdk), CRASHPAD_SRC=str(src), SDK_OS=t['os'],
                   SDK_ARCH=t['arch'], SDK_CONFIGURATION=t['configuration'],
                   SDK_VARIANT=t['variant'], SDK_MINIMUM_SYSTEM_VERSION=t['minimumSystemVersion'])
        subprocess.run(['bash', 'scripts/stage-sdk.sh'], cwd=ROOT, env=env, check=True)
        self.assertFalse((sdk / 'include/mini_chromium/.git').exists())
        self.assertEqual(index.read_bytes(), b'private git metadata')
        manifest = json.loads((sdk / 'manifest.json').read_text())
        self.assertEqual(manifest['schemaVersion'], 4)
        check = [sys.executable, 'scripts/validate-sdk-layout.py', sdk, '--os', t['os'],
                 '--arch', t['arch'], '--configuration', t['configuration'], '--variant',
                 t['variant'], '--minimum-system-version', t['minimumSystemVersion']]
        subprocess.run(check, cwd=ROOT, check=True)
        for file in ('bin/' + handler, 'lib/' + lib, 'include/crashpad/client/example.h',
                     'cmake/CrashpadTargets.cmake'):
            path = sdk / file
            contents = path.read_bytes()
            self.assertEqual(manifest['files'][file], hashlib.sha256(contents).hexdigest())
            path.write_bytes(b'changed')
            self.assertNotEqual(subprocess.run(check, cwd=ROOT, capture_output=True).returncode, 0)
            path.write_bytes(contents)
        archive = work / (name + '.zip')
        with zipfile.ZipFile(archive, 'w') as out:
            for path in sdk.rglob('*'):
                if path.is_file():
                    out.write(path, path.relative_to(work))
        (work / (archive.name + '.sha256')).write_text(hashlib.sha256(archive.read_bytes()).hexdigest())


if __name__ == '__main__':
    unittest.main()
