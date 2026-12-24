"""Never package incomplete, changed or unrelated desktop files."""
import importlib.util
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('win7_installer', ROOT / 'compat/win7/build-installer.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallerTest(unittest.TestCase):
    def setUp(self):
        cache = ROOT / '.cache/win7/installer-tests'
        cache.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(self.temporary.cleanup)
        self.application = Path(self.temporary.name)
        files = {}
        for name in installer.REQUIRED:
            path = self.application / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'verified fixture')
            files[name] = installer.digest(path)
        self.enterContext(patch.dict(installer.WINFSP, sha256=files[installer.WINFSP_PATH]))
        record = self.application / installer.RCLONE_RECORD
        record.write_text(json.dumps(installer.rclone_record(installer.LOCK, files[installer.RCLONE_PATH])))
        files[installer.RCLONE_RECORD] = installer.digest(record)
        (self.application / 'win7-build.json').write_text(json.dumps({'files': files}))

    def test_complete_desktop_is_accepted(self):
        _, files = installer.verified_files(self.application)
        self.assertEqual(set(files), installer.REQUIRED)

    def test_missing_drive_dependencies_are_rejected_even_when_absent_from_manifest(self):
        manifest = self.application / 'win7-build.json'
        original = manifest.read_text()
        for name in (installer.RCLONE_PATH, installer.RCLONE_RECORD, installer.WINFSP_PATH,
                     'resources/backend/csgclaw/LICENSE.rclone'):
            with self.subTest(name=name):
                data = json.loads(original)
                del data['files'][name]
                manifest.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'Incomplete desktop manifest'):
                    installer.verified_files(self.application)

    def test_replaced_rclone_is_rejected_after_regenerating_the_desktop_manifest(self):
        binary = self.application / installer.RCLONE_PATH
        binary.write_bytes(b'earlier rclone build')
        manifest = self.application / 'win7-build.json'
        data = json.loads(manifest.read_text())
        data['files'][installer.RCLONE_PATH] = installer.digest(binary)
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'rclone build record mismatch'):
            installer.verified_files(self.application)

    def test_repackaging_rejects_stale_rclone_inputs(self):
        for field in ('version', 'source_sha256', 'go', 'ca_sha256'):
            with self.subTest(field=field):
                record = self.application / installer.RCLONE_RECORD
                manifest = self.application / 'win7-build.json'
                data = json.loads(manifest.read_text())
                old = installer.rclone_record(installer.LOCK, data['files'][installer.RCLONE_PATH])
                old[field] = 'outdated'
                record.write_text(json.dumps(old))
                data['files'][installer.RCLONE_RECORD] = installer.digest(record)
                manifest.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'rclone build record mismatch'):
                    installer.verified_files(self.application)

    def test_wrong_winfsp_is_rejected_even_with_a_matching_manifest(self):
        msi = self.application / installer.WINFSP_PATH
        msi.write_bytes(b'other installer')
        manifest = self.application / 'win7-build.json'
        data = json.loads(manifest.read_text())
        data['files'][installer.WINFSP_PATH] = installer.digest(msi)
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'WinFsp installer checksum mismatch'):
            installer.verified_files(self.application)

    def test_repackaging_requires_a_windows_x64_rclone_with_mount_support(self):
        executable = self.application / installer.RCLONE_PATH
        settings = [{'Key': 'GOOS', 'Value': 'windows'}, {'Key': 'GOARCH', 'Value': 'amd64'},
                    {'Key': '-tags', 'Value': 'cmount'}]
        info = {'Path': 'github.com/rclone/rclone', 'Deps': [{'Path': 'github.com/winfsp/cgofuse'}],
                'Settings': settings}
        invalid = {'wrong program': {'Path': 'other'}, 'no cgofuse': {'Deps': []}}
        for key in ('GOOS', 'GOARCH', '-tags'):
            invalid['missing ' + key] = {'Settings': [item for item in settings if item['Key'] != key]}
        with patch.object(installer.subprocess, 'check_output', return_value=json.dumps(info)) as inspect:
            installer.verify_rclone('go', executable, {})
            inspect.assert_called_once_with(['go', 'version', '-m', '-json', executable], env={})
            for label, change in invalid.items():
                with self.subTest(label=label):
                    inspect.return_value = json.dumps({**info, **change})
                    with self.assertRaisesRegex(ValueError, 'Windows x64 rclone'):
                        installer.verify_rclone('go', executable, {})

    def test_missing_ffmpeg_is_rejected(self):
        (self.application / 'ffmpeg.dll').unlink()
        with self.assertRaisesRegex(ValueError, 'ffmpeg.dll'):
            installer.verified_files(self.application)

    def test_changed_runtime_is_rejected(self):
        (self.application / 'ffmpeg.dll').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'ffmpeg.dll'):
            installer.verified_files(self.application)

    def test_unrecorded_config_is_not_shipped(self):
        (self.application / 'config.toml').write_text('private fixture')
        with self.assertRaisesRegex(ValueError, 'Unrecorded'):
            installer.verified_files(self.application)

    def test_windows_escape_paths_are_rejected(self):
        for path in ['../profile', 'C:/profile', 'resources/../../profile', 'resources\\file', 'CON', 'file.']:
            with self.subTest(path=path), self.assertRaises(ValueError):
                installer.safe_path(path)

    def test_failed_compilation_retains_the_previous_installer(self):
        self.assert_compiler_publish(1)

    def test_successful_compilation_publishes_complete_installer(self):
        self.assert_compiler_publish(0)

    def assert_compiler_publish(self, exit_code):
        compiler = self.application / 'compiler.py'
        compiler.write_text(
            'import sys\nfrom pathlib import Path\n'
            'out = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("-DSETUP_OUTPUT="))\n'
            'Path(out).write_bytes(b"new installer")\n'
            f'sys.exit({exit_code})\n')
        output = self.application / 'Setup.exe'
        output.write_bytes(b'previous verified installer')
        if exit_code:
            with self.assertRaises(subprocess.CalledProcessError):
                installer.compile_installer([sys.executable, str(compiler)], 'fixture.nsi', output)
            self.assertEqual(output.read_bytes(), b'previous verified installer')
        else:
            installer.compile_installer([sys.executable, str(compiler)], 'fixture.nsi', output)
            self.assertEqual(output.read_bytes(), b'new installer')
        self.assertFalse(list(self.application.glob('.win7-setup-*')))


if __name__ == '__main__':
    unittest.main()
