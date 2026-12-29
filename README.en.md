# OctoPus — Jianpu Editor

[简体中文](README.md) | **English**

**OctoPus: Octave + Jianpu for editing numbered-notation scores.**

OctoPus is a desktop editor for Jianpu (numbered musical notation).

## Features

- Run OctoPus on Windows, Linux, or macOS (Apple Silicon).
- Write scores in the JPS (Jianpu Script) format from [Tomato Jianpu](http://zhipu.lezhi99.com).
  The renderer aims to match Tomato Jianpu’s output.
- Edit JPS source with a live SVG preview.
- Transcribe JPEG or PNG images and PDF files of Jianpu scores into editable JPS drafts.
- Export scores as SVG, PDF, PNG, or JPEG.
- Switch between the Normal and Transcription layouts.
- Use headless mode for scripting and AI automation.

## Download and install

Download the latest release directly from the
[official GitHub Releases page](https://github.com/OctaveMelody/OctoPus/releases), then choose the
package for your operating system.

- **Windows:** Download the installer `OctoPus_<version>_x64_win64_setup.exe` or the portable ZIP
  `OctoPus_<version>_x64_win64_portable.zip`. Windows requires WebView2, which is already installed
  on most systems. PDF transcription additionally requires the Poppler tools on PATH; see
  [environment setup](ENVIRONMENT.md#pdf-transcription-tools).
- **macOS 26 or later (Apple Silicon):** Download and open
  `OctoPus_<version>_arm64_macos.dmg`, then drag **OctoPus** into **Applications**. The app is not
  signed with an Apple Developer ID or notarized,
  so Gatekeeper may block the first launch and show a warning that the app is damaged. After
  copying the app to Applications, open Terminal and run:

  ```bash
  sudo xattr -cr /Applications/OctoPus.app
  ```

  This recursively clears the app bundle's extended attributes, including the quarantine flag that
  makes Gatekeeper block it. Run this command only for a copy downloaded from the official GitHub
  Releases page. Then launch OctoPus from Applications.
- **Linux:** Download the OctoPus AppImage from the releases page, make it executable, and run it:

  ```sh
  chmod +x OctoPus_*_linux.AppImage
  ./OctoPus_*_linux.AppImage
  ```

## Headless commands

OctoPus-Skill can run the packaged engine without opening a window.

- On Windows, use the console launcher next to `octopus.exe` in the portable or installed folder.

  ```powershell
  .\octopus-cli.exe capabilities --json
  .\octopus-cli.exe transcribe scan.png --out draft.jps --issues issues.json --json
  .\octopus-cli.exe inspect draft.jps --json
  .\octopus-cli.exe export draft.jps --format svg --out-dir pages --json
  .\octopus-cli.exe export draft.jps --format pdf --out score.pdf --json
  ```

- On Linux, run the AppImage with `--headless` followed by the same command arguments.
- On macOS, run the executable in the app's `Contents/MacOS` directory with `--headless`
  followed by the same command arguments.

## Run the Windows portable application

To run a locally built Windows portable copy, open `octopus.exe` in `dist/<target>/portable/`.
Keep the executable with the application resources, Python worker, and sample scores in that
directory. The app requires WebView2.

## Build from source

Build on the target operating system. Start with Git and Python 3.12 or newer available on PATH.
Setup needs uv 0.12.21 or newer, Node.js and npm at the versions in `.node-version` and
`.npm-version`, Rust at the version in `rust-toolchain.toml`, and Tauri CLI. The
`scripts/install_node.py` helper installs Node.js and npm from the official archive. Setup runs
it if either tool is missing. See the [environment instructions](ENVIRONMENT.md) for version
requirements and build options.

### Setup on Linux and macOS

On Linux, install the [host packages](ENVIRONMENT.md#linux-host-packages). On macOS, install the
Xcode command line tools. Then run these steps in Bash.

```sh
# Clone with full history; a shallow clone cannot produce the build number.
git clone https://github.com/OctaveMelody/OctoPus.git && cd OctoPus

# Rust; rustup installs the pinned toolchain on first use.
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source "$HOME/.cargo/env"

# Install the pinned Node.js and npm.
python3 scripts/install_node.py

# Install Tauri CLI and uv, then load the local tools in this shell.
cargo install tauri-cli --version 2.11.5 --locked
bash scripts/install-uv.sh && source scripts/env.sh

# Create .venv, prepare the OCR models, install the locked frontend dependencies.
python3 scripts/setup.py
```

### Setup on Windows

Install the Microsoft C++ Build Tools and the WebView2 runtime, then install rustup and uv
from PowerShell. See the [Windows build prerequisites](ENVIRONMENT.md#windows-host-tools).

```powershell
winget install Rustlang.Rustup
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

If winget is unavailable, use the standalone rustup installer in place of the winget command.

```powershell
Invoke-WebRequest -Uri https://win.rustup.rs/x86_64 -OutFile rustup-init.exe
.\rustup-init.exe
```

Open a new PowerShell so the rustup and uv PATH changes apply. A full Git clone is required
to compute the build number.

```powershell
git clone https://github.com/OctaveMelody/OctoPus
Set-Location OctoPus
py scripts\install_node.py
cargo install tauri-cli --version 2.11.5 --locked
py scripts\setup.py
```

### Build Linux AppImage

After setup, build the AppImage.

```sh
python3 scripts/build_portable.py --bundles appimage
```

### Build macOS DMG

On an Apple Silicon Mac, build the DMG after the Linux and macOS steps above.

```sh
python3 scripts/build_portable.py --bundles dmg
```

### Build Windows portable package or installer

After setup, build the portable package.

```powershell
py scripts\build_portable.py
```

For the NSIS installer, use the following command.

```powershell
py scripts\build_portable.py --bundles nsis --no-portable-zip
```

## Transcription

OctoPus uses RapidOCR with ONNX Runtime to turn score images and PDFs into JPS drafts. Small,
blurred or overlapping marks may be missed or misread, so check each draft against the source before
using it. OctoPus flags low agreement on note digits and substantial differences between the draft
and the source. Select a flag to open the corresponding region of the scan and, when there is a
match, the note in the draft.

## User manual

Open **Help → Quick Start** for a short guided introduction, or **Help → User Manual** for the
full reference. The quick start is available in
[English](docs/QUICKSTART.md) and [简体中文](docs/QUICKSTART.zh-CN.md). The
[offline manual](docs/user-manual/index.html) covers editing, supported JPS notation, and current
limitations in both languages. It ships with release packages, including the Windows portable ZIP
and Linux AppImage. PDF editions are available in
[English](docs/PDF/OctoPus-User-Manual-en.pdf) and
[Chinese](docs/PDF/OctoPus-User-Manual-zh-CN.pdf).

For details on the JPS format, see the [Tomato JPS spec](https://github.com/yetist/jianpu-spec) v1.0.

## Planned improvements

| Planned feature | Target version | Notes |
| --- | --- | --- |
| Built-in LLM integration for AI agents | 2.0 | Requires an API key |
| MusicXML import and export | 2.0 | |
| LilyPond source file import | 2.0 | |
| MIDI import and export | 2.0 | May include audio playback |
| Color support for notes and lyrics | TBD | Requires an extension to the JPS format |
| JPS v1 extended | TBD | new features + backports from JPS v2 |
| Transcription accuracy improvement | Ongoing | |

_**Note:** JPS v2 draft is a systematic change from v1. To maintain backward compatibility, OctoPus has no plan to adopt v2 in the near future. It will extend v1 with new features and some will be backported from v2._

## Disclaimer

OctoPus is released under the GNU General Public License version 3 (GPLv3). This software is provided free
of charge. The author makes no warranties and accepts no liability for any direct or indirect loss
arising from its use.

AI tools assist with development and will also be used for ongoing maintenance.
