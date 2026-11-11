<p align="center">
  <img src="packaging/icon.png" width="128" alt="Whetstone logo — a whetstone sharpening a pixel" />
</p>

# Whetstone

A fast, lightweight image viewer and quick editor for Windows and Linux —
crop, annotate, redact, resize, compress, and export web assets without
launching a creative suite. The sharpening-stone companion to
[Inkstone](https://github.com/ShoneAnstey/Inkstone): paint for technical
workflows, not a creator tool.

Built for screenshots, website assets, documentation images, logos, and
receipts. Local-first: nothing leaves the machine.

## Download

| Platform | Download |
|----------|----------|
| **Windows installer** (fastest startup; Desktop + Start Menu shortcuts, file associations) | [Whetstone-Setup.exe](https://github.com/ShoneAnstey/Whetstone/releases/latest/download/Whetstone-Setup.exe) |
| **Windows portable** (single file, no install; unpacks itself on every launch, so it starts in seconds rather than instantly) | [Whetstone.exe](https://github.com/ShoneAnstey/Whetstone/releases/latest/download/Whetstone.exe) |
| **Linux** (portable AppImage) | [Whetstone-x86_64.AppImage](https://github.com/ShoneAnstey/Whetstone/releases/latest/download/Whetstone-x86_64.AppImage) |

## Features

**Viewer** — opens PNG, JPG, WebP, GIF, BMP (SVG view-only) in tabs;
arrow-key navigation through the folder; zoom/fit/actual size; fullscreen;
light, dark, or checkerboard background; drag & drop to open;
single-instance (a second launch reuses the running window). A dark,
icon-driven workspace in the style of modern pro editors: tools live in an
icon strip on the left (with a hint in the status bar when you pick one),
common actions sit on an icon toolbar under the menus, and the status bar
shows live cursor position, the RGB value under the cursor, image
dimensions, and zoom.

**Dockable panels** — arrange, tab, or hide them; the layout persists between
sessions:

- **Materials** (F7) — annotation color with preset and recently-used
  swatches, line width, and text size.
- **History** (F6) — every edit as a row; click any entry (including
  "Original") to rewind or fast-forward the image to that point.
- **Navigator** (F8) — overview thumbnail with a viewport rectangle; drag it
  to pan around a zoomed image.
- **Thumbnails** (F9) — a filmstrip of every image in the current folder;
  click to switch (thumbnails load in the background).
- **Info** (I) — file stats, dimensions, and EXIF.

**Quick editor** — new blank images (Ctrl+N); crop, rotate, flip, resize image, resize canvas; annotate
with rectangles, arrows, text, highlights, and freehand drawing; blur,
black-out, or pixelate regions (receipts, secrets, faces); paste from the
clipboard (as a new image or onto the current one); copy the edited image or
the file path out.

**Photo fixes (Adjust menu)** — one-step photo fix (Ctrl+L), auto contrast,
white balance, brightness/contrast/saturation/sharpness sliders (Ctrl+U),
grayscale, and invert. Like everything else they're schema commands, so
they're fully undoable and the AI box can drive them ("brighten this a bit
and fix the white balance").

**Everything is undoable** — edits are a replayable operation log, not pixel
snapshots. Undo/redo all the way back to the original; lightweight
checkpoints keep undo instant even with many heavy adjustments stacked.

**Tray mode** — File > "Keep running in tray" keeps Whetstone alive when you
close the window, so the next image opens instantly (a second launch hands
its file to the running instance). Quit from the tray menu or Ctrl+Q.

**Non-destructive by default** — Save writes `name.edited.png` next to the
original. The original file is only touched by an explicit, confirmed
"Overwrite original".

**Export for the web** — PNG/JPG/WebP with a quality slider and
"compress under X KB"; one-click asset presets: favicon set (16/32/48 +
.ico), Apple touch icon, app icon 512, OG image 1200x630, square profile,
thumbnail.

**Command palette** — Ctrl+K, type what you want, Enter.

**AI command box** — Ctrl+Space, describe the chore in English: *"make this
1200 wide and export under 500 KB as webp"*, *"favicon set from this logo"*,
*"rotate it and crop to a square"*. The AI translates your request into the
same commands the menus use; you see the plan (and where it will act, drawn
on the image) before anything runs, and it's all undoable. Works with
Anthropic, OpenAI, or any OpenAI-compatible endpoint — including a local
Ollama, so it can be 100% offline. Your API key lives in the OS keychain.
Only your text and the image's metadata are sent — never the pixels. Plans
that touch files on disk get an extra confirmation. AI is entirely optional;
everything works without it.

## Keyboard shortcuts

| Key | Action |
|-----|--------|
| ←/→ | Previous / next image in folder |
| Ctrl+N / Ctrl+W | New image / close tab |
| Ctrl+Tab / Ctrl+Shift+Tab | Next / previous tab |
| Ctrl+wheel, Ctrl+± | Zoom |
| Ctrl+0 / Ctrl+1 | Fit to window / actual size |
| C | Crop (drag a region) |
| 1–8 | Tools: rect, arrow, text, highlight, draw, blur, redact, pixelate |
| Esc | Back to pan |
| O | Compare with original |
| I | Info panel |
| F6 / F7 / F8 / F9 | History / Materials / Navigator / Thumbnails panels |
| R / Shift+R / H / V | Rotate cw / ccw, flip horizontal / vertical |
| Ctrl+Z / Ctrl+Shift+Z | Undo / redo |
| Ctrl+L / Ctrl+U | One-step photo fix / Adjust colors |
| Ctrl+S / Ctrl+Shift+S / Ctrl+E | Save edited copy / Save As / Export |
| Ctrl+C / Ctrl+V | Copy image / paste as new image (Ctrl+Shift+V pastes onto the current one) |
| Ctrl+K | Command palette |
| Ctrl+Space | AI command box |

## Architecture

- **PySide6 + Pillow**, sharing Inkstone's stack and packaging pipeline.
- **One command API for everything** ([schema/commands.schema.json](schema/commands.schema.json)):
  menus, toolbar, palette, and a future AI command box all emit the same
  JSON commands, validated and dispatched by [commands.py](commands.py).
  Phase 2 adds natural-language → command translation (preview before apply,
  local-first, bring your own API key) on top of this same API.
- **Operation-log undo** in [document.py](document.py): undo replays the
  log from the original pixels.
- The original product spec lives in `docs/` (kept out of the public repo).

## Running from source

```bash
pip install -r requirements.txt
python main.py [image]
```

Tests: `pip install -r requirements-dev.txt && pytest tests/`

## Building the Windows binaries locally

GitHub Actions builds the release binaries on a version tag, but you can
produce the same thing on your own machine. PyInstaller cannot cross-compile,
so it runs under Windows Python (3.12+), in its own virtual environment:

```powershell
# from Windows
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

```bash
# from WSL
powershell.exe -ExecutionPolicy Bypass -File "$(wslpath -w packaging/build_windows.ps1)" -Commit "$(git rev-parse HEAD)"
```

It builds in `%LOCALAPPDATA%\Whetstone-build` (safe to delete) and produces:

- `Whetstone\` — the one-dir bundle the installer installs. Nothing to unpack,
  so it starts in about half a second.
- `Whetstone.exe` — the portable single file. It is a self-extracting archive
  that unpacks the Qt runtime to a temp folder on every launch, which costs
  about three seconds each time, even when the launch only hands a file to
  an already-running window.
- `Whetstone-Setup.exe` — the installer, if Inno Setup is installed.

## Roadmap

- **Phase 2 (remaining)**: vision-assisted AI commands ("blur the email
  address" — explicit opt-in before the image is sent), batch
  resize/convert/compress, oversized-image warnings.
- **Phase 3**: watched-folder gallery with SQLite index, search, duplicate
  detection, local OCR, website asset audits.

## Non-goals

No layers, no brush engine, no effects marketplace, no social features, no
cloud-first library, no RAW development, no destructive edits by default.
