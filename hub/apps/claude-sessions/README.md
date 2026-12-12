# Claude Code Sessions

What the Claude Code sessions on your computer are doing. Every session whose transcript changed in the last ten minutes is counted in the header. Up to four are listed at the top with their state (`Thinking`, `Running <tool>` or `Your turn`), project, title and last activity. One session is followed below, a line per step:

- `>` a prompt you typed, or `/command args` for a slash command
- `->` a tool call and what it worked on (a file, a pattern, a command's description)
- `·` a reply, in gray
- `x` a tool call that failed

The line under the last step shows the followed session's state. New steps add lines to the page; when the page is full it turns to the newest steps. The followed session stays while it works. When it waits for you, the latest working session is followed instead.

## Options

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `projects` | string | `"~/.claude/projects"` | Claude Code transcripts folder (`<project>/<session>.jsonl`); `~` expands to your home directory. |

## Data and privacy

The app reads local Claude Code transcripts, which hold your prompts, Claude's replies and the tool calls it made. Reading them is the app's purpose, so its default points into your home directory. It reads at most the last 2 MB of each transcript changed in the last ten minutes. Subagent transcripts and wrappers Claude Code adds around prompts are skipped. Those excerpts end up on the frame's screen. No network.

To keep the same session and page from one run to the next, the app writes `state.json` in its data folder (`~/.local/share/pixer/hub/data/claude-sessions/` by default). The file holds the followed transcript's path and the first step on the page. Deleting it starts over with the latest working session.

Times are in the local time zone of the machine running `pixer-hub`.

## Preview

The gallery preview never reads your home directory. It shows four built-in sessions relative to `preview_at` (2026-06-15 09:30 UTC): one followed through six steps, three listed above.

```bash
pixer-hub check hub/apps/claude-sessions --out-png preview.png
pixer-hub run claude-sessions --host 192.168.1.42 --every 10
pixer-hub cron claude-sessions --host 192.168.1.42
```

## Changes from `examples/claude_sessions.py`

- One frame per run: `pixer-hub` redraws every minute (`refresh_minutes` is 1), or every few seconds with `run --every`. The original polled every 2 seconds in one process. It also held back a change to the list while the page grew, so the two never went to the frame as one tall rectangle. That needed to know what the frame showed, so it is gone. The followed session and page now live in `state.json` (see above).
- Screen text and step marks are English and ASCII, so they render without a CJK font. Transcript text is shown as written and needs a CJK font for Chinese, which `pixer.draw.font` finds on Raspberry Pi OS (`fonts-noto-cjk`) and macOS.
- The `--font` option is gone. `--projects` became the `projects` option.
