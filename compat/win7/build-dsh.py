#!/usr/bin/env python3
"""Stage the offline DSH runtime used by the Win7 desktop installer."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
INPUTS = ROOT / 'compat/win7/dshcli'
NODE_CACHE = ROOT / '.cache/win7/dsh-node'
NODE_PREFIX = 'resources/runtime/primary-runtime/dependencies/node/'


def verified(path, digest):
    if not path.is_file():
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == digest


def prepare_node():
    lock = json.loads((INPUTS / 'node-source.json').read_text())
    files = lock['files']
    cache = NODE_CACHE / lock['version']
    if all(verified(cache / Path(name).name, digest) for name, digest in files.items()):
        return cache
    archive_tool = shutil.which('7zz') or shutil.which('7z')
    if not archive_tool:
        raise RuntimeError('7-Zip is required to extract the pinned Win7 Node build')
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=NODE_CACHE) as temporary:
        temporary = Path(temporary)
        installer = temporary / 'source.exe'
        with urllib.request.urlopen(lock['installer']['url'], timeout=60) as response, installer.open('wb') as output:
            shutil.copyfileobj(response, output)
        if not verified(installer, lock['installer']['sha256']):
            raise ValueError('Win7 Node source installer checksum mismatch')
        archive = temporary / 'payload.7z'
        with archive.open('wb') as output:
            subprocess.run([archive_tool, 'x', '-so', installer, lock['installer']['archive_path']], stdout=output, check=True)
        subprocess.run([archive_tool, 'e', '-y', '-o' + str(temporary), archive,
                        *(NODE_PREFIX + name for name in files)], check=True)
        for name, digest in files.items():
            file = temporary / Path(name).name
            if not verified(file, digest):
                raise ValueError('Win7 Node payload checksum mismatch: ' + name)
            file.replace(cache / file.name)
    return cache


def build(output):
    node = prepare_node()
    npm = shutil.which('npm')
    if not npm:
        raise RuntimeError('npm from the build host Node.js installation is required')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        stage = Path(temporary) / 'dsh-offline'
        stage.mkdir()
        for name in ('package.json', 'package-lock.json', 'node-source.json', 'LICENSE.node-win7-port'):
            shutil.copy2(INPUTS / name, stage / name)
        subprocess.run([npm, 'ci', '--registry=https://registry.npmjs.org', '--os=win32', '--cpu=x64',
                        '--omit=dev', '--ignore-scripts', '--no-bin-links', '--no-audit', '--no-fund'],
                       cwd=stage, check=True)
        shutil.copy2(node / 'node.exe', stage / 'node.exe')
        shutil.copy2(node / 'LICENSE', stage / 'LICENSE.node')
        (stage / 'dsh.cmd').write_bytes(
            b'@echo off\r\nsetlocal\r\nset "PATH=%~dp0;%PATH%"\r\n'
            b'"%~dp0node.exe" "%~dp0node_modules\\@deepseek-ai\\dsh\\lib\\bin.js" %*\r\n'
        )
        archive = Path(temporary) / 'dsh-offline.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=3) as bundle:
            for entry in sorted(stage.rglob('*')):
                if entry.is_file():
                    bundle.write(entry, entry.relative_to(stage).as_posix())
        with archive.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        manifest = archive.with_suffix('.sha256')
        manifest.write_text(digest + '\n')
        archive.replace(output.with_suffix('.zip'))
        manifest.replace(output.with_suffix('.sha256'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.name != 'dsh-offline':
        parser.error('The output directory must be named dsh-offline')
    build(args.output.resolve())


if __name__ == '__main__':
    main()
