# Frost Adaptive

Dynamic time-of-day wallpaper lighting, brightness-based Frost window opacity, an optional `systemd --user` timer, and a read-only Hyprland diagnostic/performance test.

All defaults resolve relative to the plugin directory:

- Source wallpaper: `../theme/backgrounds/Vesper.png` (never modified)
- Opacity switcher: `../frost` (`mist` | `frost` | `ink`)
- Rendered output & state: `$XDG_STATE_HOME/omarchy/frost-adaptive/` (fallback `~/.local/state/omarchy/frost-adaptive/`)
- Optional user units: `$XDG_CONFIG_HOME/systemd/user/frost-adaptive.{service,timer}`

Requirements: Python 3 and `ffmpeg`. Live desktop switching uses `omarchy-theme-bg-set` (or falls back to `swww` / `hyprctl hyprpaper reload`) and `../frost` inside a Hyprland session (`HYPRLAND_INSTANCE_SIGNATURE`).

## Commands

```sh
# Preview lighting, measured luminance, and chosen Frost profile without live changes
./adaptive/run apply --dry-run
./adaptive/run apply --time 13:00 --dry-run --json

# Render a lit wallpaper preview without changing desktop state
./adaptive/run apply --time 00:00 --no-wallpaper --no-opacity --output /tmp/vesper-night.png

# Apply live in an Omarchy Hyprland session
./adaptive/run apply
./adaptive/run apply --skip-unchanged

# Enable or disable the optional systemd user timer (default every 15min)
./adaptive/run start
./adaptive/run start --interval 30m --apply-now
./adaptive/run stop
./adaptive/run stop --remove-units

# Run read-only wallpaper lighting and Hyprland diagnostics/benchmark
./adaptive/run benchmark
./adaptive/run benchmark --json --samples 2 --ipc-probes 10
./adaptive/run benchmark --skip-wallpaper --strict
```

## Lighting & Adaptive Opacity

`adaptive/run` smoothly cosine-interpolates a cyclic 24-hour curve (`colortemperature` + `eq`) over `Vesper.png`:

- Dark night / predawn / dusk (`00:00–04:00`, `20:30–22:30`): cooler, dimmer tones that preserve dark-theme legibility.
- Dawn / golden hour (`06:30`, `18:30`): gentle warm twilight transitions.
- Morning / midday / afternoon (`09:00–16:30`): brighter, crisper daylight lift.

After rendering, it computes ITU-R BT.709 mean relative luminance (`0.2126 R + 0.7152 G + 0.0722 B` scaled to `[0, 1]`) and invokes `../frost <profile>`:

| Measured luminance | Profile | Focus / Unfocused / Blur | Rationale |
| --- | --- | --- | --- |
| `< 0.16` | `mist` | 69% / 64% / 4 | Dark backdrop keeps contrast high with stronger wallpaper visibility |
| `0.16 – 0.34` | `frost` | 80% / 74% / 5 | Balanced everyday glass |
| `>= 0.34` | `ink` | 93% / 89% / 6 | Bright backdrop benefits from higher opacity and blur for text contrast |

Thresholds can be tuned with `--low-threshold` and `--high-threshold`.

## Safety

- Never overwrites the source wallpaper and refuses symlink targets.
- Refuses live `apply` outside a Hyprland session unless `--dry-run` or render-only flags (`--no-wallpaper --no-opacity`) are passed.
- `benchmark` is strictly read-only: it renders into a temporary directory that is immediately deleted, and only runs read-only `hyprctl -j` queries (`version`, `monitors`, `clients`, `configerrors`, `getoption`).
- On systems without Hyprland or `hyprctl`, `benchmark` still measures the real `ffmpeg` lighting pipeline and reports `hyprland.available: false`.

## Tests

```sh
python3 adaptive/test_adaptive.py
```

The suite uses temporary directories and stubbed `frost`, `omarchy-theme-bg-set`, `systemctl`, and `hyprctl` binaries so running it makes no live host changes.
