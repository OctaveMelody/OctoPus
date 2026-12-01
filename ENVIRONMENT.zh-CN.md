# 生产版运行与构建环境

[English](ENVIRONMENT.md) | **简体中文**

本仓库可独立运行和构建。依赖清单、锁定文件、环境准备脚本和构建程序不得读取
OctoPus-dev 中的开发测试、审计依赖、行为说明或开发环境。

## 仓库结构

- `pyproject.toml`：Python 包元数据、依赖声明和可选依赖组。
- `uv.lock`：精确依赖版本；使用 `uv sync --locked` 实现可复现安装。
- `.python-version`、`.node-version`、`.npm-version`、`rust-toolchain.toml`：工具链版本。
- `scripts/`：可执行的环境准备辅助脚本。
- `.venv/`、`ui/web/node_modules/`：仓库内的依赖安装目录，由 Git 忽略。

`ENVIRONMENT.md` 及本中文版提供供人阅读的说明。本 uv 项目不需要另行维护
`requirements.txt`；依赖声明和锁定文件是依据。如需使用 pip 工具，可在本仓库根目录导出：

```sh
uv export --locked --extra transcription --no-emit-project --output-file /tmp/octopus-requirements.txt
```

导出文件只列出第三方依赖。在选定的虚拟环境中，另用
`python -m pip install --no-deps -e .` 安装本仓库。锁定文件变更后应重新导出。
参见 [uv 项目结构](https://docs.astral.sh/uv/guides/projects/)。

Linux 和 macOS 使用 `python3 scripts/setup.py`，Windows 使用 `py scripts\setup.py` 准备生产环境。准备
期间会下载并校验固定版本的 OCR 模型，默认缓存在 Git 忽略的 `build/ocr-model-cache` 中。
已有的有效模型可离线复用。缺少模型时，配置脚本需要访问官方模型来源。可设置
`OCTOPUS_OCR_MODEL_DIR` 来指定其他缓存目录。准备完成后，Linux 和 macOS 运行 `python3 scripts/build_portable.py`，Windows 运行
`py scripts/build_portable.py`。启动器会自行定位仓库和生产虚拟环境，也可在其他工作目录通过
完整脚本路径调用。这样源码侧检查与冻结引擎收集的依赖保持一致。

## 锁定依赖

- 需要 Python 3.12 或更新版本。原生引擎构建和 CI 使用 `.python-version` 指定的版本。
- Python 运行与导出依赖：`pyproject.toml` 和 `uv.lock`。
- OCR：`transcription` 可选依赖组锁定 `rapidocr==3.10.0`、`onnxruntime==1.30.0` 和
  `opencv-python-headless==5.0.0.93`。无界面版 OpenCV 仍提供 `cv2`，请勿同时安装常规版
  或 contrib 版。唯一的默认方案使用 PP-OCRv6 Small 进行检测和识别，使用 PP-OCRv4 Mobile
  判断文字方向。多语种模型同时支持中英文。CPU 推理使用 2 个算子内线程和 1 个算子间线程。
  应用随包提供三个经过校验的模型，可离线运行。校验值、许可和准备步骤见
  [模型说明](docs/OCR_MODELS.md)。

  在 Linux 上，如果集成章鱼简谱的应用先导入 `onnxruntime`，请在该次导入前设置
  `ORT_DISABLE_TELEMETRY=1`。章鱼简谱会在加载 `octopus.transcription` 时设置默认值。
- 引擎冻结打包：`desktop-build` 可选依赖组，PyInstaller 6.22.3。
- Node.js 24.22.3（`.node-version`）、npm 11.19.1（`.npm-version`）；前端锁定文件为
  `ui/web/package-lock.json`。
- Rust 1.98.1（`rust-toolchain.toml`），Cargo 锁定文件为 `ui/Cargo.lock`。
- Tauri CLI 2.11.5：`cargo install tauri-cli --version 2.11.5 --locked`。
- uv 0.12.21 或更新版本（包含 0.13.x）；uv 属于主机环境工具，只要求最低版本而不是精确锁定。
  这些锁定文件由 uv 0.12.21 准备并验证，锁定文件为 `revision = 3`，uv 0.12.21 及之后的版本都能
  读取，因此使用 0.13.x 等较新版本的 uv 执行 `uv sync --locked` 会解析出相同的锁定版本。

请安装主机工具并将它们加入 PATH。全新克隆包含构建脚本和依赖锁定文件。配置脚本会创建
`.venv` 和 `ui/web/node_modules`，构建时会生成 `build/` 和 `dist/`。这些目录均由 Git 忽略。

在 Linux 或 macOS 上，也可运行 `bash scripts/install-uv.sh`。脚本会创建一个由 Git
忽略的本地目录并安装 uv。安装后，在当前 Bash 终端运行 `source scripts/env.sh`，
即可将 uv 加入 PATH。

`python3 scripts/install_node.py` 只需 Python 即可安装固定版本的 Node.js 和 npm。
脚本依据 nodejs.org 随压缩包发布的 SHA-256 校验值验证下载内容。
`scripts/setup.py` 找不到 Node.js 或 npm 时会自动调用它。
具体步骤见[源码构建说明](README.zh-CN.md#源码构建)。Rust 需另行安装。

## Windows 构建工具

请在 x64 Windows 上构建。安装 Visual Studio 2022 Build Tools，选中
**使用 C++ 的桌面开发**工作负载，并安装 MSVC v143 和 Windows 10 或 11 SDK。
构建脚本会查找 Visual Studio，并在需要时载入 x64 编译环境。运行程序需要
Microsoft Edge WebView2 Evergreen Runtime。

## Linux 系统依赖包

Ubuntu/Debian 原生构建需要：

```sh
sudo apt-get update
sudo apt-get install -y build-essential pkg-config libwebkit2gtk-4.1-dev libgtk-3-dev \
  libayatana-appindicator3-dev librsvg2-dev poppler-utils
```

通过 Debian 包安装后，应用使用包管理器安装的 GTK/WebKit 运行库及 `poppler-utils`；
内置 Python 引擎无需另行安装 Python。请保留相邻的 engine/examples/docs 资源。
Linux 生产包包含经过验证的乐谱字体集。Windows/macOS 桌面版不包含 13 种程序乐谱字体，
而是使用已安装的操作系统字体及兼容的已安装替代字体。离线手册另带少量 Noto Sans SC 子集。
开发仓库中的权威参考语料对比需要安装 Microsoft YaHei、SimHei、SimSun 和 Arial。
替换字体会改变渲染结果，不能据此证明与参考输出一致。

## PDF 转录工具

各平台的 PDF 转录都需要将 Poppler 的 `pdfinfo`、`pdftotext` 和 `pdftoppm` 加入 PATH。
Windows 安装包不包含这些工具。请安装可信的 Poppler 发行版，将其 `bin` 目录加入 PATH，
然后重新启动章鱼简谱。

## 环境准备与源码运行

确认主机工具已加入 PATH 后，在仓库根目录运行配置脚本。Linux 和 macOS 使用以下命令。

```sh
python3 scripts/setup.py
```

Windows 在 PowerShell 中运行以下命令。

```powershell
py scripts\setup.py
```

配置脚本用 uv 创建 `.venv`，准备 OCR 模型，并按锁定文件安装前端依赖。
生产构建脚本会自动使用 `.venv`。配置完成后，各平台都可用 `uv run` 在该环境中运行命令。

```sh
uv run --no-sync octopus render samples/jps_files/Symbols.jps --out-dir build/symbols
uv run --no-sync python -m ui.engine
```

引擎从标准输入逐行读取 JSON，并将响应写入标准输出。只需 Python 运行环境时，可在当前平台的
配置命令中加上 `--runtime-only`。可选 `pixel` 依赖组支持通过浏览器 DOM 导出 SVG，
需要执行 `uv run --extra pixel playwright install chromium`；该功能不打包进离线引擎。
可选 `quality` 依赖组提供与生产仓库 CI 相同的 Python 检查：

```sh
uv run --locked --group quality --extra transcription --extra pixel ruff check src ui/engine tools
uv run --locked --group quality --extra transcription --extra pixel mypy src ui/engine
```

## 批量导出与桌面引擎能力

生产 Python 命令行提供文件夹导出，不会覆盖已有文件：

```sh
uv run --locked octopus batch-export scores --out combined.pdf
uv run --locked octopus batch-export scores --out-dir exported --format pdf --recursive
uv run --locked octopus batch-export scores --out-dir images --format png --dpi 300
```

`ui.engine` 桌面握手提供仅检查语法的 `parse` 操作及 PNG 能力。转录先返回带请求标识、
大小受限的进度帧，最后返回一份结果。原生取消会停止独立转录进程树，并使待插入草稿失效；
预览进程独立。旧 HTTP/文件/恢复协议及审计入口仅保留在 OctoPus-dev，不进入生产分发包。

桌面版覆盖导出中断后，下次启动会尝试将原文件恢复到空出的目标路径。如果目标路径已有文件，章鱼简谱会保留该文件并显示原文件的备份位置。草稿恢复快照上限为 64 MiB，较大的乐谱源码会以紧凑格式保存。

桌面工作进程的 JSON 请求上限为 52 MiB，可容纳 8 MiB JPS 源文件转义后的请求。响应上限为 64 MiB。

桌面协议 2.0.0 的转录请求仅接受由应用管理的参考文件路径。请求和结果均无 OCR 模式字段。
工作进程会拒绝旧协议和旧的模式字段。新建和追加转录时，每张 PDF 页面和每个裁剪区域都使用
默认方案。JPS 不保存方案信息，转录草稿仍需对照原稿复核。

构建前设置 `VITE_UPDATE_CHECK_ENABLED=false` 可隐藏“帮助 → 检查更新”。默认仍显示此项；
该开关只改变菜单，不移除更新代码，也不改变版本号。

## 构建安装包

默认在本机执行构建和检查。只有明确要求时才使用 GitHub API、`gh`、托管运行器或查看工作流状态。
如需在本机测试 CI，请使用下文的本地 CI 脚本。

开发期间通常只构建本机便携版。Linux 和 macOS 运行 `python3 scripts/build_portable.py`，
Windows 运行 `py scripts/build_portable.py`。需要安装包时，Linux 加上 `--bundles appimage`，
Windows 加上 `--bundles nsis`，macOS 加上 `--bundles dmg`。Windows 可加上
`--no-portable-zip`，仅发布安装程序，同时保留对便携目录的冒烟检查。
启动器使用仓库锁定的环境，构建器会在编译前检查 Python、Node/npm、
Rust/Cargo、Tauri CLI 和系统依赖。它先构建前端与引擎，再调用 Tauri，并关闭本次调用中的
嵌套预构建钩子。Windows 需要 Microsoft C++ Build Tools 和 WebView2；Rust/PyInstaller
目标架构必须与运行 Python 的主机一致，不支持引擎交叉编译。macOS 桌面包仅支持 Apple Silicon，要求
macOS 26.0 或更高版本。本机打包需使用配备 Apple 芯片的 Mac。GitHub Actions 在
`macos-26` 运行器中构建并检查挂载后的 DMG。当前安装包未签名、未公证。

GitHub Actions 支持手动构建三种平台的安装包，也可在发布版本时运行综合工作流。手动运行可用
`source_ref` 指定分支、标签或提交，各任务使用同一个解析后的提交。发布事件使用该事件的标签，
手动运行未指定 `source_ref` 时使用所选提交历史中最近的已发布标签。可选的 `release_tag`
必须指向同一个提交，工作流才会上传产物。上传前，Windows 和 Linux 会用安装包内的工作进程
检查协议握手、乐谱渲染和 OCR。

仅构建便携版会保留暂存的安装包。重试 AppImage 打包时，Git 跟踪的文件和未被忽略的新增文件都须与部署时一致。
源文件的符号链接须指向普通文件。构建器会校验链接目标、文件内容及可执行权限。
更改这些文件后，或使用旧版构建器留下的暂存目录时，请重新完整构建 AppImage。

Linux x86_64 AppImage 使用
`python3 scripts/build_portable.py --bundles appimage`。linuxdeploy 完成部署后，构建器复用 Tauri
的 AppImage 输出插件打包。首次构建可由插件下载 runtime；离线重试可使用
`LDAI_RUNTIME_FILE` 指定的 runtime 或本地缓存。构建器只发布最终产物，保留目标目录中的其他 AppImage。
部署诊断保存在
`build/cargo/appimage-build.log`；其他部署错误会停止构建。失败后只重试打包时，运行
`python3 scripts/build_portable.py --package-appimage-only`；原构建若指定了 `--target`，这里也使用相同参数。
续打命令要求 AppDir 已通过完整部署检查且对应当前生产提交；旧的未验证暂存记录需要重新完整构建。
Linux 无界面命令仅在从启动器对应的 AppDir 运行时，才使用启动器传入的原始工作目录解析相对路径。
本地反复构建可添加 `--incremental`，让 Cargo
复用 release 编译数据，但会占用更多磁盘。冻结引擎的 PyInstaller 缓存保留在
`build/pyinstaller-cache`；构建环境改变后可删除该目录以强制重新分析。

发布文件统一命名为 `OctoPus_{version}_{arch}_{os}_{purpose}.{ext}`，其中架构为 `x64` 或
`arm64`，系统为 `win64`、`linux` 或 `macos`。AppImage 和 DMG 省略用途后缀，例如
`OctoPus_1.0.0_x64_linux.AppImage` 和 `OctoPus_1.0.0_arm64_macos.dmg`。Windows 构建会生成
便携 ZIP，例如 `OctoPus_1.0.0_x64_win64_portable.zip`。使用 `--bundles nsis` 时还会生成
`OctoPus_1.0.0_x64_win64_setup.exe`。检查通过的
`dist/<target-triple>/portable/` 目录仅供本机启动和冒烟检查；Linux 发布包为 AppImage。
Windows ZIP 发布会重试临时文件共享锁；重试仍失败时，恢复上一个便携目录并保留原有 ZIP。

手动设置的应用版本是仓库根目录 `VERSION` 文件中的 SemVer 值，不带开头的 `v`。当前版本为
`1.0.0`。发布时应有意更新 `VERSION`；Git 标签和当前时间不会改变应用版本。`build.py`
会校验该值并注入 Tauri 和前端；`package.json` 和源码中的字面值不是应用版本来源。

修改 `VERSION` 时，请同步更新 Python 软件包和运行时版本（`pyproject.toml` 和
`src/octopus/__init__.py`），以及桌面应用的 Rust crate 版本（`ui/web/src-tauri/Cargo.toml`），
并刷新两个锁定文件。打包前，构建脚本会检查这三处声明是否与 `VERSION` 一致。

更新检查器会将该 SemVer 值与 GitHub 最新正式版比较。预发布标识区分大小写。选择预发布
版本号时，请按 SemVer 规则检查其排序。

数字构建号为 OctoPus 产品仓库 `HEAD` 可达的提交数（`git rev-list --count HEAD`）。同时显示的
短 SHA 用于标识确切的产品提交。`build.py` 始终相对于脚本所在目录读取 Git 元数据，因此从
OctoPus-dev 调用生产构建脚本时，不会使用 OctoPus-dev 的提交数或 SHA；仅修改 OctoPus-dev
不会改变生产版本或构建标识。必须获取产品仓库完整 Git 历史；浅克隆会被拒绝，因为无法计算
完整提交数。产品工作树中的未提交更改可能改变二进制文件，却不会改变基于提交的标识；发布构建前请先提交产品代码。打包请使用 `scripts/build_portable.py`；直接调用 Tauri 会绕过版本和构建号生成。

`build.py` 在 `build/` 下构建前端、引擎和原生应用，并按上述命名规则将安装包发布到
`dist/<target-triple>/`。目录发布会对临时访问错误进行有限重试，必要时复制已验证的暂存文件，
并在失败时恢复上一个输出。引擎通过字形检查、协议握手及渲染冒烟测试后才替换原有输出。

如需在本机复现 GitHub Actions 的原生安装包检查，请在对应平台的仓库根目录运行
`python scripts/ci/build_package.py --package <package>`。检查在本机执行，无需触发
GitHub Actions 工作流。支持 `linux-appimage`、
Windows x64 上的 `windows-packages`（一次编译同时产出安装程序和便携 ZIP）和
Apple Silicon 上的 `macos-dmg`。该脚本执行格式检查、
锁定依赖同步、OCR 模型准备、安装包构建、Rust lint/测试及可用的安装包冒烟检查。Windows
安装程序的安装冒烟检查仅在隔离的 GitHub Actions 运行器中执行；前置条件和详情见
[原生 CI 指南](scripts/ci/README.md)。
本地运行会在构建前执行 `cargo fmt --all`；GitHub Actions 只检查格式，不修改检出内容。原生
CI 指南还说明了如何启用提交前自动格式化。
每个仓库拥有独立的锁定文件；有意更新时使用 `uv lock`、npm 或 Cargo，并验证更新结果。

## 发布字体

固定版本的字体资源及其 OFL、IPA 和小米 MiSans 许可位于 `src/octopus/assets/fonts/`。
Linux 发布包会校验哈希，并将字体放在工作进程旁供预览及原生导出使用。Windows/macOS 桌面包
不包含 13 种程序乐谱字体；其原生解析器使用首选已安装字族和兼容的已安装替代字体。两种少量
Noto Sans SC 手册子集及 PDF.js 标准字体属于独立的文档/导入资源。参见[字体资源说明]
(src/octopus/assets/fonts/README.zh-CN.md)。源码引擎保留参考配置；可设置
`OCTOPUS_FONT_PROFILE=release` 执行 Linux 发布策略检查。参考字体文件不纳入 Git。

## 生产便携版测试

每次原生构建均在 `dist/<target-triple>/portable/` 下生成不纳入 Git 的便携版目录；Windows
还会生成命名规范中的便携 ZIP。只有明确传入 `--bundles` 才会额外生成安装包。替换便携版前，
构建程序会验证引擎、字体、字形资源、中文渲染、
示例文件内容及打包的用户手册。`portable.previous/` 保留上一次成功生成的便携版。

Linux 可从任意工作目录运行，以下路径按生产仓库根目录给出：

```sh
./dist/x86_64-unknown-linux-gnu/portable/usr/bin/octopus
```

Windows 运行 `dist/<target-triple>/portable/octopus.exe`。请保持便携版目录完整。
Linux 仍需要主机 GTK/WebKit 库；Windows 需要 WebView2。两个平台的 PDF 转录都需要 PATH 中的 Poppler 工具。
这是带应用本地资源的生产测试版本，并非静态打包整个操作系统运行环境。
`build/` 和 `dist/` 均由 Git 忽略。Linux 本地便携测试目录包含经过验证的乐谱字体集；
Windows 便携版使用系统字体及兼容的已安装替代字体，不包含 13 种程序乐谱字体。

Linux 发布字体目录为工作进程旁的 `usr/lib/OctoPus/fonts/`，并带有清单和许可资源。
Windows/macOS 桌面包不暂存该目录或程序乐谱字体。源码/CLI 在所选字体配置需要时继续使用
仓库内资源。请保持 Linux 本地测试目录完整。离线手册的少量 Noto 子集和 PDF.js 标准字体并非
乐谱字体资源。
打包 OCR 模型、RapidOCR 和 ONNX Runtime 的许可与归属说明见
[THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md)。
