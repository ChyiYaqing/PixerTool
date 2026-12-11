# Desk Focus Card

Configurable developer desk status and focus session card featuring a status badge, goal statement, checklist, progress bar, and UTC timestamp footer.

## Preview & Check

```bash
pixer-hub check hub/apps/dev-pomodoro --out-png preview.png
```

## Run & Configure

```bash
pixer-hub install dev-pomodoro
pixer-hub run dev-pomodoro --host 192.168.1.42 \
  --set title="Sprint 14 Focus" \
  --set status_badge="DEEP WORK" \
  --set goal="Finish release checklist before 16:00." \
  --set tasks="Review PR,Merge hub engine,Tag v0.2.0" \
  --set progress=0.75
```

### Options

- `title` (`string`, default `"Deep Work Session"`): Main card heading.
- `status_badge` (`string`, default `"FOCUS"`): Top-right status pill text.
- `goal` (`string`): Objective displayed above the checklist.
- `tasks` (`string`): Comma-separated checklist items.
- `progress` (`number`, default `0.65`): Session completion ratio (`0.0` to `1.0`).
- `invert` (`boolean`, default `false`): Invert to dark background with light ink.
