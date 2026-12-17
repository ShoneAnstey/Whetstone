<p align="center">
  <img src="packaging/icon.png" width="128" alt="Whetstone logo — a whetstone sharpening a pixel" />
</p>

# Whetstone

**A fast image viewer that also fixes the image: redact, annotate, crop, resize and compress. Free, local, no account.**

![Whetstone with a billing screenshot: card number and API key blacked out, the total marked with a box and an arrow](images/screenshots/redact.png)

Most of what people do to an image is small: hide a card number before sharing a
screenshot, point an arrow at something, shrink a photo so it fits in an email.
Whetstone opens the image instantly and keeps those jobs one key away, without
launching a creative suite. It is the companion to
[Inkstone](https://github.com/ShoneAnstey/Inkstone), the PDF reader.

- **Redact for real.** Black out or pixelate a region. The pixels underneath are
  destroyed, not covered, so nothing can be recovered from the saved file.
- **Mark up a screenshot in seconds.** Boxes, arrows, text, highlights and
  freehand, on number keys `1` to `8`.
- **Make it smaller.** Resize, convert to WebP or JPEG, or ask for "under 500 KB"
  and compare before and after.
- **Undo everything.** Every edit is a step you can rewind, all the way back to
  the original.
- **Runs on your PC.** Editing and compression are local. AI features are
  optional and off until you set them up.
- **Small.** A 40 MB installer for Windows; an AppImage for Linux. Public domain.

## Download

| Platform | Download |
|----------|----------|
| **Windows installer** (fastest startup; Desktop + Start Menu shortcuts, file associations) | [Whetstone-Setup.exe](https://github.com/ShoneAnstey/Whetstone/releases/latest/download/Whetstone-Setup.exe) |
| **Windows portable** (single file, no install; unpacks itself on every launch, so it starts in seconds rather than instantly) | [Whetstone.exe](https://github.com/ShoneAnstey/Whetstone/releases/latest/download/Whetstone.exe) |
| **Linux** (portable AppImage) | [Whetstone-x86_64.AppImage](https://github.com/ShoneAnstey/Whetstone/releases/latest/download/Whetstone-x86_64.AppImage) |

The builds are unsigned, so Windows SmartScreen may warn on first launch —
choose **More info → Run anyway**.

## A viewer first

![Whetstone showing a photo, with the folder's thumbnails below and the navigator at the right](images/screenshots/viewer.png)

Arrow keys step through the folder, the thumbnail strip shows what else is
there, and the panels on the right can be moved, tabbed or hidden.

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

**AI edits** — Ctrl+Space opens the Image AI panel on **Edit, resize or
export**. Describe the chore in English: *"make this 1200 wide and export
under 500 KB as webp"*, *"favicon set from this logo"*, *"rotate it and crop to
a square"*. The AI translates your request into the same commands the menus
use; you see the steps (and where they will act, drawn on the image) before
anything runs, and it's all undoable. With no setup it uses the Ollama the
panel found on this PC, so it can be 100% offline; add an Anthropic or OpenAI
key in **AI > AI settings** to use those instead (the key lives in the OS
keychain, and **Test** checks it without sending a prompt). Only your text and
the image's name, size and folder are sent — never the pixels. Plans that
touch files on disk get an extra confirmation. AI is entirely optional;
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
| Ctrl+Space | AI edit request (Image AI panel) |
| Ctrl+Shift+Space | Image AI panel |
| Ctrl+Shift+E | Optimize image with preview |

## Architecture

- **PySide6 + Pillow**, sharing Inkstone's stack and packaging pipeline.
- **One command API for everything** ([schema/commands.schema.json](schema/commands.schema.json)):
  menus, toolbar, palette and AI photo proposals share schema-validated
  edit commands through [commands.py](commands.py). The optimizer encodes an
  immutable snapshot separately; generated images become new documents.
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

## Optimize an image

Right-click the open image and choose **Copy Image** to copy the current edited
pixels, including transparency. This copies the full image, independent of zoom
and selection overlays. SVG remains view-only.

Choose **File > Optimize image** (Ctrl+Shift+E), or use the image's context menu.
Set PNG, JPEG, or WebP, then **Update preview**. The two views show the current
image and the decoded output; the reported size is measured from the exact bytes
that **Save optimized copy** writes.

- PNG keeps original pixels by default. Palette reduction is an explicit lossy
  option; changing dimensions also resamples pixels.
- JPEG offers quality and progressive encoding. Transparency becomes white.
- A target size is in KiB (1024 bytes). JPEG/WebP search quality down to 10;
  if the target cannot be reached, change dimensions/format yourself. PNG never
  silently switches to lossy color reduction.
- EXIF/GPS is removed. Color profiles are retained by default. Optional extra
  PNG compression uses an existing [Oxipng](https://github.com/oxipng/oxipng)
  installation; the normal optimizer needs only Pillow.
- Save uses a new filename and refuses existing files, including the source.
  The document and its undo history stay unchanged. This is still-image export.

## Image AI panel

Open **AI > Image AI panel** (Ctrl+Shift+Space). This optional dock holds every
AI task: questions about the image, photo fixes, edit/resize/export requests,
and picture generation. It never starts servers, and downloads a model only
when you press **Download** in **Set up AI**.

**Set up AI** (also in the AI menu) offers two routes: Ollama on this PC
(a button to its download page, then a button that downloads a recommended
vision model with a progress bar; stopping resumes later), or a cloud key for
edit requests.

One-click buttons above the prompt — **Read the text**, **Describe**,
**Suggest fixes** and **Find private info** — fill in the request and run it on
the current image. When the server is on this PC they tick **Send current
image** for you; for a server elsewhere they ask you to tick it first.
Ctrl+Enter runs whatever is in the prompt box.

When the panel is first opened, and when you press **Check again**, it asks the
configured assistant address and ComfyUI address whether they are there, and
lists the installed models. If the assistant address is on this PC and does not
answer, the two usual Ollama addresses on this PC (ports 11434 and 11435) are
tried as well; a remote address you entered is never swapped for another. The
check sends no prompt and no image. The top line then reads **Ready** with what
was found, or says what to start. A model that can read images is picked for
you unless your saved model is installed.

Addresses, backend, CPU-only, checkpoint and workflow import are under
**Show advanced settings**. Errors name the cause and the next step, for
example "Nothing is listening at 127.0.0.1:11434. Is Ollama running?"

**Ask about image / read text** returns text. **Suggest photo fixes** produces
a reviewed list of supported photo commands; click Apply to use the normal undo
log. It cannot propose file operations, cropping, or coordinate-based redaction.
A proposal is rejected if its source image has changed or another tab is active.

**Ollama on this PC:** use an installed vision model such as
[qwen3-vl:2b-instruct](https://ollama.com/library/qwen3-vl:2b-instruct) for an
initial CPU experiment, or a larger variant for the GPU. Install the model with
Ollama separately, then list installed models in the panel. The native endpoint
defaults to `http://127.0.0.1:11434`. CPU only sets `num_gpu=0`; unchecked leaves
placement to Ollama. Model download size is not total inference memory.

**vLLM on a server/Spark:** choose OpenAI-compatible (vLLM), set its base URL
including `/v1`, and list the served model IDs. CPU/GPU selection belongs to the
server. vLLM [supports CPU inference](https://docs.vllm.ai/en/stable/getting_started/installation/cpu/)
and an [OpenAI-compatible API](https://docs.vllm.ai/en/stable/getting_started/quickstart/).
NVIDIA has a [DGX Spark vLLM guide](https://build.nvidia.com/spark/vllm/advanced).
Use an endpoint you control; this first panel version does not send API-key
authentication. Server setup and model compatibility remain server-side tasks.

Images are sent only when **Send current image** is checked. Changing the
endpoint/backend/task/model resets that checkbox. Assistant attachments are
metadata-free PNGs scaled to at most 1024 px on the longest edge. Only the prompt
is sent otherwise. A remote endpoint receives the data; a localhost proxy can
also forward it remotely. Known Ollama `:cloud` tags and HTTP redirects are
rejected, but the client cannot verify a server's internal routing.

### Generate or restyle with ComfyUI

Generation uses a separate ComfyUI connection, defaulting to
`http://127.0.0.1:8188`. It can point to another computer, including the Spark.
The built-in graph uses standard SDXL Turbo nodes and an already-installed
checkpoint. Basic restyle is whole-image img2img, not precise object editing.

For other architectures (for example FLUX or Qwen image editing), import a trusted
**API-format** workflow exported from ComfyUI. Put `{{prompt}}` in the positive
prompt input and `{{image}}` in the LoadImage filename for restyling. Install and
test that workflow's models and nodes in ComfyUI first. The panel does not convert
model architectures or install custom nodes. See the official
[ComfyUI API routes](https://docs.comfy.org/development/comfyui-server/comms_routes).

Restyle requires explicit image attachment and sends a metadata-free copy up to
2048 px; ComfyUI may retain both inputs and outputs. The first saved output can
be opened in a new Whetstone tab, leaving the source unchanged. Stop waiting
discards the result and deletes only this client's queued ComfyUI job; an
already-running server job may finish. A pending HTTP call can take up to its
120-second socket timeout to return. Closing Whetstone does not stop server work.

### Validation and hardware evaluation

Protocol tests use fake responses: they verify request formats, consent behavior,
restricted photo proposals, cancellation, and stale-document protection.
Optimizer tests verify decoded pixels, alpha, metadata, measured size limits and
source-file protection. Offscreen Qt checks cover clipboard content and both UIs.
The initial implementation used simulated server responses. A subsequent local
GPU smoke test is recorded below; it is not a broad model-quality benchmark.

For a useful comparison, test the same image and prompt with a small vision model
on CPU, on the local GPU, and on the Spark. Record model/quantization, context
limit, warm versus cold latency, and peak memory. The panel reports elapsed time;
it does not claim one inference runtime is universally faster.

## Project-local GPU service (Linux / WSL)

This checkout can run a separate Ollama service using
[scripts/local_gpu_ai.py](scripts/local_gpu_ai.py). It binds only to
`127.0.0.1:11435`, disables Ollama cloud features, and stores its runtime,
models and logs under ignored `.local-ai/`.

The launcher expects the official Linux AMD64 Ollama release extracted to
`.local-ai/runtime/` (containing `bin/ollama` and `lib/ollama/`). The local GPU smoke test below used the checksum-verified 0.40.19 release. It uses the system's
existing NVIDIA driver; it does not install drivers or change other services.

From the Whetstone directory in WSL:

```bash
python3 scripts/local_gpu_ai.py start
python3 scripts/local_gpu_ai.py pull    # installs the selected model if missing
python3 scripts/local_gpu_ai.py status
python3 scripts/local_gpu_ai.py stop
```

For the Image AI panel select **Ollama**, URL `http://127.0.0.1:11435`,
model `qwen3-vl:2b-instruct-q4_K_M`, and leave **CPU only** unchecked.
The quantized model is approximately 1.9 GB to download; inference needs
additional memory. The service allows one loaded model and one concurrent
request, uses a 4096-token context, and unloads idle models after two minutes.
GPU placement depends on available memory; check status and the service log.
The installer includes the Image AI panel, but does not bundle Ollama or model
weights. The launcher does not add a system startup entry, so run `start` after
restarting WSL. Image understanding and photo-command suggestions use this vision model;
pixel generation still uses the separately configured ComfyUI service.

### Local GPU smoke test — 2026-11-28

Verified with Ollama 0.40.19, Qwen3-VL 2B Instruct Q4_K_M, RTX 5070 12 GB,
4096-token context, through Whetstone's actual client:

| Test | Observed time | Result |
|------|---------------|--------|
| First request after initial installation | 90.07 s | Correctly read test text and identified two shapes |
| Repeated image, cached | 0.09 s | Correct number; not a fresh-image speed measurement |
| Different 640 × 400 synthetic image | 5.84 s | Correct text, colors and shapes |
| Text-only photo edit proposal | 0.32 s | Valid brightness ×1.2 command |

The first photo-plan attempt produced malformed JSON. Ollama photo proposals
now use a bounded grammar derived from the command schema (at most four commands)
and deterministic sampling; the retest produced the expected valid operation.
GPU logs reported all 29 layers offloaded and a CUDA vision encoder.
The running-model API reported 2,001,668,668 bytes for both total model allocation
and GPU allocation. This does not include every driver/runtime allocation.
These are single smoke-test observations, not averages or performance promises.
Other applications and large/dense images can change latency substantially.

## Local generation and restyling (ComfyUI)

Generation and restyling can run on your own graphics card through a
project-local ComfyUI installation. It is optional, not bundled with the app,
and not needed for editing or compression.

The helper script expects ComfyUI in `.local-ai/ComfyUI` and its Python
environment in `.local-ai/comfy-venv`, both inside the Whetstone folder. It
starts ComfyUI on `127.0.0.1:8188` only, in offline mode, with custom and paid
partner nodes disabled. From the Whetstone folder on Linux or WSL:

```bash
python3 scripts/local_image_ai.py start
python3 scripts/local_image_ai.py status
python3 scripts/local_image_ai.py stop
```

In the Image AI panel choose **Restyle image**, keep the ComfyUI URL
`http://127.0.0.1:8188` and checkpoint `sd_xl_turbo_1.0_fp16.safetensors`,
check **Send current image** (scroll the settings area if needed), enter the
prompt, and press Run. Use **Open generated image in new tab** to inspect the
result.

This basic SDXL Turbo workflow changes the overall appearance; it is not a
precise screenshot or UI editor and can alter text and layout. Original pixels
remain in their original tab. Model weights are not bundled with the app or
committed to Git. SDXL Turbo has its own
[Stability AI license](https://huggingface.co/stabilityai/sdxl-turbo/blob/main/LICENSE.md).

To start ComfyUI at sign-in on Linux, use
[scripts/whetstone-comfyui.service](scripts/whetstone-comfyui.service) as a
systemd user unit. Its paths are those of the author's machine; change them to
your Whetstone folder first.

Verified on 2026-11-28 with ComfyUI 0.46.0 (commit
`5f0d863aa0c52425ff27d48747bc45f9ab83c454`), PyTorch 2.14.1+cu130 and RTX 5070:
first 512 × 512 generation took 16.80 seconds; a 640 × 360 restyle took
3.19 seconds; a 3840 × 2112 input through Whetstone's existing size limit
produced a 2048 × 1120 image in 10.19 seconds. These are single smoke-test
observations, not performance promises. The checkpoint's SHA256 matched the
publisher's `e869ac7d6942cb327d68d5ed83a40447aadf20e0c3358d98b2cc9e270db0da26`.
