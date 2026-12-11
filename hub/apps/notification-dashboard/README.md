# Notification Dashboard

The date and time across the top and, below, the newest notification your scripts queued: title, the time it arrived, up to four lines of body, and how many arrived today. With an empty queue it shows "No notifications".

## Queueing notifications

The bundled `notify.py` appends one JSON line (`time`, `title`, `body`) to the queue file. Run it from the installed app folder, or copy it anywhere:

```bash
python3 ~/.local/share/pixer/hub/apps/notification-dashboard/*/notify.py "Build passed" "#42 on main passed all checks"
python3 notify.py "Backup done" --notes /path/to/notes.jsonl   # a queue other than the default
```

## Options

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `notes_file` | string | `"~/.cache/pixer/notes.jsonl"` | Queue file to read; `~` expands to your home directory. Must match `notify.py --notes`. |

## Data and privacy

The app reads only `notes_file`, which lives in your home directory because it is the data the app exists to show. It writes nothing and uses no network. Lines that are not valid notifications are skipped. Times are in the local time zone of the machine running `pixer-hub`, matching the timestamps `notify.py` writes.

## Preview

The gallery preview never reads the queue. It shows a built-in "Build passed" note from 12 minutes before `preview_at` (2026-06-15 09:30 UTC) and a fixed count of 3.

```bash
pixer-hub check hub/apps/notification-dashboard --out-png preview.png
pixer-hub cron notification-dashboard --host 192.168.1.42
```

Adapted from `examples/dashboard.py` and `examples/notify.py`. The original polled the queue every 2 seconds and sent partial updates; here `pixer-hub` redraws once a minute (`refresh_minutes` is 1), so a new notification appears within a minute.
