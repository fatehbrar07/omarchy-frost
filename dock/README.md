# Frost Liquid Standalone Dock

An optional, standalone Quickshell floating glass dock styled after the Frost Liquid / Vesper palette (`#201c2b` smoked plum, `#efc4a6` champagne accent, `#d3aff7` lavender, `#eee8fc` frosted ink).

It runs independently via `quickshell -p dock` with no dependency on internal `qs.Commons` / `qs.Ui` modules and makes zero changes to the rest of the repository or your system configs.

## Features

- **Floating glass shelf** — layered frosted plum background, 1 px champagne/lavender rim, top specular inner highlight, and soft multi-layer drop shadow.
- **Smooth magnification** — continuous raised-cosine pointer falloff keeps the icon anchored under the cursor while adjacent slots breathe outward symmetrically.
- **Live running indicators** — champagne glow pill for the active app, frosted pill for a single open window, multi-dot row (up to 3 dots) for multiple windows, hollow lavender ring when all windows are minimized, and pulse feedback while launching.
- **Live hover window previews** — frosted popover rendered with Quickshell's `ScreencopyView` (`captureSource`, `live`, `constraintSize`, `hasContent`) showing up to 4 open windows per app, workspace badges, hover close button, and click-to-focus. Falls back to a glass placeholder card if a compositor lacks `hyprland-toplevel-export-v1` or before the first frame arrives.
- **Original glass icon set** — 12 custom-drawn frosted squircle SVGs in `dock/icons/` (`apps`, `browser`, `chat`, `editor`, `files`, `generic`, `mail`, `media`, `music`, `notes`, `settings`, `terminal`). Toggle between glass-first and system icon themes at any time.
- **App launching & focusing** — launches via `uwsm-app` / `gtk-launch` / `gio` (or `omarchy-launch-tui` for terminal entries), focuses and raises existing windows through Hyprland's Lua dispatcher (`hl.dsp.focus` + `hl.dsp.window.alter_zorder`), restores minimized windows from `special:minimized`, and falls back to `Toplevel.activate()` on non-Hyprland Wayland compositors.
- **Profile & context menu** — right-click any icon to open/focus, launch a new window, close all windows, switch live between `Mist` / `Frost` / `Ink`, or toggle glass vs. system icons.
- **Auto-hide on fullscreen** — steps aside automatically whenever a true fullscreen window (`fullscreen >= 2`) covers the active workspace.

## Quick start

```sh
./dock/run
```

Useful flags:

```sh
./dock/run --profile mist         # more wallpaper visibility (mist | frost | ink)
./dock/run --icon-mode system     # prefer system icon theme over dock/icons/
./dock/run --config /path/to.json # load a custom config (defaults to ~/.config/frost-dock/config.json if present, else dock/config.json)
./dock/run --no-previews          # disable ScreencopyView hover popovers
./dock/run --reduced-motion       # disable animations and spring easing
./dock/run --check                # validate files & print command without launching
```

## Configuration

Copy `dock/config.json` to `~/.config/frost-dock/config.json` (or pass `--config`) to customize. Edits are hot-reloaded live via `FileView`.

| Key | Default | Notes |
| --- | --- | --- |
| `profile` | `"frost"` | `"mist"` (62%), `"frost"` (74%), or `"ink"` (90%) shelf opacity |
| `iconMode` | `"glass"` | `"glass"` prefers `dock/icons/*.svg`; `"system"` prefers `Quickshell.iconPath()` |
| `iconSize` | `48` | Base icon size in pixels (`32`–`72`) |
| `magnification` | `1.52` | Peak scale factor (`1.0`–`1.9`) |
| `magnifyRadius` | `2.35` | Falloff radius in slots (`1.2`–`4.0`) |
| `slotGap` | `6` | Spacing between slots (`2`–`16`) |
| `bottomMargin` | `12` | Distance from bottom screen edge (`4`–`48`) |
| `showPreviews` | `true` | Enable hover `ScreencopyView` popover |
| `showAppsButton` | `true` | Show the leftmost 3×3 glass Apps launcher button |
| `appsLauncherCommand` | `""` | Custom launcher command; empty probes `omarchy-launch-menu`, `walker`, `fuzzel`, `wofi`, `rofi` |
| `reducedMotion` | `false` | Disable transitions and launch pulsing |
| `pinned` | *(8 groups)* | Desktop ID strings or `{ id, name, icon, aliases, exec }` objects |

## Optional Hyprland backdrop blur

The dock sets `WlrLayershell.namespace: "frost-dock"`. It renders cleanly as translucent glass on its own, and on Omarchy 4.6.1 / Hyprland Lua you can optionally add this rule to your own Hyprland config for live compositor blur behind the shelf:

```lua
hl.layer_rule({
  match = { namespace = "^frost-dock$" },
  blur = true,
  ignore_alpha = 0.3,
  no_anim = true,
})
```

This standalone dock does not touch your Hyprland config or Omarchy toggles.

## Layout

- `run` — executable bash launcher with CLI overrides and `--check` mode
- `shell.qml` — `ShellRoot` state, config watcher, Hyprland/Wayland window sync, launching, focus/restore dispatch, multi-screen `Variants`
- `DockSurface.qml` — per-screen `PanelWindow`, glass shelf, magnification layout, running indicators, tooltips, and context menu
- `PreviewPopup.qml` — frosted hover popover with live `ScreencopyView` thumbnails
- `DockModel.js` — pure JS config, icon matching, window grouping, launch argv builder, and magnification geometry
- `config.json` — default Frost Liquid dock configuration
- `icons/` — 12 original frosted-glass SVG icons
- `tests/test_dock.mjs` — Node.js unit and static verification suite

## Validation

Run locally (no Wayland session required):

```sh
node dock/tests/test_dock.mjs
bash -n dock/run
./dock/run --check
```

Note: Live desktop rendering, Hyprland `blur` backdrop, and `ScreencopyView` frame streaming require Quickshell (`quickshell` / `qs`) and a Wayland compositor (such as Omarchy 4.6.1 with Hyprland). On headless environments without Quickshell or `qmllint`, static checks and unit tests verify the JS logic, SVG XML, config, launcher script, and QML structure.
