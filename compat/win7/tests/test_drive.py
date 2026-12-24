"""Check the Win7 Drive build without downloading release artifacts."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[3]
COMPAT = ROOT / 'compat/win7'
spec = importlib.util.spec_from_file_location('win7_backend', COMPAT / 'build-backend.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)
from compat.win7 import configure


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
        configure.configure_winfsp(self.root)
        result = (self.root / source).read_text()
        self.assertIn(f'InstallerName   = "{self.msi}"', result)
        self.assertIn(f'InstallerURL    = "{self.lock["winfsp"]["url"]}"', result)
        self.assertIn(f'InstallerSHA256 = "{self.lock["winfsp"]["sha256"]}"', result)

    def test_unverified_rclone_source_is_rejected_before_build(self):
        self.archive.write_bytes(b'other source')
        with self.assertRaisesRegex(ValueError, 'Download checksum mismatch: rclone-'):
            backend.build_drive(self.root / 'go', self.root / 'bin', self.lock, {})

    def test_build_uses_win7_go_and_ships_the_verified_driver(self):
        version = self.lock['rclone']['version']
        with zipfile.ZipFile(self.archive, 'w') as bundle:
            bundle.writestr(f'github.com/rclone/rclone@{version}/COPYING', b'license')
        self.lock['rclone']['sha256'] = backend.ci.digest(self.archive)
        driver = self.downloads / self.msi
        driver.write_bytes(b'installer')
        self.lock['winfsp']['sha256'] = backend.ci.digest(driver)
        output = self.root / 'bin'
        output.mkdir()
        go = self.root / 'go-win7/bin/go'
        with patch.object(backend.subprocess, 'run') as run:
            backend.build_drive(go, output, self.lock, {})
        command = run.call_args.args[0]
        self.assertEqual(command[:2], [go, 'build'])
        self.assertEqual(command[command.index('-tags') + 1], 'cmount')
        self.assertEqual(command[command.index('-o') + 1], output / 'rclone.exe')
        self.assertEqual((output / self.msi).read_bytes(), b'installer')
        self.assertEqual((output.parent / 'LICENSE.rclone').read_bytes(), b'license')
