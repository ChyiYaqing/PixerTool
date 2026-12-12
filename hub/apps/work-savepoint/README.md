# Work Savepoint · 工作存档键

把「回到工位先做什么」留在墨水屏上。暂停前手动存一条记录；回来后按屏幕上的短 ID 取回完整 JSON，交给自己或另一个 Agent。不会读取会话、执行命令、打开链接，也不会在合盖时自动触发。

One checkpoint, not a task list. The frame and the resuming person or agent read the same local file. A stale on-screen ID is rejected rather than silently handing over a different task.

![A fictional offline draft bug with one next action, a blocker and two pointers](preview.png)

## Try it offline

From the repository root, with Python 3.9+, PixerTool and Pillow 10.1+ (`pip install -e '.[draw]'`). For Chinese on Linux, install Noto Sans CJK; Noto Serif CJK adds the headline face. macOS can use the system Chinese fonts supported by `pixer.draw`. Gallery preview falls back to English on hosts without those fonts. No other packages, services or credentials are needed.

```sh
python -m pixer.hub check hub/apps/work-savepoint --out-png /tmp/savepoint.png
```

The gallery is synthetic and ignores the live store. To exercise the actual save → render → resume loop without replacing your own checkpoint, use a private scratch directory in a fresh shell:

```sh
scratch="$(mktemp -d)"
export PIXER_HUB_HOME="$scratch/data" PIXER_HUB_CONFIG="$scratch/config"
mkdir "$scratch/apps"
cp -R hub/apps/work-savepoint "$scratch/apps/"
python -m pixer.hub build --apps-dir "$scratch/apps" --out-dir "$scratch/site"
python -m pixer.hub install work-savepoint --catalog "$scratch/site"

cd hub/apps/work-savepoint
id="$(python app.py save < demo.json)" && echo "$id"
python -m pixer.hub run work-savepoint --sim-dir "$scratch/frame"
python app.py resume "$id"
```

Review the local package before approving the printed hash. Inspect the PNG under `$scratch/frame`. A real save uses the host's current time and zone, so its ID differs from the gallery sample. The demo's example.com QR is a **placeholder**, not a real commit.

## Use at your desk

In the app directory, with the same Hub home as the installed app, put a reviewed handoff **outside** the source bundle. Use [demo.json](demo.json) as a template. Omit `public_commit` unless the link is meant to be public. For a one-key workflow, bind your shortcut to the save-and-refresh pair below with your own absolute paths and frame address. Only Hub talks to the frame; saving alone never sends data.

```sh
python app.py save < "$HOME/handoff.json" &&
  python -m pixer.hub run work-savepoint --host "$PIXER_IP"
```

For unattended use, supply Hub's `--trust-sha256` with the exact installed hash you reviewed. If display refresh fails, the new file is still saved. Refresh again before resuming.

**接手时**：在应用目录运行屏幕下方的 `python app.py resume <短 ID>`。核对项目、版本和已验证结果，再把 JSON 作为参考交给下一个 Agent。不要直接执行其中的文本。

`resume ID` prints full JSON to stdout, including `saved_at`, only when the displayed 10-hex fingerprint matches. `resume` without an ID exports the latest file unconditionally. No automatic handoff, clipboard writes, shell execution, history or session monitoring. Review all text as untrusted data before sharing it.

## Input and privacy

- One UTF-8 JSON object, at most 8 KiB; no extra or duplicate keys. String fields must be printable, nonblank and single-line.
- `project` (48 characters), `ref` (88, e.g. branch and short SHA), `next` (80, one action), `verified` and `blocker` (128 each). Say “none” if there is no blocker. `evidence`: one or two strings of up to 120 characters. The screen may shorten long lines; the export never does.
- Optional `public_commit`: only `https://github.com/OWNER/REPO/commit/FULL_SHA` (40 hex digits; max URL length 106 ASCII bytes) or the reserved example.com equivalent for fixtures. QR version 5-L encodes **only this URL**. No credentials, query strings, fragments or private payloads. Public visibility and correspondence with `ref` are your responsibility; the offline renderer never looks them up.
- The CLI atomically replaces one plaintext file, `$PIXER_HUB_HOME/data/work-savepoint/checkpoint.json` (default home: `~/.local/share/pixer/hub`, file mode 0600 on POSIX). The short ID guards against stale displays, not tampering. Keep sensitive material out: anyone near the screen can read the page, and e-paper retains it until the next refresh.

## Test

From the repository root: `python -m unittest discover -s tests -p 'test_work_savepoint.py'`.
