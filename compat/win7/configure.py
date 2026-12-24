#!/usr/bin/env python3
"""Apply Win7 build overlays to prepared sources, leaving upstream intact."""
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
COMPAT = ROOT / 'compat/win7'
SOURCE = ROOT / '.cache/win7/csgclaw'


def configure_http_trust(source, *, websocket=True):
    lock = json.loads((COMPAT / 'sources.lock.json').read_text())
    for name, expected in lock['http_trust']['files'].items():
        if hashlib.sha256((COMPAT / 'httptrust' / name).read_bytes()).hexdigest() != expected:
            raise ValueError('Win7 HTTPS trust checksum mismatch: ' + name)
    target = source / 'internal/win7httptrust'
    if target.exists():
        raise ValueError('Win7 HTTPS trust overlay conflicts with upstream')
    # rclone uses HTTP without the Gorilla dependency used by the desktop and Feishu.
    ignore = None if websocket else shutil.ignore_patterns('websocket_windows.go', 'roots_test.go')
    shutil.copytree(COMPAT / 'httptrust', target, ignore=ignore)


def configure_emoji_fonts(web):
    lock = json.loads((COMPAT / 'sources.lock.json').read_text())
    fonts = COMPAT / 'web/fonts'
    for name, expected in lock['emoji_font']['files'].items():
        if hashlib.sha256((fonts / name).read_bytes()).hexdigest() != expected:
            raise ValueError('Win7 emoji font checksum mismatch: ' + name)
    styles = web / 'src/shared/styles'
    (styles / 'fonts').mkdir(parents=True, exist_ok=True)
    for name in lock['emoji_font']['files']:
        shutil.copy2(fonts / name, styles / 'fonts' / name)
    shutil.copy2(COMPAT / 'web/emoji.css', styles / 'emoji.css')
    replace(styles / 'globals.css', '@import "./tokens.css";\n',
            '@import "./tokens.css";\n@import "./emoji.css";\n')
    replace(styles / 'tokens.css', 'Helvetica, Arial, sans-serif;',
            'Helvetica, Arial,\n    "CSGClaw Emoji", sans-serif;')


def replace(path, before, after):
    text = path.read_text()
    if text.count(before) != 1:
        raise ValueError(f'Compatibility context changed in {path}: {before[:60]}')
    path.write_text(text.replace(before, after), encoding='utf-8', newline='\n')


def configure_rclone(source):
    configure_http_trust(source, websocket=False)
    transport = source / 'fs/fshttp/http.go'
    replace(transport, '\t"github.com/rclone/rclone/lib/rest"\n',
            '\t_ "github.com/rclone/rclone/internal/win7httptrust"\n'
            '\t"github.com/rclone/rclone/lib/rest"\n')
    # NewTransportCustom inherits the default transport, then replaces its TLS
    # configuration. Keep the Win7 root pool and explicit distrust callback.
    replace(transport,
            '\tt.TLSClientConfig = &tls.Config{\n\t\tInsecureSkipVerify: ci.InsecureSkipVerify,\n\t}',
            '\tif t.TLSClientConfig == nil {\n\t\tt.TLSClientConfig = &tls.Config{}\n'
            '\t} else {\n\t\tt.TLSClientConfig = t.TLSClientConfig.Clone()\n\t}\n'
            '\tt.TLSClientConfig.InsecureSkipVerify = ci.InsecureSkipVerify')


def winfsp_constants(pin):
    return (f'\tInstallerName   = {json.dumps(Path(pin["url"]).name)}\n'
            f'\tInstallerURL    = {json.dumps(pin["url"])}\n'
            f'\tInstallerSHA256 = {json.dumps(pin["sha256"])}\n')


def configure_winfsp(source):
    # The on-demand installer verifies the MSI next to csgclaw.exe.
    pin = json.loads((COMPAT / 'sources.lock.json').read_text())['winfsp']
    replace(source / 'internal/winfsp/installer.go',
            '\tInstallerName   = "winfsp-2.1.25156.msi"\n'
            '\tInstallerURL    = "https://github.com/winfsp/winfsp/releases/download/v2.1/" + InstallerName\n'
            '\tInstallerSHA256 = "073a70e00f77423e34bed98b86e600def93393ba5822204fac57a29324db9f7a"\n',
            winfsp_constants(pin))


def main():
    configure_http_trust(SOURCE)
    configure_winfsp(SOURCE)
    for overlay, destination in [('api', 'internal/api'), ('connectorcli', 'internal/connectorcli')]:
        for original in (COMPAT / overlay).glob('*.go'):
            target = SOURCE / destination / original.name
            if target.exists():
                raise ValueError('Win7 overlay conflicts with upstream: ' + str(target.relative_to(SOURCE)))
            shutil.copy2(original, target)
    dsh = SOURCE / 'internal/dshcli'
    for original in (COMPAT / 'dshcli').glob('bundled*.go.in'):
        target = dsh / original.stem
        if target.exists():
            raise ValueError('Win7 DSH overlay conflicts with upstream: ' + str(target.relative_to(SOURCE)))
        shutil.copy2(original, target)
    # The offline Windows bundle must be selected before querying npm for Node requirements.
    replace(dsh / 'installer.go',
            '\tnodeRequirements, err := i.resolveNodeEnginesRange(ctx, packageName, registry)',
            '\tif info, handled, err := i.installBundledDSH(ctx, installRoot, report); handled || err != nil {\n'
            '\t\treturn info, err\n'
            '\t}\n'
            '\tnodeRequirements, err := i.resolveNodeEnginesRange(ctx, packageName, registry)')
    replace(dsh / 'provider.go',
            'func (p Provider) resolvePath() (string, error) {\n',
            'func (p Provider) resolvePath() (string, error) {\n'
            '\tif path, err := p.activatedBundledDSH(); path != "" || err != nil {\n'
            '\t\treturn path, err\n'
            '\t}\n')
    for original in (COMPAT / 'go').glob('*.go'):
        target = SOURCE / 'internal/runtime/codex' / original.name
        if target.exists():
            raise ValueError('Win7 Go overlay conflicts with upstream: ' + str(target.relative_to(SOURCE)))
        shutil.copy2(original, target)
    for original in (COMPAT / 'processgroup').glob('*.go'):
        target = SOURCE / 'internal/processgroup' / original.name
        if target.exists():
            raise ValueError('Win7 process group overlay conflicts with upstream: ' + str(target.relative_to(SOURCE)))
        shutil.copy2(original, target)
    desktop = SOURCE / 'desktop'
    package = json.loads((desktop / 'package.json').read_text())
    package['devDependencies']['electron'] = '22.3.27'
    package['devDependencies']['@types/node'] = '16.18.126'
    package['devDependencies']['@types/node-host'] = 'npm:@types/node@24.9.0'
    package['scripts']['test'] = package['scripts']['test'].replace('pnpm run build &&', 'pnpm run build && tsc -p tsconfig.test.json &&') + ' dist/main/updater.test.js dist/main/legacyWebContentsView.test.js dist/main/legacyViewportFit.test.js'
    (desktop / 'package.json').write_text(json.dumps(package, indent=2) + '\n', encoding='utf-8', newline='\n')
    replace(desktop / 'pnpm-workspace.yaml', 'allowBuilds:\n', 'allowBuilds:\n  electron: false\n')
    config = json.loads((desktop / 'tsconfig.json').read_text())
    config['compilerOptions'].update(target='ES2021', lib=['ES2021', 'DOM'])
    config['exclude'] = ['src/**/*.test.ts']
    (desktop / 'tsconfig.json').write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8', newline='\n')
    for name, target in [('updater.ts','src/main/updater.ts'),('updater.test.ts','src/main/updater.test.ts'),('tsconfig.test.json','tsconfig.test.json')]:
        shutil.copy2(COMPAT / 'desktop' / name, desktop / target)
    # Electron 22 already includes mediaTypes on the request handler's details.
    policy = desktop / 'src/main/permissionPolicy.ts'
    replace(policy, 'import type { MediaAccessPermissionRequest, Session }', 'import type { Session }')
    replace(policy, 'details as MediaAccessPermissionRequest', 'details')
    replace(desktop / 'src/main/sidecar/childEnvironment.ts', 'path.join(homeDirectory, ".docker", "bin")', 'path.posix.join(homeDirectory, ".docker", "bin")')
    replace(desktop / 'src/main/sidecar/childEnvironment.ts', 'path.join(homeDirectory, ".local", "bin")', 'path.posix.join(homeDirectory, ".local", "bin")')
    environment = desktop / 'src/main/sidecar/childEnvironment.ts'
    replace(environment, '[Text.UTF8Encoding]::new($false)', '(New-Object Text.UTF8Encoding)')
    replace(environment, '$parts = @($machine, $user) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }', '$parts = @(@($machine, $user) | Where-Object { $_ -and $_.Trim() })')
    replace(environment, '-not [string]::IsNullOrWhiteSpace($user)', '$user -and $user.Trim()')
    replace(environment, '-not [string]::IsNullOrWhiteSpace($machine)', '$machine -and $machine.Trim()')
    replace(environment, '[Console]::Out.Write(($result | ConvertTo-Json -Compress))', 'Add-Type -AssemblyName System.Web.Extensions\n$serializer = New-Object System.Web.Script.Serialization.JavaScriptSerializer\n[Console]::Out.Write($serializer.Serialize($result))')
    for name in ('legacyWebContentsView.ts', 'legacyWebContentsView.test.ts', 'legacyViewportFit.ts', 'legacyViewportFit.test.ts'):
        shutil.copy2(COMPAT / 'desktop' / name, desktop / 'src/main' / name)
    replace(desktop / 'src/main/windowManager.ts', 'import { NativeBrowserManager } from "./nativeBrowser";', 'import { NativeBrowserManager } from "./nativeBrowser";\nimport { installLegacyViewportFit } from "./legacyViewportFit";')
    replace(desktop / 'src/main/windowManager.ts', '    this.mainWindow = window;', '    this.mainWindow = window;\n    installLegacyViewportFit(window);')
    browser = desktop / 'src/main/nativeBrowser.ts'
    replace(browser, '  WebContentsView,\n', '')
    replace(browser, 'type Page = {', 'import { LegacyWebContentsView as WebContentsView } from "./legacyWebContentsView";\n\ntype Page = {')
    replace(browser, 'this.window.contentView.addChildView(view);', 'view.attach(this.window);')
    replace(browser, 'this.window.contentView.removeChildView(page.view);', 'page.view.detach();')
    replace(browser, 'contents.on("will-frame-navigate", (event) => {\n      if (!event.isMainFrame && !event.url.startsWith("file:")) return;', 'contents.on("will-navigate", (event, url) => {')
    replace(browser, 'browserURL(event.url, this.appOrigin());', 'browserURL(url, this.appOrigin());')
    replace(browser, 'request.action === \"back\" &&\n        contents.navigationHistory.getActiveIndex() > 0', 'request.action === \"back\" && contents.canGoBack()')
    replace(browser, 'contents.navigationHistory.goToIndex(\n          contents.navigationHistory.getActiveIndex() - 1,\n        )', 'contents.goBack()')
    replace(browser, 'contents.navigationHistory.getActiveIndex() + 1 <\n          contents.navigationHistory.length()', 'contents.canGoForward()')
    replace(browser, 'contents.navigationHistory.goToIndex(\n          contents.navigationHistory.getActiveIndex() + 1,\n        )', 'contents.goForward()')
    replace(browser, 'contents.navigationHistory.getActiveIndex() > 0', 'contents.canGoBack()')
    replace(browser, 'contents.navigationHistory.getActiveIndex() + 1 <\n        contents.navigationHistory.length()', 'contents.canGoForward()')
    web = SOURCE / 'web/packages/app'
    configure_emoji_fonts(web)
    package = json.loads((web / 'package.json').read_text())
    package['devDependencies'].pop('@tailwindcss/vite')
    package['devDependencies'].update(tailwindcss='3.4.17', postcss='8.5.6', autoprefixer='10.4.21')
    (web / 'package.json').write_text(json.dumps(package, indent=2) + '\n', encoding='utf-8', newline='\n')
    for name in ['postcss.config.js','tailwind.config.js']:
        shutil.copy2(COMPAT / 'web' / name, web / name)
    replace(web / 'vite.config.ts', 'import tailwindcss from "@tailwindcss/vite";\n', '')
    replace(web / 'vite.config.ts', '    tailwindcss(),\n', '')
    replace(web / 'vite.config.ts', '  build: {\n', '  build: {\n    target: "chrome108",\n    cssTarget: "chrome108",\n')
    replace(web / 'src/shared/styles/globals.css', '@layer theme, utilities;\n\n@import "tailwindcss/theme.css" layer(theme);\n@import "tailwindcss/utilities.css" layer(utilities);\n', '')
    with (web / 'src/shared/styles/globals.css').open('a', encoding='utf-8', newline='\n') as styles:
        styles.write('\n@tailwind utilities;\n')
    for directory in ('desktop', 'web'):
        shutil.copy2(COMPAT / directory / 'pnpm-lock.yaml', SOURCE / directory / 'pnpm-lock.yaml')
    print('Configured isolated Electron 22 / Chromium 108 build')


if __name__ == '__main__':
    main()
