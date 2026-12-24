"""Check the Win7 Drive build without downloading release artifacts."""
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[3]
COMPAT = ROOT / 'compat/win7'
spec = importlib.util.spec_from_file_location('win7_backend', COMPAT / 'build-backend.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


class DriveBuildTest(unittest.TestCase):
    def setUp(self):
        self.lock = json.loads((COMPAT / 'sources.lock.json').read_text())
        cache = ROOT / '.cache/win7'
        cache.mkdir(parents=True, exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=cache)))
        self.enterContext(patch.object(backend.ci, 'CACHE', self.root))
        self.enterContext(patch('urllib.request.urlopen', side_effect=AssertionError('Unexpected download')))
        self.downloads = self.root / 'downloads'
        self.downloads.mkdir()
        self.archive = self.downloads / f'rclone-{self.lock["rclone"]["version"]}.zip'
        self.msi = Path(self.lock['winfsp']['url']).name

    def test_backend_checks_the_bundled_msi(self):
        source = Path('internal/winfsp/installer.go')
        (self.root / source).parent.mkdir(parents=True)
        shutil.copy2(ROOT / source, self.root / source)
        backend.configure.configure_winfsp(self.root)
        result = (self.root / source).read_text()
        self.assertIn(f'InstallerName   = "{self.msi}"', result)
        self.assertIn(f'InstallerURL    = "{self.lock["winfsp"]["url"]}"', result)
        self.assertIn(f'InstallerSHA256 = "{self.lock["winfsp"]["sha256"]}"', result)

    def prepare_backend(self):
        source = self.root / '.cache/win7/csgclaw'
        (source / 'internal/winfsp').mkdir(parents=True)
        (source / 'go.mod').touch()
        shutil.copy2(ROOT / 'internal/winfsp/installer.go', source / 'internal/winfsp')
        self.enterContext(patch.object(backend, 'ROOT', self.root))
        self.enterContext(patch.object(sys, 'argv', ['build-backend.py', '--go', 'go', '--codex-bundle', '.']))
        return source

    def test_backend_rejects_unconfigured_winfsp_before_compiling(self):
        self.prepare_backend()
        stderr = self.enterContext(patch.object(sys, 'stderr', io.StringIO()))
        with self.assertRaises(SystemExit):
            backend.main()
        self.assertIn('WinFsp settings are out of date', stderr.getvalue())

    def test_unverified_rclone_source_is_rejected_before_build(self):
        self.archive.write_bytes(b'other source')
        with self.assertRaisesRegex(ValueError, 'Download checksum mismatch: rclone-'):
            backend.build_drive(self.root / 'go', self.root / 'bin', self.lock, {})

    def test_unverified_go_sdk_is_rejected_before_writing_binaries(self):
        backend.configure.configure_winfsp(self.prepare_backend())
        with patch.object(backend.subprocess, 'check_output', return_value=str(self.root / 'other-sdk')):
            with self.assertRaisesRegex(ValueError, 'does not match the pinned Win7 source'):
                backend.main()
        self.assertFalse((self.root / 'dist').exists())

    def test_build_uses_win7_go_and_ships_the_verified_driver(self):
        version = self.lock['rclone']['version']
        prefix = f'github.com/rclone/rclone@{version}/'
        with zipfile.ZipFile(self.archive, 'w') as bundle:
            bundle.writestr(prefix + 'COPYING', b'license')
            bundle.writestr(prefix + 'fs/fshttp/http.go',
                            '\t"github.com/rclone/rclone/lib/rest"\n'
                            '\tt.TLSClientConfig = &tls.Config{\n\t\tInsecureSkipVerify: ci.InsecureSkipVerify,\n\t}')
        self.lock['rclone']['sha256'] = backend.ci.digest(self.archive)
        driver = self.downloads / self.msi
        driver.write_bytes(b'installer')
        self.lock['winfsp']['sha256'] = backend.ci.digest(driver)
        output = self.root / 'bin'
        output.mkdir()
        go = self.root / 'go-win7/bin/go'

        def inspect_source(command, *, cwd, env, check):
            self.assertTrue(check)
            transport = (cwd / 'fs/fshttp/http.go').read_text()
            self.assertIn('github.com/rclone/rclone/internal/win7httptrust', transport)
            self.assertIn('t.TLSClientConfig.Clone()', transport)
            trust = cwd / 'internal/win7httptrust'
            self.assertTrue((trust / 'cacert.pem').is_file())
            self.assertFalse((trust / 'websocket_windows.go').exists())
            if command[1] == 'test':
                self.assertNotIn('GOOS', env)
                self.assertNotIn('GOARCH', env)
                self.assertTrue(command[-1].is_file())
            else:
                self.assertEqual(env['GOOS'], 'windows')
                self.assertEqual(env['GOARCH'], 'amd64')
                (output / 'rclone.exe').write_bytes(b'compiled fixture')

        with patch.object(backend.subprocess, 'run', side_effect=inspect_source) as run:
            backend.build_drive(go, output, self.lock, {'GOOS': 'windows', 'GOARCH': 'amd64'})
        self.assertEqual([call.args[0][1] for call in run.call_args_list], ['test', 'build'])
        command = run.call_args.args[0]
        self.assertEqual(command[:2], [go, 'build'])
        self.assertEqual(command[command.index('-tags') + 1], 'cmount')
        self.assertEqual(command[command.index('-o') + 1], output / 'rclone.exe')
        self.assertEqual((output / self.msi).read_bytes(), b'installer')
        self.assertEqual((output.parent / 'LICENSE.rclone').read_bytes(), b'license')
        record = json.loads((output.parent / 'rclone-build.json').read_text())
        self.assertEqual(record['executable_sha256'], backend.ci.digest(output / 'rclone.exe'))
        self.assertEqual(record['source_sha256'], self.lock['rclone']['sha256'])
        self.assertEqual(record['version'], version)
        self.assertEqual(record['go'], self.lock['go']['tag'])
        self.assertEqual(record['ca_sha256'], self.lock['http_trust']['files']['cacert.pem'])
