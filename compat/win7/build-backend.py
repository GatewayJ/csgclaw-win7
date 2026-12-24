#!/usr/bin/env python3
"""Build the native Win7 Go service and CLI without downgrading dependencies."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from compat.win7 import ci, configure
from compat.win7.distribution import rclone_record
from compat.win7.version import app_version
COMPAT = ROOT / 'compat/win7'


def build_drive(go, output, lock, env):
    version = lock['rclone']['version']
    archive = ci.download(f'https://proxy.golang.org/github.com/rclone/rclone/@v/{version}.zip',
                          lock['rclone']['sha256'], f'rclone-{version}.zip')
    winfsp = lock['winfsp']
    msi = ci.download(winfsp['url'], winfsp['sha256'], Path(winfsp['url']).name)
    with tempfile.TemporaryDirectory(dir=ROOT / '.cache/win7') as directory:
        ci.extract_zip(archive, directory)
        source = Path(directory) / 'github.com/rclone' / f'rclone@{version}'
        configure.configure_rclone(source)
        test = Path(directory) / 'https_test.go'
        shutil.copy2(COMPAT / 'rclone/https_test.go.in', test)
        host = {k: v for k, v in env.items() if k not in ('GOOS', 'GOARCH')}
        subprocess.run([go, 'test', '-mod=readonly', test], cwd=source, env=host, check=True)
        # The Windows cmount backend loads WinFsp at runtime even with CGO disabled.
        subprocess.run([go, 'build', '-mod=readonly', '-buildvcs=false', '-trimpath', '-tags', 'cmount',
                        '-ldflags', '-s -w -X github.com/rclone/rclone/fs.VersionSuffix=',
                        '-o', output / 'rclone.exe', '.'], cwd=source, env=env, check=True)
        shutil.copy2(source / 'COPYING', output.parent / 'LICENSE.rclone')
    shutil.copy2(msi, output / msi.name)
    record = rclone_record(lock, ci.digest(output / 'rclone.exe'))
    (output.parent / 'rclone-build.json').write_text(json.dumps(record, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--go', type=Path, required=True, help='XTLS/go-win7 patched-1.27.2 go executable')
    parser.add_argument('--codex-bundle', type=Path, required=True, help='Directory containing the verified Codex/WinPTY set')
    parser.add_argument('--skip-web', action='store_true', help='Use already built assets in prepared sources')
    args = parser.parse_args()
    source = ROOT / '.cache/win7/csgclaw'
    if not (source / 'go.mod').is_file():
        parser.error('Run compat/win7/prepare.py first')
    lock = json.loads((COMPAT / 'sources.lock.json').read_text())
    installer = source / 'internal/winfsp/installer.go'
    if not installer.is_file() or configure.winfsp_constants(lock['winfsp']) not in installer.read_text():
        parser.error('WinFsp settings are out of date. Run prepare.py --codex and configure.py again.')
    env = dict(os.environ, GOTOOLCHAIN='local', GOWORK='off', CGO_ENABLED='0')
    go = args.go.resolve()
    goroot = Path(subprocess.check_output([go, 'env', 'GOROOT'], env=env, text=True).strip())
    ci.verify_win7_go(goroot, lock)
    if not args.skip_web:
        subprocess.run(['make', 'build-web'], cwd=source, env=env, check=True)
    output = ROOT / 'dist/win7/backend/csgclaw/bin'
    output.mkdir(parents=True, exist_ok=True)
    env.update(GOOS='windows', GOARCH='amd64')
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    built = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    # This custom desktop bundle retains the upstream local-install guard;
    # it must not opt into the ordinary Windows release updater.
    flags = (f'-s -w -X csgclaw/internal/version.Version=v{app_version(lock)}+local '
             f'-X csgclaw/internal/version.Commit={commit} '
             f'-X csgclaw/internal/version.BuildTime={built}')
    for name in ('csgclaw', 'csgclaw-cli'):
        subprocess.run([go, 'build', '-ldflags', flags, '-o', output / (name + '.exe'), './cmd/' + name], cwd=source, env=env, check=True)
    build_drive(go, output, lock, env)
    for name in ('codex.exe', 'winpty.dll', 'winpty-agent.exe', 'LICENSE.winpty'):
        original = args.codex_bundle / name
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        if digest != lock['runtime'][name]['sha256']:
            raise ValueError(f'Runtime hash mismatch: {name}; native validation is required before replacing it')
        shutil.copy2(original, output / name)
    subprocess.run([sys.executable, str(COMPAT / 'build-connectors.py'), '--go', go,
                    '--output', str(output / 'connector-packages')], check=True)
    subprocess.run([sys.executable, str(COMPAT / 'build-dsh.py'), '--output', str(output / 'dsh-offline')], check=True)
    for source, name in [(ROOT / 'LICENSE', 'LICENSE.csgclaw'), (goroot / 'LICENSE', 'LICENSE.go'), (ROOT / '.cache/win7/codex/LICENSE', 'LICENSE.codex'), (ROOT / '.cache/win7/codex/NOTICE', 'NOTICE.codex')]:
        shutil.copy2(source, output.parent / name)
    shutil.copy2(COMPAT / 'httptrust/LICENSE.MPL-2.0', output.parent / 'LICENSE.ca-certificates')
    print(output.parent)


if __name__ == '__main__':
    main()
