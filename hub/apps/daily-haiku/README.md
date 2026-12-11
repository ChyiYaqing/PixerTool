# Daily Haiku Poster

Minimalist daily poetry poster that rotates deterministically through 16 classic public-domain English haiku translations by Basho, Buson, Issa, and Shiki.

## Preview & Check

```bash
pixer-hub check hub/apps/daily-haiku --out-png preview.png
```

## Run & Configure

```bash
pixer-hub install daily-haiku
pixer-hub run daily-haiku --host 192.168.1.42 \
  --set align=center \
  --set invert=false
```

### Options

- `align` (`string`, default `"center"`): Text alignment (`center` or `left`).
- `invert` (`boolean`, default `false`): Invert to dark background with light ink.
