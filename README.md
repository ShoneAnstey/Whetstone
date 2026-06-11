<p align="center">
  <img src="packaging/icon.png" width="128" alt="Whetstone logo" />
</p>

# Whetstone

A fast, lightweight image viewer and quick editor for Windows and Linux —
crop, annotate, redact, resize, compress, and export web assets without
launching a creative suite. The sharpening-stone companion to
[Inkstone](https://github.com/ShoneAnstey/Inkstone): paint for technical
workflows, not a creator tool.

Built for screenshots, website assets, documentation images, logos, and
receipts. Local-first: nothing leaves the machine unless you explicitly invoke
a clearly-labeled cloud/AI feature.

## Status

Early scaffold. The command schema (the project's backbone) and a minimal
viewer exist; Phase 1 editing is in progress.

## Architecture decisions

- **PySide6 + Pillow**, reusing Inkstone's stack and packaging pipeline
  (Windows installer/portable exe + Linux AppImage). This deliberately
  replaces the original spec's Tauri/Rust plan: Qt has none of WebKitGTK's
  clipboard/drag-drop flakiness on Linux, and solid beats fast.
- **Launch speed strategy**: single-instance (second opens route to the
  running process) plus an optional "keep running in system tray" setting,
  so only the first open of the day pays the cold start. On Ubuntu GNOME the
  tray icon needs the AppIndicator extension; without it the app stays
  resident without an icon.
- **One command API for everything** ([schema/commands.schema.json](schema/commands.schema.json)):
  UI buttons, the command palette, the AI command box, and a future MCP server
  all emit the same JSON commands, dispatched by [commands.py](commands.py).
  The AI layer translates natural language into schema-valid commands, shows a
  preview, and never touches pixels directly.
- **Non-destructive by default**: Save writes `name.edited.png` alongside the
  original; overwriting requires an explicit confirmed action. Undo/redo is a
  replayable operation log, not pixel snapshots.
- **Annotations are vector overlay objects** (Qt graphics items, as in
  Inkstone) and are rasterized only on save/export/copy.

The full original product spec lives in `docs/` (kept out of the public repo,
as with Inkstone); deviations from it are listed above.

## Running from source

```bash
pip install -r requirements.txt
python main.py [image]
```

Tests:

```bash
pip install -r requirements-dev.txt
pytest tests/
```

## Roadmap

- **Phase 1 — viewer + quick editor**: fast open of PNG/JPG/WebP/GIF/BMP (SVG
  view-only), folder navigation, zoom/fit/fullscreen, metadata panel, crop /
  resize / rotate / flip, annotations (rect, arrow, text, highlight,
  freehand), blur/redact regions, clipboard paste/copy, file ops, undo/redo,
  export with "compress under X KB", single-instance, file associations,
  original-vs-edited compare.
- **Phase 2 — palette + AI + web assets**: command palette, AI command box
  (Anthropic/OpenAI/OpenAI-compatible endpoints incl. local Ollama; keys in
  the OS keychain), web export presets (favicon set, Apple touch, app icon,
  OG image), batch resize/convert/compress.
- **Phase 3 — gallery / local index**: watched folders, SQLite index, search,
  duplicate detection (perceptual hash), local OCR (Tesseract), tags,
  website-asset folder audits.
- **Phase 4 — optional**: Google Photos import/export, background removal
  (explicit cloud or optional local model), AVIF export, multi-tab extras.

## Non-goals

No layers, no brush engine, no effects marketplace, no social features, no
cloud-first library, no RAW development, no destructive edits by default.
