# Contributing to Pixer Hub

Pixer Hub hosts community e-paper apps in-repo under `hub/apps/<id>/`. Every app renders a 1872x1404 4-bit grayscale frame using Python 3.9+ standard library and `pixer.render` (or optional Pillow).

## 3-Step Submission Flow

1. **Scaffold a new app**

   ```bash
   pixer-hub new my-app-id --name "My App" --author "Your Name"
   ```

   This creates `hub/apps/my-app-id/` containing `pixer-app.json`, `app.py`, `README.md`, and `LICENSE`.

2. **Implement `render(ctx)` in `app.py`**

   Export a `render(ctx)` function (matching `manifest.entry`, default `app.py:render`) that returns a `pixer.render.RenderResult` or packed 1,314,144-byte (`FRAME_BYTES`) 4-bit grayscale frame.

   Available `AppContext` attributes:
   - `ctx.config`: immutable mapping of typed config options declared in `pixer-app.json` (overridable at runtime via `--set key=value` on `pixer-hub run` and `pixer-hub cron`)
   - `ctx.now`: timezone-aware UTC `datetime` (`preview_at` during offline preview)
   - `ctx.width`, `ctx.height`: target panel dimensions (`1872x1404` landscape or `1404x1872` portrait)
   - `ctx.preview`: `True` during CI and gallery preview generation (must stay offline and deterministic)
   - `ctx.assets_dir`: `Path` to the app's installed bundle directory (not OS-enforced sandbox read-only; `pixer-hub` sets installed files read-only and re-verifies every file's SHA-256 hash before each run)
   - `ctx.data_dir`: writable per-app `Path` for state or cache during live runs
   - `ctx.now_playing()`: what the computer running `pixer-hub` is playing, as `title`, `artist`, `album`, `playing` (`False` while paused) and `source` (the player's bundle identifier), or `None` when no player is active. Needs macOS and raises `PixerError` elsewhere; the preview gets a fixed sample. Set `min_pixertool` to `0.2.0` to use it. `pixer-hub info` and the trust prompt list it as the advisory `reads now playing`

3. **Validate, inspect the preview, and open a PR**

   ```bash
   pixer-hub check hub/apps/my-app-id --out-png preview.png
   ```

   `pixer-hub check` runs manifest validation, AST advisory scanning, and dual-render determinism verification (rendering twice with `ctx.preview=True` and requiring byte-identical frames). Open `preview.png` to verify legibility and contrast on 16-level grayscale e-paper, then open a Pull Request using the Hub App PR template.

## Manifest Rules (`pixer-app.json`)

- `schema_version`: must be `1`.
- `id`: lowercase letters, digits, and hyphens (`^[a-z0-9][a-z0-9-]{1,38}$`), matching the folder name.
- `name`: non-empty string, up to 60 characters.
- `version` and `min_pixertool`: semantic versions (`X.Y.Z`).
- `summary`: up to 120 characters; `description`: up to 1000 characters.
- `author`: non-empty string, up to 64 characters.
- `license`: valid SPDX identifier (for example `MIT`, `Apache-2.0`) matching the bundled `LICENSE` file.
- `requires`: `[]` (preferred, zero third-party deps) or `["pillow"]`. No other pip dependencies are permitted.
- `network`: list of ASCII hostnames contacted during live runs, or `[]` for offline apps.
- `orientation`: `"landscape"` or `"portrait"`.
- `refresh_minutes`: `null` or integer `>= 1`.
- `preview_at`: ISO-8601 UTC timestamp (for example `"2026-06-15T09:30:00Z"`) used for deterministic gallery previews.
- `config`: list of typed fields (`string`, `integer`, `number`, `boolean`) with `name`, `type`, `default`, and `help`.
- `tags`: 1 to 6 unique lowercase tags (`^[a-z0-9][a-z0-9-]{0,23}$`).

## Security Rules

- All source code and assets must live directly inside `hub/apps/<id>/` in this repository.
- Symlinks, `.pth` files, non-regular files, and case-insensitive filename collisions are rejected.
- Forbidden filenames (`setup.py`, `pyproject.toml`, `pixer.py`, `pixer_upload.py`, `pixer_firmware.py`, `pixer_web.py`) and top-level modules shadowing Python stdlib or `pixer` are rejected.
- Allowed file extensions: `.py`, `.json`, `.txt`, `.md`, `.png`, `.jpg`, `.jpeg`, `.ttf`, `.otf`, `.csv`, `.svg`, plus `LICENSE`.
- Size limits: 2 MB max per file, 5 MB max total per app, 200 files max.
- Offline deterministic preview: during `pixer-hub check` and catalog builds, `ctx.preview` is `True` and outbound sockets are blocked. `pixer-hub check` renders twice in preview mode and requires byte-identical output; apps that fetch live data must render deterministic fixture data when `ctx.preview` is `True`.
- Static AST advisory scan: imports such as `subprocess`, `socket`, `urllib`, `http`, or `ctypes`, and dynamic calls (`eval`, `exec`, `compile`, `__import__`, `os.system`, `os.popen`) are flagged as advisories and shown to users before execution.

## How Users Safely Preview, Install, and Trust Apps

Community apps run Python with the user's account privileges, so Pixer Hub separates inspection from execution:

1. **Preview without running code**: `pixer-hub preview <id> -o preview.png` downloads only the pre-rendered static PNG and verifies its SHA-256 digest.
2. **Inspect metadata and advisories**: `pixer-hub info <id>` prints author, declared network hosts, dependencies, AST advisories, and zip SHA-256.
3. **Install without executing**: `pixer-hub install <id>` downloads and extracts the app archive after verifying both the archive SHA-256 and every per-file SHA-256.
4. **Explicit hash-pinned trust & pre-run integrity check**: before every execution, `pixer-hub run <id> --host <ip>` re-verifies every installed file's SHA-256 hash and prompts for approval of the exact zip SHA-256 on first run (and again if an update changes the hash). Pass `--set key=value` for config overrides; non-interactive and cron runs must pass `--trust-sha256 <sha256>`.
