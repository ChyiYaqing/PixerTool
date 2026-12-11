# Year & Day Progress

Minimal offline calendar progress card displaying exact year progress, quarter progress, ISO week number, day progress, and remaining days.

## Preview & Check

```bash
pixer-hub check hub/apps/year-progress --out-png preview.png
```

## Run & Configure

```bash
pixer-hub install year-progress
pixer-hub run year-progress --host 192.168.1.42 \
  --set title="2026 Progress" \
  --set show_quarter=true \
  --set invert=false
```

### Options

- `title` (`string`, default `"Year Progress"`): Heading shown at the top of the card.
- `show_quarter` (`boolean`, default `true`): Include current quarter breakdown.
- `invert` (`boolean`, default `false`): Invert to dark background with light ink.
