# Frost Liquid for Omarchy

Frost gives tiled and floating apps a blurred backdrop, 18 px continuous corners, a one-pixel champagne and lavender rim, and soft shadows. Windows ease in from 94% scale, settle when moved, and fade out on close. Workspace changes slide a short distance while fading.

## Full desktop on Omarchy 4.6.1

Extract the archive, open a terminal inside the extracted directory, and run `./liquid` as your usual desktop user. Keep this directory for restoration. The full installer uses Omarchy's native theme switch, which can refresh running apps. It installs the Frost button, selects the Vesper wallpaper and coordinates the bar, dock shelf, launcher, menus, notifications, authentication dialogs and lock screen with a plum and champagne palette. Omarchy's templates propagate the palette to supported apps, including terminals, VS Code, Neovim, T3 Code and Obsidian. Dock visibility and pinned apps stay as you set them.

- Run `./frost mist` for more transparency or `./frost ink` for higher contrast. The button controls window effects. Its Off state leaves the palette and shell settings in place.
- Run `./liquid restore` to return to the saved theme, previous window profile and bar and dock backgrounds. Later changes away from Glassy are preserved. The restore command uses Omarchy's theme switch and reselects the saved wallpaper if its original symlink target exists. It leaves the theme and button installed for reuse. Run `./install --remove` afterwards to remove the button and window effects. Remove Frost Liquid from Omarchy's theme picker only after switching away.
- Recovery data lives in `~/.local/state/omarchy/frost-liquid.json`. The installer refuses a second activation until you restore. If an installation fails after the widget is copied, the button may remain installed. The theme is stored under `~/.config/omarchy/themes/frost-liquid`. Existing locally installed theme files are reused.
- Open [preview.html](preview.html) locally to compare the profiles. This interactive approximation uses illustrative icons and CSS blur. The included AI-generated painting is 1672 × 941, below Omarchy's recommended 1920 × 1080. Choose a larger wallpaper from the desktop if needed.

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
python3 tests/test_frost.py
omarchy-plugin-validate .    # Omarchy 4
tests/verify.sh lua          # Hyprland with Lua, or use conf on 0.54
./frost print --profile mist --format lua
```

The Python tests use temporary homes and simulated desktop commands. The verification script asks the installed Hyprland binary to parse each profile without applying it.
