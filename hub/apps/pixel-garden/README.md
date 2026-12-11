# Procedural Pixel Garden

Deterministic daily botanical ink illustration drawn directly into a 1872x1404 16-level grayscale framebuffer using pure Python math and zero external dependencies.

## Preview & Check

```bash
pixer-hub check hub/apps/pixel-garden --out-png preview.png
```

## Run & Configure

```bash
pixer-hub install pixel-garden
pixer-hub run pixel-garden --host 192.168.1.42 \
  --set seed="spring-bonsai" \
  --set caption="ACER PIXERA - STUDIO EDITION" \
  --set invert=false
```

### Options

- `seed` (`string`, default `""`): Custom seed string. Leave empty to generate a new specimen every UTC calendar day.
- `caption` (`string`, default `""`): Custom label for the specimen plate at the bottom.
- `invert` (`boolean`, default `false`): Invert to a dark night-ink palette.
