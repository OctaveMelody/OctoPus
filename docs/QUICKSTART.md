# OctoPus Quick Start

**OctoPus: Octave + Jianpu for editing numbered-notation scores.**
**章鱼简谱：玩转八度，轻松制谱。**

OctoPus (章鱼简谱) is a desktop editor for **Jianpu** — numbered musical notation. You write a
score in **JPS** (Jianpu Script), see a **live SVG preview** as you type, compare it against an
original image or PDF, and export finished pages as SVG, PDF, PNG or JPEG. Everything — editing,
rendering and transcription — runs locally on your computer.

This guide takes you from a fresh install to a finished, exported score in about ten minutes, using
the classic song **Farewell (送别)** as the running example.

> Screenshots are based on the Windows desktop UI. Menu labels and available fonts can vary
> slightly by operating system.

---

## Contents

1. [Install and run](#1-install-and-run)
2. [Program layout, buttons and menus](#2-program-layout-buttons-and-menus)
3. [Your first score: Farewell](#3-your-first-score-farewell)
4. [Transcribing Farewell](#4-transcribing-farewell)
5. [Tuning the page layout](#5-tuning-the-page-layout)
6. [Exporting the final page](#6-exporting-the-final-page)
7. [Minimal JPS syntax cheat-sheet](#7-minimal-jps-syntax-cheat-sheet)

---

## 1. Install and run

Download the latest release package for your operating system directly from the
[official OctoPus GitHub Releases page](https://github.com/OctaveMelody/OctoPus/releases). Select a
package offered for your operating system from the release's asset list. The package
includes score examples, this quick start, and the offline user manual, so no internet is needed
after installation.

### Windows

- **Installer (recommended):** double-click `OctoPus_<version>_x64_win64_setup.exe` and follow the
  wizard. Windows needs **WebView2** (present on most machines already).
- **Portable:** unzip `OctoPus_<version>_x64_win64_portable.zip` anywhere and run
  `octopus.exe`. Keep the whole folder together — it contains the engine and examples.



### macOS 26 or later (Apple Silicon)

1. Open the Apple Silicon `OctoPus_<version>_arm64_macos.dmg` and drag **OctoPus** into your
   **Applications** folder.
2. This build is not signed with an Apple Developer ID or notarized. Gatekeeper may block it and
   show an “app is damaged” warning. After copying it to Applications, open **Terminal** and run:

   ```bash
   sudo xattr -cr /Applications/OctoPus.app
   ```

   This recursively clears extended attributes on the app bundle, including the quarantine flag
   that causes Gatekeeper to block launch. Use this command only for a copy downloaded directly
   from the official GitHub Releases page.
3. Launch **OctoPus** from Applications.

> The macOS desktop build uses your installed Apple system fonts (PingFang SC, Songti SC, …). See
> **Help → Font status** if a character is missing.

### Linux

- **AppImage (recommended):** download `OctoPus_<version>_x64_linux.AppImage`, make it executable
  and run it:

  ```bash
  chmod +x OctoPus_*_x64_linux.AppImage
  ./OctoPus_*_x64_linux.AppImage
  ```

### From source (developers)

See [ENVIRONMENT.md](../ENVIRONMENT.md) for setup and commands.

---

## 2. Program layout, buttons and menus

On first use OctoPus opens the 小星星 example; a recoverable session may be restored instead.
The interface starts in Simplified Chinese. Choose **应用设置 → English** to switch the interface
language. Use **App Settings** to choose a workspace layout and UI font.

![Farewell open in OctoPus, with its JPS source beside the full-page SVG preview.](screenshots/main-window-en.jpg)


**Toolbar controls:**

| Button | Does this |
| --- | --- |
| **New** | Create a score using the New score dialog. |
| **Open** | Load a `.jps` score or a bundled example. |
| **Save** | Write the current document. |
| **Save As** | Choose a new location for the current document. |
| **Import** | Import a JPG / PNG / PDF original for transcription. |
| **Export** | Choose SVG, PDF, or PNG/JPG at 300 DPI. |
| **Close** | Close the current score and keep OctoPus open. |
| **Samples Library** | Open bundled examples. Shown when enabled in App Settings. |
| **Page Settings** | Paper, margins, fonts, sizes, spacing, slur shape; available while a score is open. |
| **App Settings** | Layout, interface language and UI font. |
| **Help** | Quick Start, User Manual, Issues & Requests, Font status, Check for Update (when enabled), About. |
| **Exit** | Quit OctoPus. |

Choose **JPG / PNG / PDF…** from the **Import** menu to select an original image or PDF for
transcription:

![The Import menu open with Farewell in the normal side-by-side workspace.](screenshots/import-en.jpg)

**App Settings** chooses one of four working layouts and the interface language/font:

![App Settings with Farewell open in the side-by-side workspace.](screenshots/settings-en.jpg)

| Layout | Use |
| --- | --- |
| **Normal N1** | Source and preview side by side (default for editing). |
| **Normal N2** | Source and preview stacked. |
| **Transcription T1** | Original, source, and preview in three columns (useful when transcribing a scan). |
| **Transcription T2** | Original and preview above the source editor. |

The three panes do these jobs:


- **JPS source** — type or edit the plain-text JPS here. The filename and an *Unsaved* marker sit
  before **Format Source**.
- **SVG preview** — the rendered score, with fit/zoom/next-page controls and render diagnostics.
  It updates as you type.
- **Original Image/PDF** — the reference scan; shows in the Transcription layouts.

> 💡 In a narrow window the pane tools fold into **View** (preview) and **Edit** (source) menus on
> the pane's title row. Drag the border between panes to resize them.

---

## 3. Your first score: Farewell

Let's build the opening of **Farewell (送别)** by hand so you see how source text becomes music.

### Step 1 — New document

Click **New** (or `Ctrl/Cmd + N`). Enter a file name and the required title. You can also fill in a
subtitle, lyricist, composer, other authors, key, time signature, and tempo. Click **OK** to create
the score with a generated header.

![The New score dialog with Farewell entered in the file name and title fields.](screenshots/new-en.jpg)

### Step 2 — Enter the descriptive header

The **header** describes the score: version, title, author, key, meter and tempo. Each field is a
capital letter, a colon, a space and the value. For this example, replace the generated source in the **JPS source** pane with:

```jps
V: 1.0
B: 送  别
Z: 李叔同 　　词
D: D
P: 4/4
J: 富于表情地
```

| Field | Meaning | Example here |
| --- | --- | --- |
| `V` | Script version | `1.0` |
| `B` | Title (repeat `B` for a subtitle) | `送  别` |
| `Z` | Author / credit (repeat `Z` for more lines) | `李叔同 　　词` |
| `D` | Key — a capital A–G, `#` sharp or `$` flat | `D` |
| `P` | Meter (time signature) | `4/4` |
| `J` | Tempo — a number, words, or a number followed by words; printed on its own line at the left margin (a number shows the `♩=` mark) | `富于表情地` |

> ⚠️ Use **ASCII punctuation**: a half-width colon `:`, quote `"`, comma `,`, apostrophe `'` and
> slash `/`. A full-line `#` is a comment; inside a note, `#` means sharp.

### Step 3 — Enter the first music row

A music row starts with `Q:`. A bare digit is a **quarter note**; spaces separate notes; `|` is a
barline. Add a sung row from Farewell:

```jps
Q: 5 (3/ 5/) 1'. 7/ | 6 1' 5 - | 5 (2/ 3/) 4. 7,/ | 1 - - - |
```

Read it aloud as you watch the preview render:

- `5` `6` `1'` … are scale degrees (the `'` = one octave higher; `,` would be lower).
- `3/` is an eighth note (the `/` halves the duration); `4.` is a dotted note.
- `-` extends a note (a continuation stroke). `0` is a rest; `8` is a hidden/rest slot.
- Parentheses group notes under slurs.


### Step 4 — Click a note to link source and preview

**Click a note in the SVG preview** and OctoPus highlights the matching token in the source (marked
green). Click the token in the source to jump back. This two-way link is the fastest way to edit:
find the note in the music, then fix the exact character in the text.


### Step 5 — Add the lyrics

A lyric row starts with `C:` and belongs to the `Q:` row directly above it. Chinese characters map
one-per-note; `@` skips an unsung note; punctuation is not sung.

```jps
C: 晚风@拂柳笛声残，夕阳@山外山。
```


Add more verses by copying the `C:` line and replacing the words, and more `Q:` rows to extend the
song. To try the full piece, choose **Open** and load **Farewell.jps** from the examples folder.

### Step 6 — Save your work

**Save As** (`Ctrl/Cmd + Shift + S`) to store the editable master as a `.jps` file. Follow any
prompt to preserve page settings when saving a plain-text score. Save a copy before experimenting.

> ✅ **Golden rule:** change **one token at a time**, look at the preview, and use
> `Ctrl/Cmd+Z` to undo. A successful render does not prove the music is correct; proofread it against your source.

---

## 4. Transcribing Farewell

Try transcription with the same song. The [Farewell reference image](user-manual/assets/examples/farewell-transcription.png)
shows the whole one-page score.

1. Save your current work, then restart OctoPus for a clean page. If a recovery prompt appears,
   discard it only if you no longer need that recovered work.
2. In **App Settings**, choose **Comparison Above Editor (T2)**. Import the Farewell image with
   **Import → JPG / PNG / PDF…**, then choose **Transcribe → Transcribe New** to replace the current score with the draft.
3. Set the SVG preview to **Fit Width**. Compare the generated lines with the full original page;
   expand **Review transcription issues** and click a finding to highlight its area in orange.

The draft is a starting point, so check the notes and lyrics against the original before saving.

![Farewell in the T2 transcription layout: the full original page, a Fit Width preview with several music lines, and the source editor below.](screenshots/transcription-review-en.jpg)

![The same Farewell page with a review finding selected and its title and credit areas outlined in orange.](screenshots/transcription-findings-en.jpg)

---

## 5. Tuning the page layout

**Page Settings** controls how the score is laid out and which fonts draw it. Open it from the
toolbar (**Page Settings**).

![Earlier Page Settings layout for an existing score. See the current Page notes and numbers controls in the table below.](screenshots/page-settings-en.jpg)

Main groups:

| Group | Controls |
| --- | --- |
| **Paper & margins** | A4 / A5 page; top/bottom/left/right margins and body offset. |
| **Fonts and sizes** | Title, subtitle and lyric fonts and sizes; note style (Regular, Italic, Bold) and note size. Note sizes go up to 24. Lyric sizes match Tomato Jianpu: 14 through 32 in steps of 2. Larger sizes already saved in a score are preserved. Select **Default** for Note size, which keeps the original Tomato Jianpu compatible rendering. |
| **Spacing and Style** | Music-to-lyric, lyric-to-lyric, lyric-to-music and voice spacing. Slur style: Automatic, Arc, or Flat top. |
| **Page notes & numbers** | Set each position to Null, bottom left/center/right, or top left/center/right. New scores show the editable page note `章鱼简谱 V{{VERSION}}` at top left; rendering replaces `{{VERSION}}` with the app version (currently `1.0.0`, for example `章鱼简谱 V1.0.0`). The numeric page number defaults to bottom center. An enabled page note with no saved position defaults to top left. An enabled numbering style with no saved position defaults to bottom center. If both are at the bottom, the number sits above the note. If both are at the top, the note sits above the number. Existing JPS files keep numbering hidden if the style is missing, disabled, or unsupported, or if the position is Null. Files without page-note settings keep the note hidden. Page notes are limited to 24 characters after macro expansion. |

Buttons:

- **Apply** — update the preview now, keep the dialog open.
- **OK** — apply and close.
- **Cancel** — discard *unapplied* changes (already-applied ones stay).

> 📏 Sizes and margins are in **renderer units**, not millimeters. Font roles (HeiTi, SongTi, KaiTi,
> FangSong) pick the family for each text role; on Windows/macOS OctoPus uses the matching installed
> system font. **Save the score** to keep any setting you applied.

---

## 6. Exporting the final page

When the preview looks right, click **Export**. Choose a format from the menu.

![The Export menu.](screenshots/export-en.jpg)


| Menu choice | Use |
| --- | --- |
| **SVG…** | Vector output that scales without pixelation. The viewer needs matching fonts for text. |
| **PDF…** | One multi-page document for sharing or printing. |
| **JPG (300 DPI)…** | Compressed image files. |
| **PNG (300 DPI)…** | Lossless image files. |

- PDF creates **one** combined document; SVG/PNG/JPG create **one file per page**. Desktop export accepts up to 200 score pages and 64 MiB of output in total.
- **Save the `.jps` first** — it is your editable master. Exports are output, not something you edit
  back.

The rendered Farewell excerpt below comes from the [manual](user-manual/en.html#en-example-first-score).

![Rendered Farewell excerpt with two lyric lines.](user-manual/assets/examples/first-score-1.png)


---

## 7. Minimal JPS syntax cheat-sheet

JPS is plain text. A score is a **header**, then music rows (`Q:`) each followed by their lyric rows
(`C:`). Blank lines and whole-line `#` comments improve readability.

### Header

```jps
V: 1.0
B: Title
Z: Author
D: D
P: 4/4
J: 90
```

### Notes, register and duration

| Symbol | Meaning |
| --- | --- |
| `1`–`7` | Scale degrees |
| `0` | Rest (printed) |
| `8` | Hidden rest (keeps layout space, no printed digit) |
| `1'` / `1''` | One / two octaves **higher** |
| `1,` / `1,,` | One / two octaves **lower** |
| `1 - -` | Note plus extension strokes (longer) |
| `1/` `1//` `1///` | Eighth / sixteenth / thirty-second note |
| `1.` `1..` | Single / double dotted note |
| `4#` `7$` `3=` | Sharp / flat / natural (written after the digit) |

```jps
Q: 1 2 3 4 | 5. 6/ 7// 1'. - ||
```

### Barlines and repeats

| Symbol | Meaning |
| --- | --- |
| `\|` | Single barline |
| `\|\|` | Final line (thin-thick) |
| `\|\|/` | Two thin lines |
| `\|:` `\:|` `:|\|:` | Start / end / both repeat |
| `\|/` `\|*` | Hidden barline (no width / reserves width) |
| `\|\|&fine` `\|&dc.` `\|&ty` | Fine / D.C. / Coda on a barline |

### Lyrics

- One Chinese character = one note. Punctuation is not sung.
- `@` skips an unsung note. `~` joins two characters into one note.
- English syllables are separated by `/`.
- Repeat the `C:` line for extra verses.

```jps
Q: 1 2 3 4 | 5 - 6 7 |
C: 春 风 @ 来 花~儿 开 了
C: 第二句也能写
```

### Handy extras (try later)

| Want… | Write… | Example |
| --- | --- | --- |
| Grace notes | `1[23]` (before) / `1[h23]` (after) | `1[2/3']` |
| Dynamics | `&mp` `&ff` `&cresc` … | `1&mp` |
| Hairpin | `<` or `>` … `!` | `1< 2 3 4!` |
| Slur / tuplet | `(1 2 3)` / `(y1 2 3)` | `(1 2 3)` |
| Numbered tuplet (2–9) | `(y6: 1// 2// 3// 4// 5// 6//)` | `(y6: 1// 2// 3// 4// 5// 6//)` |
| Ornaments | `&yc` fermata, `&dy` staccato, `&cy` trill | `3&yc` |
| Ending bracket | `\|["1" … :|]` | `\|["1" 1 2 3 :|]` |
| Page break | `[fenye]` on its own line | `[fenye]` |
| Multi-voice | `Q1:`, `Q2:` with `C1:`, `C2:` | `Q1"Soprano": 1 2 \|` |

### Where to go next

- **Full manual:** **Help → User Manual**, or open `docs/user-manual/index.html` (English & Chinese).
- **JPS spec:** <https://github.com/yetist/jianpu-spec>
- **Bundled examples:** open any `.jps` from the examples folder — a great way to copy a working
  pattern and adapt it.

---

*OctoPus is released under GPLv3. It is free software provided without warranty. For issues or
requests use **Help → Issues & Requests**.*
