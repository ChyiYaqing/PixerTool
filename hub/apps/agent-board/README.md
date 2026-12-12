# Agent Sessions Board

A list of the coding-agent sessions running on your computer: Claude Code, Antigravity and Codex, newest first, up to seven on one screen. Each row shows:

- a pixel pet for the agent, the agent name and the project folder
- the model, the state (`Thinking`, `Running <tool>`, `Your turn`, or `Needs input` when the agent asked you a question or wants a plan approved) and how long ago it last moved
- context size (with a fill bar when the agent reports its context window), cache hit rate and the number of active subagents
- a `>` preview of the question it asked, its latest reply, or your latest prompt (`You: ...`)

Sessions waiting on you are drawn bold and black; working ones are gray. The header counts running and waiting sessions. With nothing active it shows "No active agent sessions".

## Options

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `claude_projects` | string | `"~/.claude/projects"` | Claude Code transcripts (`<project>/<session>.jsonl`). |
| `antigravity_brain` | string | `"~/.gemini/antigravity-cli/brain"` | Antigravity transcripts (`<conversation>/.system_generated/logs/transcript.jsonl`). |
| `codex_sessions` | string | `"~/.codex/sessions"` | Codex rollouts (`**/*.jsonl`). |
| `active_minutes` | integer | `15` | A session shows while its transcript changed within this many minutes. At least 1. |

`~` expands to the home directory of the user running `pixer-hub`. A folder that does not exist just contributes no sessions.

## Data and privacy

The app reads local agent transcripts, which hold your prompts, the agents' replies and the tool calls they made. Reading them is the app's purpose, so its defaults point into your home directory. It reads at most the last 2 MB of each transcript changed within `active_minutes`, plus a few header lines for the title and project. For Antigravity sessions it may check whether folders named in tool calls exist or hold a `.git` folder, to name the project. Those excerpts end up on the frame's screen. The app writes nothing and uses no network.

Times are in the local time zone of the machine running `pixer-hub`, like the transcripts' own timestamps once parsed.

## Preview

The gallery preview never reads your home directory. It shows five built-in sessions (two Claude Code, one Antigravity, two Codex) relative to `preview_at` (2026-06-15 09:30 UTC).

```bash
pixer-hub check hub/apps/agent-board --out-png preview.png
pixer-hub run agent-board --host 192.168.1.42 --set active_minutes=30
pixer-hub cron agent-board --host 192.168.1.42
```

## Changes from `examples/agent_board.py`

- One frame per run: `pixer-hub` redraws every minute (`refresh_minutes` is 1). The original polled every 2 seconds and sent flash-free partial updates itself. Each run reads the transcripts afresh.
- Screen text is English so it renders without a CJK font. Transcript text (prompts, replies, titles) is shown as written and needs a CJK font for Chinese, which `pixer.draw.font` finds on Raspberry Pi OS (`fonts-noto-cjk`) and macOS.
- The `--font` option is gone. The `--claude-projects`, `--antigravity`, `--codex` and `--active-minutes` flags became the options above.
- The Claude Code transcript parser from `examples/claude_sessions.py` is bundled as `board_sessions.py`.
