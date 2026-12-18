# Omarchy Frost Productivity

Standalone Python 3 + GTK 4 (PyGObject) productivity suite for Omarchy 4 / Hyprland, styled from `../theme/colors.toml`. It never writes fake data and never alters your compositor config.

## Subcommands

```sh
productivity/run search     # Spotlight-like app, file, clipboard & command launcher
productivity/run overview   # Live window thumbnail grid with activation & smart tiling
productivity/run tile       # Smart workspace tiling (auto, master-stack, grid, etc.)
productivity/run previews   # File, PDF, directory & window previews where supported
```

## Search

- **Apps:** Parses real XDG `.desktop` entries (honors `Hidden`, `NoDisplay`, `OnlyShowIn`, `NotShowIn`, strips field codes).
- **Files:** Uses `fd`, `rg --files`, or stdlib `os.walk` across user directories (or `--root DIR`).
- **Clipboard:** Reads `cliphist list` when installed, or the current `wl-paste` selection on Wayland. Reports unavailable honestly if neither works.
- **Commands:** Built-in Frost/productivity actions (only when the target script exists) plus `$PATH` executables.
- **Prefixes:** `@` / `app:`, `/` / `file:`, `:` / `clip:`, `>` / `cmd:`.

CLI examples:

```sh
productivity/run search --query "frost" --json
productivity/run search --kind files --root ~/Documents --query "notes"
productivity/run search --query "@firefox" --launch 0
```

## Window Overview & Smart Tiling

- Reads real clients, workspaces, and monitors via `hyprctl -j`.
- Captures visible pixels on active workspaces with `grim -g` (cached under `$XDG_CACHE_HOME/omarchy-frost/productivity/thumbnails`).
- Reports inactive-workspace and occlusion limits honestly instead of fabricating thumbnails.
- Click a card (or pass `--activate 0x...`) to run `hyprctl dispatch focuswindow`.
- Smart tiling computes non-overlapping rectangles inside monitor `reserved` insets (handling `scale` and `transform` rotation): `auto`, `master-stack`, `grid`, `columns`, `rows`, `bsp`, `focus`, `split-h`, `split-v`, and `restore-tiled`.

```sh
productivity/run overview --json
productivity/run overview --activate 0xabc123
productivity/run tile --layout grid --gap 12 --dry-run --json
productivity/run tile --layout master-stack --ratio 0.6
```

## Previews

- **Images:** Metadata and dimensions via `GdkPixbuf`; rendered with `Gtk.Picture`.
- **PDFs:** Page 1 rendered via `pdftoppm` when installed.
- **Text / Code / Config:** Safe UTF-8 preview (NUL-checked, line/byte capped).
- **Directories:** Sorted listing (up to 60 entries).
- **Videos:** Thumbnail via `ffmpegthumbnailer` when installed; otherwise honest metadata-only report.
- **Windows:** Live visible-region capture via `grim` on active Hyprland workspaces.

```sh
productivity/run previews --capabilities --json
productivity/run previews --path README.md --cli
productivity/run previews --window --json
```

## Requirements

- Python 3.11+ (uses stdlib `tomllib`), PyGObject GTK 4 (`gi.repository.Gtk` 4.0) for GUI windows.
- Optional native tools: `hyprctl`, `grim`, `cliphist`, `wl-paste`, `wl-copy`, `fd` / `rg`, `xdg-open`, `pdftoppm`, `ffmpegthumbnailer`.
- When `WAYLAND_DISPLAY`/`DISPLAY` or `hyprctl` is absent, GUI and live compositor actions exit non-zero with a clear message; `--json` / `--cli` / `--dry-run` / `--capabilities` still work truthfully.

## Tests

```sh
python3 productivity/tests/test_productivity.py
```

Tests run in isolated temporary directories with stubbed IPC binaries and touch no live desktop settings.
