# Omarchy Frost Assistant (Opt-In)

Local, opt-in AI desktop tools under `assistant/` styled to match Frost Liquid's palette (`../theme/colors.toml`). Nothing here is installed automatically, no background daemons or polling loops run, and no commands returned by AI are executed automatically.

## Safety Guarantees

- **Explicit review before sending:** every Hermes request goes through a review gate (`assistant/core.py`).
  - Terminal mode prints the exact payload, attachments, byte size, and `hermes` command, and refuses to send on non-TTY stdin without `--yes` (use `--dry-run` to inspect safely).
  - Secret-like patterns (API keys, private key blocks, Bearer tokens, password/secret assignments) block sending unless masked with `--redact` or explicitly overridden with `--allow-secrets`.
  - GTK 4 mode requires clicking **Preview Exact Payload** and then **Confirm & Send to Hermes**; responses are read-only with a manual **Copy Response** button.
- **No automatic execution or monitoring:** screenshots (`grim`/`slurp`), recordings (`parecord`/`arecord`/`ffmpeg`), OCR (`tesseract`), local transcription (`whisper`), and `agents` snapshots only run when you explicitly trigger them.
- **Local-only semantic index:** indexes only explicitly supplied paths, never scans `$HOME` implicitly, and skips symlinks, hidden entries, binaries, and sensitive filenames (`.env*`, `*.pem`, `*.key`, `id_rsa*`, `*credentials*`, `*secret*`, `*token*`, `*.sqlite*`, `.ssh`, `.gnupg`, `.aws`).

## Subcommands

Run `./assistant/run <subcommand> [options]`. Pass `--cli` for terminal mode or `--gui` in a Wayland/X11 GTK 4 session.

| Command | Purpose | Local Tools Used (optional) |
| --- | --- | --- |
| `palette` | AI command palette with prompt, file, clipboard, or `wofi` input | `hermes`, `wl-paste`, `wofi` |
| `screen` | One-shot screenshot or image OCR staged for explicit review | `grim`, `slurp`, `tesseract`, `hermes` |
| `agents` | Point-in-time read-only dashboard of Hermes `status`, `cron list`, and `kanban list` (or `--snapshot FILE`) | `hermes` |
| `sidebar` | Unified Frost Liquid GTK 4 companion sidebar (Screen, Voice, Search, Agents + Review pane) | GTK 4 (`gi`), `wl-copy` |
| `voice` | Push-to-record bounded clip (1–60s) or draft transcript reviewed before sending | `parecord`/`arecord`/`ffmpeg`, `whisper`, `hermes` |
| `semantic` | Zero-dependency SQLite semantic file search (word/stem TF-IDF + char 3-grams) | stdlib `sqlite3` |

## Examples

```sh
# Preview exact payload without calling Hermes
./assistant/run palette --prompt "Summarize this diff" --context-file notes.md --dry-run

# Redact flagged secrets and send after explicit confirmation
./assistant/run palette --prompt "Review snippet" --context-file sample.txt --redact

# Manual region capture + OCR review (nothing sent automatically)
./assistant/run screen --region --dry-run

# Point-in-time local Hermes snapshot (no polling)
./assistant/run agents --cli
./assistant/run agents --snapshot path/to/snapshot.json --json

# Local semantic search (explicit directories only)
./assistant/run semantic index ./docs ./assistant
./assistant/run semantic search "explicit review gate"
./assistant/run semantic --json search "redaction" --ask "Explain how review works" --dry-run

# Launch Frost Liquid GTK 4 companion sidebar on Wayland/X11
./assistant/run sidebar

# Push-to-record voice draft (or review a typed transcript)
./assistant/run voice --transcript "Draft a commit message summary" --dry-run
```

Set `OMARCHY_FROST_HERMES_BIN` to override `hermes` discovery. By default Hermes runs with `--query-file - --oneshot --quiet --format text --safe-mode` (stdin avoids shell interpolation); pass `--unsafe-tools` only if you deliberately want to omit `--safe-mode`.

## Tests

```sh
python3 -m unittest assistant/tests/test_assistant.py
```

All tests use temporary directories, fake CLI stubs, and zero live AI calls or host changes.
