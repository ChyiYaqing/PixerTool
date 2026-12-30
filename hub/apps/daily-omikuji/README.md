# Daily Omikuji

One fortune slip a day: a rank, a short original verse, and a note on what to do or leave alone.

## Preview & Check

```bash
pixer-hub check hub/apps/daily-omikuji --out-png preview.png
```

## Run & Configure

```bash
pixer-hub install daily-omikuji
pixer-hub run daily-omikuji --host 192.168.1.42 --set language=zh
```

### Options

- `timezone` (`string`, default `"UTC"`): IANA time zone. Empty uses the computer's zone.
- `language` (`string`, default `"zh"`): `zh` or `en`.
- `seed` (`string`, default `""`): Optional seed. Empty uses the local date.
- `invert` (`boolean`, default `false`): Night slip.

`omikuji-type.ttf` is a subset of IBM Plex Sans SC, used under the SIL Open Font License 1.1. See `FONT-LICENSE.txt`.
