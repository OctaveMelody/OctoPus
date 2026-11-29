# 章鱼简谱

[English](README.md) | **简体中文**

**章鱼简谱：玩转八度，轻松制谱。**

章鱼简谱是一款桌面简谱编辑器。

## 功能

- 支持 Windows、Linux 以及配备 Apple 芯片的 Mac。
- 使用[番茄简谱](http://zhipu.lezhi99.com)的 JPS（Jianpu Script）格式编写乐谱，渲染效果力求与番茄简谱一致。
- 编辑 JPS 源码时可实时查看 SVG 预览。
- 将 JPEG、PNG 简谱图片或 PDF 乐谱转成可编辑的 JPS 草稿。
- 将乐谱导出为 SVG、PDF、PNG 或 JPEG。
- 可在普通布局和转录布局之间切换。
- 支持无界面模式，便于编写脚本或接入 AI 自动化流程。

## 下载与安装

请从[章鱼简谱 GitHub 官方发布页](https://github.com/OctaveMelody/OctoPus/releases)直接下载最新版，
并选择适用于你操作系统的安装包。

- **Windows：** 下载安装程序 `OctoPus_<版本>_x64_win64_setup.exe`，或便携 ZIP
  `OctoPus_<版本>_x64_win64_portable.zip`。Windows 需要 WebView2；多数系统已安装。PDF 转录
  还需要在 PATH 中安装 Poppler 工具，详见[环境说明](ENVIRONMENT.zh-CN.md)。
- **macOS 26 或更高版本（Apple Silicon）：** 下载并打开 `OctoPus_<版本>_arm64_macos.dmg`，将
  **章鱼简谱**拖入「应用程序」文件夹。该应用尚未使用 Apple Developer ID 签名或公证，因此首次启动时，Gatekeeper
  可能会阻止打开并显示应用已损坏的警告。将应用复制到「应用程序」后，打开「终端」并运行：

  ```bash
  sudo xattr -cr /Applications/OctoPus.app
  ```

  该命令会递归清除 app 包的扩展属性，其中包括触发 Gatekeeper 拦截的隔离标记。请仅对从 GitHub
  官方发布页下载的应用运行此命令，然后从「应用程序」启动章鱼简谱。
- **Linux：** 从发布页下载章鱼简谱 AppImage，赋予可执行权限后运行：

  ```sh
  chmod +x OctoPus_*_linux.AppImage
  ./OctoPus_*_linux.AppImage
  ```

## 无界面命令

`OctoPus-Skill` 可以调用随应用发布的引擎，无需打开窗口。

- 在 Windows 上，打开安装目录或便携版目录，运行 `octopus.exe` 旁的命令行程序。

  ```powershell
  .\octopus-cli.exe capabilities --json
  .\octopus-cli.exe transcribe scan.png --out draft.jps --issues issues.json --json
  .\octopus-cli.exe inspect draft.jps --json
  .\octopus-cli.exe export draft.jps --format svg --out-dir pages --json
  .\octopus-cli.exe export draft.jps --format pdf --out score.pdf --json
  ```

- 在 Linux 上，运行 AppImage，先传入 `--headless`，再传入相同的命令参数。
- 在 macOS 上，运行应用包内 `Contents/MacOS` 目录中的可执行文件，先传入 `--headless`，再传入相同的命令参数。

## 运行 Windows 便携版

要运行本地构建的 Windows 便携版，请打开 `dist/<target>/portable/` 中的 `octopus.exe`。请将可执行文件与程序资源、Python 引擎和示例乐谱保留在同一目录。运行程序需要 WebView2。

## 源码构建

请在目标操作系统上构建。下面的步骤从只有 Python 的机器开始，一步步把环境准备到可以构建。配置需要
uv 0.12.21 或更新版本（包含 0.13.x）、
Node.js 和 npm（版本见 `.node-version` 和 `.npm-version`）、`rust-toolchain.toml` 指定版本的 Rust，
以及 Tauri CLI。`scripts/install_node.py` 会从官方安装包装上固定版本的 Node.js 和 npm，不需要 Node
版本管理器；当前终端找不到 `npm` 时，配置脚本会自动运行它。配置脚本和构建启动器都会校对这些版本，
并指出缺少的工具。版本原因和其他选项见[环境说明](ENVIRONMENT.zh-CN.md)。

### 在 Linux 和 macOS 上配置

Linux 请先安装[系统依赖包](ENVIRONMENT.zh-CN.md#linux-系统依赖包)；macOS 请先安装 Xcode 命令行工具。
然后按顺序执行下面的命令。

```sh
# 请完整克隆历史；浅克隆无法生成构建号。
git clone https://github.com/OctaveMelody/OctoPus.git && cd OctoPus

# Debian/Ubuntu 系统依赖包。
sudo apt-get update && sudo apt-get install -y build-essential pkg-config \
  libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev librsvg2-dev poppler-utils

# Rust；首次使用时 rustup 会安装固定版本的工具链。
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source "$HOME/.cargo/env"

# 按固定版本安装 Node.js 和 npm。只需要 Python 3，不用 nvm、curl 或 tar。
python3 scripts/install_node.py

# 先装 Tauri CLI，再把 uv 装进由 Git 忽略的 .tools/ 目录，并加入当前终端的 PATH。
cargo install tauri-cli --version 2.11.5 --locked
bash scripts/install-uv.sh && source scripts/env.sh

# 创建 .venv，准备 OCR 模型，按锁定文件安装前端依赖。
python3 scripts/setup.py
```

### 在 Windows 上配置

安装 [Windows 构建工具](ENVIRONMENT.zh-CN.md#windows-构建工具)，包括 Microsoft C++ 生成工具和
WebView2 运行时。然后在 PowerShell 中按顺序运行下面的命令。

```powershell
# 请完整克隆历史；浅克隆无法生成构建号。
git clone https://github.com/OctaveMelody/OctoPus; cd OctoPus

# Rust；首次使用时 rustup 会安装固定版本的工具链。
winget install Rustlang.Rustup

# 按固定版本安装 Node.js 和 npm。只需要 Python。
py scripts\install_node.py

# 先装 Tauri CLI，再装 uv。Windows 不使用 Bash 脚本。
cargo install tauri-cli --version 2.11.5 --locked
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 重新打开 PowerShell，让 rustup 和 uv 的 PATH 生效，然后创建 .venv、准备 OCR 模型，
# 并按锁定文件安装前端依赖。
py scripts\setup.py
```

### 构建 Linux AppImage

配置完成后构建 AppImage。

```sh
python3 scripts/build_portable.py --bundles appimage
```

### 构建 macOS DMG

在配备 Apple 芯片的 Mac 上，按上面 Linux 和 macOS 的步骤配置完成后构建 DMG。

```sh
python3 scripts/build_portable.py --bundles dmg
```

### 构建 Windows 便携版或安装程序

配置完成后构建便携版。

```powershell
py scripts\build_portable.py
```

如需构建 NSIS 安装程序，请运行以下命令。

```powershell
py scripts\build_portable.py --bundles nsis --no-portable-zip
```

## 识谱

章鱼简谱使用 RapidOCR 和 ONNX Runtime 将乐谱图片和 PDF 转成 JPS 草稿。较小、模糊或重叠的符号可能漏识或误识，使用前请对照原稿检查。如果音符数字的识别结果一致性较低，或草稿与原稿差异明显，程序会提示复查。点击提示可查看原稿上的对应区域。如果提示关联到草稿中的具体音符，程序也会定位到该音符。

## 用户手册

在程序中打开**帮助 → 快速上手**可查看入门指南，打开**帮助 → 用户手册**可查阅完整说明。快速上手指南有[英文版](docs/QUICKSTART.md)和[简体中文版](docs/QUICKSTART.zh-CN.md)。[中英文离线手册](docs/user-manual/index.html)介绍编辑流程、支持的 JPS 记谱方式和当前限制，随 Windows 便携 ZIP、Linux AppImage 等发布包提供。另有[英文 PDF](docs/PDF/OctoPus-User-Manual-en.pdf)和[中文 PDF](docs/PDF/OctoPus-User-Manual-zh-CN.pdf)。

JPS 格式详见[番茄简谱 JPS 规范](https://github.com/yetist/jianpu-spec)。

## 后续计划

| 计划功能 | 目标版本 | 说明 |
| --- | --- | --- |
| 内置大语言模型接入，供 AI 智能体使用 | 2.0 | 需要 API 密钥 |
| MusicXML 导入和导出 | 2.0 | |
| LilyPond 源文件导入 | 2.0 | |
| MIDI 导入和导出 | 2.0 | 可能加入音频播放 |
| 为音符和歌词设置颜色 | 待定 | 需要扩展 JPS 格式 |
| 提高识谱准确率 | 持续改进 | |

## 免责声明

章鱼简谱根据 GNU 通用公共许可证第 3 版（GPLv3）发布。本软件免费提供，作者不作任何担保，也不对因使用本软件造成的直接或间接损失承担责任。

本项目的开发和后续维护会使用 AI 辅助工具。
