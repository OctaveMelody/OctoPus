# OctoPus — Jianpu Editor

**English** | [简体中文](README.zh-CN.md)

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

Build on the target operating system. Install Python, uv, Node.js with npm, Rust with Cargo,
and Tauri CLI as described in the [environment instructions](ENVIRONMENT.md). Make sure these
tools are available from your shell. Run setup from the repository root before the first build.
Setup creates the Python environment, prepares the OCR models, and installs the locked frontend
dependencies. The build launcher uses the environment automatically.

### Linux AppImage

Install the [Linux host packages](ENVIRONMENT.md#linux-host-packages), then run setup and build
the AppImage.

```sh
python3 scripts/setup.py &&
  python3 scripts/build_portable.py --bundles appimage
```

### Windows portable package or installer

Install the [Windows build prerequisites](ENVIRONMENT.md#windows-host-tools). In PowerShell,
run setup before building either package. PowerShell needs no Bash setup script.

```powershell
py scripts\setup.py
```

After setup succeeds, build the portable package.

```powershell
py scripts\build_portable.py
```

For the NSIS installer, use the following command.

```powershell
py scripts\build_portable.py --bundles nsis --no-portable-zip
```

### macOS DMG

Run setup and build the DMG on an Apple Silicon Mac.

```sh
python3 scripts/setup.py &&
  python3 scripts/build_portable.py --bundles dmg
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

For details on the JPS format, see the [Tomato JPS spec](https://github.com/yetist/jianpu-spec).

## Planned improvements

| Planned feature | Target version | Notes |
| --- | --- | --- |
| Built-in LLM integration for AI agents | 2.0 | Requires an API key |
| MusicXML import and export | 2.0 | |
| LilyPond source file import | 2.0 | |
| MIDI import and export | 2.0 | May include audio playback |
| Color support for notes and lyrics | TBD | Requires an extension to the JPS format |
| Transcription accuracy improvement | Ongoing | |

## Disclaimer

OctoPus is released under the GNU General Public License version 3 (GPLv3). This software is provided free
of charge. The author makes no warranties and accepts no liability for any direct or indirect loss
arising from its use.

AI tools assist with development and will also be used for ongoing maintenance.
