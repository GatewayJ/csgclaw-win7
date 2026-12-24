# CSGClaw Win7 桌面版

## TLDR

CSGClaw 业务源码保留在仓库原有目录，Win7 专用构建、补丁和测试集中在 `compat/win7`。
通过专用入口构建安装包后，用户双击 `Setup.exe` 安装，再从桌面快捷方式打开 CSGClaw。
Win7 安装包包含 Electron 桌面壳、Go 服务、Codex，以及可通过运行时管理页面离线启用的 DSH。

构建时以 npm 锁文件准备 DSH 依赖，并从固定发行物提取适配 Win7 的 Node.js 24.21.0。
构建机用 7-Zip 解包，并校验发行物和提取文件的 SHA-256。
用户点击安装时，CSGClaw 先验证随包启动器，再为当前用户启用它；该过程无需 npm 或连接软件源。
Node 补丁来源、版本和校验值见 `dshcli/node-source.json`。

## 仓库结构

```text
cli/、cmd/、internal/、web/、desktop/  上游 CSGClaw，保持原路径
compat/win7/                         Win7 兼容层和维护入口
compat/win7/codex/                   已适配的 Codex 完整源码，直接在这里维护
.cache/win7/csgclaw/                 自动生成的兼容源码，禁止手动维护
.cache/win7/codex/                   从仓库内 Codex 源码导出的临时构建目录
dist/win7/                          可交付的安装 EXE、SHA-256 与构建记录
dist/win7/app/                      安装器输入目录，不作为独立分发包
```

当前业务源码同步到主仓库 `main` 的原始提交 `7b93c98842b2e443c7836beaa384cda861e9da7e`（2026-12-23）。
默认桌面构建版本为 `0.14.0-beta.2`，安装包中的日期和源码提交标识构建快照。
HTTP 分站点登录直接继承上游 PR #787，已移除重复的 `http-opencsg-oauth.patch`。
头像等待状态和取消、工作租约、进程清理等通用修复已由主仓库 PR #721、#722 合入，不在 Win7 补丁中重复维护。
离线运行时恢复、重建确认和连接器配置修复已由 PR #739 合入，直接继承上游实现，相关重复补丁和 engine overlay 已移除。
Git 历史保留完整主仓库历史，后续兼容改动单独使用 `win7` scope 提交。
Win7 兼容实现集中在 `compat/win7/`，包括定制 Codex 完整源码。
其余跟踪文件与上游基线一致，唯一例外是兼容发布入口 `.github/workflows/release.yml`。
后续维护和上游同步规则见 [源码维护约定](SOURCE-MAINTENANCE.zh.md)。

## 构建桌面 App

构建主机使用 Python 3.12、Node 24、pnpm 11.1.3、make 和 `sources.lock.json` 固定的 NSIS 3.13。
macOS 可通过 `brew install makensis` 安装 NSIS。
服务与 CLI 使用 XTLS/go-win7 `patched-1.27.2` 工具链，不降级业务依赖。
云盘使用同一工具链编译 rclone v1.76.0，并启用 `cmount`。构建脚本根据 `sources.lock.json` 校验 rclone 源码和 WinFsp 2.2.26323 安装程序的 SHA-256。
构建时通过本地 HTTPS 服务验证 rclone 使用的证书配置。生成安装包前检查 `rclone.exe` 的目标平台、`cmount` 编译标签和 cgofuse 依赖。
编译完成后生成 `rclone-build.json`，记录程序校验值、源码版本及校验值、go-win7 版本和根证书文件校验值。重新打包时会核对这些记录。
`rclone.exe` 和 `winfsp-2.2.26323.msi` 与 `csgclaw.exe` 位于同一目录。后端使用相同的文件名和校验值验证 WinFsp 安装程序。
飞书 CLI `1.0.97` 也使用同一工具链从校验值固定的官方源码构建，并与固定版本的配套技能一起预装。
连接器优先导入安装目录中的已校验包，首次连接不再依赖 GitHub 下载或普通 Windows CLI 的系统要求。
桌面运行时固定为 Electron 22.3.27，Codex 的适配源码完整保存在 `compat/win7/codex`，上游基线为 `rust-v0.149.1`。
具体来源、补丁和运行时校验值见 `sources.lock.json`。
DSH 初始化最多等待两分钟，以容纳较慢的首次配置加载，并继续遵守调用方的取消和更早的截止时间。

```sh
python3.12 compat/win7/build-app.py \
  --go /path/to/go-win7/bin/go \
  --codex-bundle /path/to/verified/codex-win7-runtime
```

构建使用当前提交中的 Codex 源码，不再克隆上游或依赖其他本地 Codex 仓库。
`--codex-bundle` 需提供通过原生验收的 `codex.exe`、`winpty.dll`、`winpty-agent.exe` 和 `LICENSE.winpty`，脚本会校验其哈希。
需要重建 Codex 时，先运行 `prepare.py --codex`，再进入 `.cache/win7/codex`，按其中 `compat/win7/README.md` 的步骤构建并重复原生验收。
修改 Codex 时直接编辑 `compat/win7/codex` 并提交，临时构建目录不作为维护来源。
`patches/codex.patch` 仅保存首次适配的来源记录，不再重复应用。
更换运行时后须审核 `sources.lock.json`，不能用普通 Windows 最新 Codex 替换。

构建入口会准备隔离源码、安装冻结依赖、执行检查、构建 Web 资源与 Go 后台，再打包真实桌面 App。
服务由桌面程序自动启动和管理，用户不需要运行命令或打开外部浏览器。
Win7 版关闭普通 Windows 更新渠道，并保留原有安装校验逻辑及默认工作区沙箱。
安装包基于上述上游 main 快照构建；本地构建不附带 Windows 代码签名。

构建入口仅交付完整安装 EXE、SHA-256 校验文件和构建记录，不再生成运行版 ZIP。
正式构建开始前要求兼容源码已经提交；本机验收可添加 `--allow-dirty`，产物名称会明确带上 `dirty`。
CSGClaw 按当前用户安装，创建桌面、开始菜单及控制面板卸载入口。首次挂载云盘时，如果系统缺少 WinFsp，安装驱动需要管理员授权。
卸载仅删除安装器拥有的程序文件，保留配置、账号、会话、工作区及用户自行添加的文件。
覆盖安装和卸载前必须从托盘退出 CSGClaw；程序仍占用文件时安装器会停止。

已有经过校验的桌面目录时，可单独生成安装包，无需重新编译业务代码：

```sh
python3.12 compat/win7/build-installer.py --go /path/to/pinned-win7-go/bin/go
```

此入口会验证完整分发清单、DLL 和固定运行时的 SHA-256，拒绝缺少 `ffmpeg.dll`、被修改或混入未登记文件的目录。
安装器源码及其构建输入摘要另存为 `Setup.exe.build.json`，程序本身的源码版本仍以包内 `win7-build.json` 为准。
安装包按版本号、构建日期和真实源码 commit 命名，自动识别原安装目录并提供升级或同版本修复。
升级恢复和原生验收规则见 [安装和升级](INSTALLER-UPGRADE.zh.md)。

## 同步后续上游更新

每次获取最新的 `upstream/main`，保留主仓库原始提交和 SHA，仅将 Win7 提交 rebase 到其后。
Win7 历史保持线性，不创建同步 merge commit。
自行创建的修复、功能和构建提交均使用 `(win7)` scope，例如 `fix(win7): ...` 或 `feat(win7): ...`。
更新 `sources.lock.json` 中的上游基线后，重新运行构建入口。
构建时补丁无法应用会明确失败，不能忽略兼容冲突。
在 `compat/win7` 中调整补丁、配置或适配模块，审核哈希更新，再执行 Win7 原生验收。
不要修改 `.cache/win7` 来交付功能，也不要将原业务目录移动到新的子目录。

`patches/previous-desktop-port.patch` 保存同事此前的 Electron 22 方案，仅用于追溯，不会再次应用。
`REPORT.zh.md` 和 `verification-20261017.json` 记录此前 Go + Codex 验收，不能替代本轮桌面结果。
推送版本标签会触发兼容发布工作流，构建 Win7 x64 和麒麟 V10 amd64/arm64 安装包及校验文件。

## 原生验收

测试必须在 Win7 SP1 x64 内执行，交叉编译不能证明原生运行成功。
`tests/guest` 管理独立测试配置、核对安装文件及验证桌面拥有者退出后的 Go 回收。
`tests/webdriver` 通过仅监听虚拟机回环地址的对应 ChromeDriver 操作实际 App，场景位于 `tests/scenarios`。
`tests/tree` 创建可核验的父子进程，用于页面 Stop 和进程回收测试。
`processgroup` 适配 Win7 启动器和 PCA 的外层 Job，仅在外层策略允许时分离子进程，再加入 CSGClaw 自己的回收 Job。
外层策略禁止分离时保留限制并报告具体原因，不使用脱离回收机制的启动方式。
`tests/job` 用外层 Job 启动真实桌面 App，验证这类环境中的重建和聊天。
这些测试夹具不随用户桌面包分发。

首次验收应使用独立配置和用户数据目录，明确区分全新启动、已有配置、窗口关闭到托盘与完整退出。
对话完成须同时验证持久化 turn 终态和实际工具输出，取消须持有父子进程句柄并检查退出。
桌面测试还检查窗口受限尺寸、文件预览、内置浏览器隔离，以及 CLI 返回本应用 API 的调用链。

原生 Runtime 生命周期测试使用生成源码内的 Windows 测试入口。
该项验证包括取消、超时、后台任务、app-server 退出回收，以及后续会话恢复。
第三方登录、MCP 云服务和外部工具按依赖与凭据条件验收，不能用本地夹具宣称全部线上服务通过。

最新 main 同步结果见 [本轮回归记录](UPDATE-MAIN-20261019.zh.md)。
初始桌面验收见 [桌面验收报告](DESKTOP-ACCEPTANCE.zh.md)，复跑方法见 [原生测试说明](tests/README.zh.md)。

准备回复阶段的头像回归结果见 [验收记录](desktop-verification-pending-20261019.json)。
该项在 Win7 原生桌面 App 中单独验证工作状态先于进度消息到达的情况。

## 2026-11-05 main 同步

本轮同步主仓库最新 main，桌面版本标识更新为 `0.10.0-beta.5`，具体源码由安装包的日期和 commit 确定。
DSH 模块路径与启动等待、飞书授权地址识别、CLI 启动校验和原生 Windows 进程标识等修复直接继承 PR #814，已移除重复 overlay 和补丁。
保留兼容版飞书 CLI 预装、安装目录包发现、Chromium 108 删除弹框背景与按钮配色，并将旧预览缩放适配调整到最新组件。
已有原生验收记录仅对应原测试提交，不代表新基线重新通过原生验收。

## 2026-11-13 main 同步与连接器排查

本轮将三个已有 Win7 提交线性 rebase 到 `9096a27ca9c688f846055b5571d6320dad63babd` 之后，保留原有未提交适配。
前端兼容层迁移到上游 Web workspace 和 CSS Modules，保留 Chromium 108 的预览缩放与 PDF 适配。
Codex 的 Win7 子 Job 启动适配跟随上游 stderr 管理迁移至 diagnostics，HTML 预览服务改为显式跟踪并关闭连接。
新增可选真实 HTTP 检查，覆盖 MCP 市场和飞书授权地址、取消及重试。
飞书检查仅等待授权地址，不授予机器人或个人账号访问权限。
主机检查和 Win7 原生结果分别记录，不以交叉编译或旧报告代替当前原生验收。

Win7 的 HTTPS 与飞书长连接使用应用内固定来源的 Mozilla 根证书，并合并系统自定义信任、保留显式不信任证书的限制。
该适配不修改系统证书库，证书链、域名和有效期仍须通过验证。
同版本飞书 CLI 的兼容构建更新会根据已校验的预装清单刷新有效旧缓存，授权配置保存在独立目录。
来源和维护步骤见 [HTTPS 证书维护说明](httptrust/README.md)。
原生缓存升级检查额外使用 `CSGCLAW_TEST_OLD_CONNECTOR_PACKAGES` 指向旧安装包的连接器目录。

## Tag 发布与兼容构建

`release beta` 先发布主仓库 beta tag，再同步最新主仓库 main，最后为 Win7 main 打同名 tag。
Win7 专属改动保存在 `compat/`，`.github/workflows/release.yml` 是用户授权的唯一 CI 入口例外。
该入口调度 Win7 x64、麒麟 V10 amd64 和 arm64 的兼容构建，不能替换为上游普通桌面发布流程。
补发已有版本时在 main 手动运行工作流，指定原版本、`publish=true` 和 `target=all`，从原 tag 构建且不移动 tag。
固定依赖与兼容检查见 [兼容构建说明](CI.zh.md)。
