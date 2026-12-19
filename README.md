# Frost Liquid 4.0 for Omarchy

![Frost Liquid 4.0 Apple-style Liquid Glass showcase (dark, 2x Retina)](assets/apple-liquid-glass.png)

![Standalone dock shelf rendered with RecipeRole::Dock](assets/apple-liquid-glass-dock.png)

Frost brings Apple-style Liquid Glass optics to Omarchy — combining a real GLSL 450 offscreen renderer powered by [`SaMaili/liquid-glass-renderer`](https://github.com/SaMaili/liquid-glass-renderer) (MIT), guarded [`hyprnux/hyprglass`](https://github.com/hyprnux/hyprglass) compositor support for live lens refraction / chromatic aberration / Fresnel highlights on Hyprland 0.57+, and a full desktop theme with continuous rounded corners, soft shadows, and fluid animations.

Version 4.0 builds on the Settings & Control Center app, per-app opacity overrides, power modes, background-only terminal translucency, standalone floating glass dock, adaptive wallpaper lighting, productivity suite, opt-in shortcuts, and opt-in Hermes assistant tools.

## Real Apple-style Liquid Glass optics (v4.0)

Stock Hyprland `decoration.blur` only blurs and tints a flat rectangle. To match the optical look of [`SaMaili/liquid-glass-renderer`](https://github.com/SaMaili/liquid-glass-renderer), Frost 4.0 adds two real rendering layers:

1. **Offscreen GLSL 450 Liquid Glass engine (`liquid-glass/`):** Rust binary (`frost-liquid-render`) linked to `liquid-glass-core` (MIT, pinned commit `255d1a1412f5eae789fd0a5bf3444fd57b378b59`). Renders curved-lens SDF displacement, 7-tap spectral chromatic aberration, AgX2 blur mip pyramids, directional Fresnel specular rim lobes, ring shadows, continuous superellipse corners, `sdfUnion` merging, and refracting `GlyphField` clock digits over any wallpaper via EGL / OpenGL 4.5 (including Mesa `llvmpipe`). See [liquid-glass/README.md](liquid-glass/README.md).
2. **Live Hyprland 0.57 lens refraction (`hyprnux/hyprglass`):** `glass.lua.in` includes a guarded `if hl.plugin and hl.plugin.hyprglass then ... end` block that configures thick curved lens edges (`edge_height = 28`, `edge_thickness_px = 18`), `fresnel_reflection`, `chromatic_aberration`, directional `specular_strength`, lit `bevel_*` borders, `focus_light`, overlapping `frost` blur, `adaptive_contrast = 4.5`, and dedicated presets for `frost-dock`, `omarchy-bar`, and `quickshell`. Power modes (`performance` / `battery`) automatically dial down passes/dispersion or disable `hyprglass`. Run `./install-hyprglass --check` (then `--hyprpm` or `--build`) on your Omarchy 4 desktop to enable it — when `hyprglass` is not installed, Frost falls back cleanly to stock Hyprland blur with zero errors.

The standalone Quickshell dock ([dock/DockSurface.qml](dock/DockSurface.qml)) and [preview.html](preview.html) also upgrade to multi-layer specular lobes, chromatic edge hairlines, dual ambient/contact shadow stacks, and (in HTML) SVG `<feDisplacementMap>` edge refraction.

## Full desktop on Omarchy 4.6.1

Extract the archive, open a terminal inside the extracted directory, and run `./liquid` as your usual desktop user. Keep this directory for restoration. The full installer uses Omarchy's native theme switch, which can refresh running apps. It installs the Frost button, selects the Vesper wallpaper and coordinates the bar, dock shelf, launcher, menus, notifications, authentication dialogs and lock screen with a plum and champagne palette. Omarchy's templates propagate the palette to supported apps, including terminals, VS Code, Neovim, T3 Code and Obsidian. Dock visibility and pinned apps stay as you set them.

- Run `./frost mist` for more transparency or `./frost ink` for higher contrast. The button controls window effects. Its Off state leaves the palette and shell settings in place.
- Run `./liquid restore` to stop any Frost-owned adaptive lighting timer, return to the saved theme, restore previous window profile and bar and dock backgrounds. Later changes away from Glassy are preserved. The restore command uses Omarchy's theme switch and reselects the saved wallpaper if its original symlink target exists. It leaves the theme and button installed for reuse. Run `./install --remove` afterwards to remove the button and window effects. Remove Frost Liquid from Omarchy's theme picker only after switching away.
- Recovery data lives in `~/.local/state/omarchy/frost-liquid.json`. The installer refuses a second activation until you restore. If an installation fails after the widget is copied, the button may remain installed. The theme is stored under `~/.config/omarchy/themes/frost-liquid`. Existing locally installed theme files are reused.
- Open [preview.html](preview.html) locally to compare the profiles. This interactive approximation uses illustrative icons and CSS blur. The included AI-generated painting is 1672 × 941, below Omarchy's recommended 1920 × 1080. Choose a larger wallpaper from the desktop if needed.

## Frost 3.0 tools

All extra tools live inside the extracted directory and are opt-in:

| Tool | Purpose | Notes |
| --- | --- | --- |
| `./settings` | GTK 3 Settings & Control Center | Adjust radius, blur, opacity, speed, shadow, accent hex, power mode (`balanced` / `performance` / `battery`), spring motion (Lua), and per-app opacity (`app.class=percent`); saved to `~/.config/frost/settings.json`. Also toggles Wi-Fi/Bluetooth/audio/brightness and launches the tools below. |
| `./dock/run` | Standalone Quickshell floating glass dock | Raised-cosine magnification, running indicators, 12 frosted SVG icons, optional `ScreencopyView` hover previews, auto-hide on fullscreen. Matches the `^frost-dock$` blur layer rule in `glass.lua.in`. See [dock/README.md](dock/README.md). |
| `./adaptive/run` | Time-of-day wallpaper lighting & adaptive opacity | Smoothly shifts `Vesper.png` lighting via `ffmpeg`, measures BT.709 luminance to pick `mist` / `frost` / `ink`, manages an optional `systemd --user` timer (`start`/`stop`), and runs read-only diagnostics (`benchmark`). See [adaptive/README.md](adaptive/README.md). |
| `./productivity/run` | GTK 4 productivity suite | `search` (apps, files, clipboard, commands), `overview` (window thumbnails & activation), `tile` (smart layouts using Hyprland Lua dispatchers on Omarchy 4 or legacy dispatch on 3.8), and `previews` (text, images, PDF, directories, videos). See [productivity/README.md](productivity/README.md). |
| `./assistant/run` | Opt-in Hermes AI desktop tools | `palette`, `screen`, `agents`, `sidebar`, `voice`, and local SQLite `semantic` file search. Nothing runs in the background, and every Hermes send requires explicit payload review and secret checking. See [assistant/README.md](assistant/README.md). |
| `./shortcuts on\|hermes\|off` | Opt-in Hyprland Lua shortcuts | Writes `~/.local/state/omarchy/toggles/hypr/zz-frost-shortcuts.lua` (`SUPER+F9` Settings, `F10` Search, `F11` Overview, `F12` Sidebar). Preserves Omarchy's `SUPER+SPACE` menu unless you explicitly pass `hermes`. |

### Keeping terminal text crisp

Compositor window opacity fades an entire window including text. Frost reserves the window class `frost-foot` at 100% opacity so Foot can draw only its background translucent while text stays sharp:

```sh
foot --app-id=frost-foot -o colors-dark.alpha=0.76
```

## Window effects only

Extract the archive and run this from the extracted folder in a terminal on the Omarchy desktop, as your normal user.

```sh
./install
```

Omarchy 4 with the standard shell gets a **◈** button on the right of the bar. Left-click to cycle Frost → Mist → Ink → Off. Right-click to restore your previous appearance. Hover to see the active profile. If you only want the desktop effect, run `./frost frost` directly and skip the widget.

Omarchy 3.8 with Hyprland 0.53–0.54 gets the same window effects and terminal controls. It uses Waybar and has no Omarchy 4 widget. Both paths require Python 3, hyprctl and the stock Omarchy toggle loader. The bar also uses Omarchy's plugin commands and jq.

| Command | Focused | Unfocused | Best use |
| --- | ---: | ---: | --- |
| `./frost frost` | 80% | 74% | Everyday use |
| `./frost mist` | 69% | 64% | Strong wallpaper visibility, closest to the references |
| `./frost ink` | 93% | 89% | Long reading or coding sessions |
| `./frost toggle` | | | Switch between Frost and Off |
| `./frost status` | | | Show the selected profile |
| `./frost off` | | | Remove the override and restore the previous mode |

Fullscreen opacity is set to 100% in every profile. A dark app theme and a wallpaper with distinct light and dark areas work best. Hyprland applies opacity to each entire window, including text, images and video. It cannot independently restyle an app's internal sidebars, buttons or panels. Apps that suppress blur, draw their own transparent surfaces or use special window rules can look different. The window-only installer leaves your wallpaper, bar theme and lock screen unchanged.

## Restore or remove

Run `./install --remove` from the extracted folder. It turns Frost off and asks Omarchy to remove the locally installed widget. Omarchy may keep a backup of the widget. If installed through Omarchy's Git plugin manager, run `./frost off` first and then use the plugin manager to remove it. Disabling the bar button alone leaves the desktop profile active.

The installed widget also includes the command at `~/.config/omarchy/plugins/frost.glass/frost`. Use that copy if you no longer have the extracted folder.

## How it works

- Frost writes one generated override in Omarchy's Hyprland toggle folder, normally `~/.local/state/omarchy/toggles/hypr/zz-frost.lua` or `zz-frost.conf`. The profile and original transparency mode are stored in its first line. Treat this as a generated file. A new profile replaces it.
- On Omarchy 4, when available, the built-in window transparency command enables Glassy so supported GTK apps and terminals request blur. This can refresh Omarchy's theme files. Off restores the earlier mode if Glassy is still selected. If Glassy was already enabled, some transparency remains after switching off.
- The installer leaves your main Hyprland config intact. A failed live reload, new configuration errors or an unexpected corner radius trigger rollback. Custom overrides loaded after the toggle folder can take precedence.
- Enable Animations in Omarchy Appearance before applying Frost. Software rendering can leave blur and shadows disabled. If a terminal does not pick up the change, open a new window. On a system without a working desktop, remove only the generated `zz-frost` file and restore Window Opacity from Appearance when the session is back.

## Checks

```sh
python3 tests/test_appearance.py
python3 tests/test_frost.py
python3 adaptive/test_adaptive.py
python3 productivity/tests/test_productivity.py
python3 -m unittest assistant/tests/test_assistant.py
node dock/tests/test_dock.mjs
cargo build --release --manifest-path liquid-glass/Cargo.toml
./install-hyprglass --check
omarchy-plugin-validate .    # Omarchy 4
tests/verify.sh lua          # Hyprland with Lua, or use conf on 0.54
./frost print --profile mist --format lua
```

The automated tests use temporary homes and simulated desktop commands. The verification script asks the installed Hyprland binary to parse each profile without applying it.
