# Moiré Print

A daily black-and-white print made from two ring fields. The interference pattern changes with the date.

## Preview & Check

```bash
pixer-hub check hub/apps/moire-print --out-png preview.png
```

## Run & Configure

```bash
pixer-hub install moire-print
pixer-hub run moire-print --host 192.168.1.42
```

### Options

- `timezone` (`string`, default `"UTC"`): IANA time zone. Empty uses the computer's zone.
- `seed` (`string`, default `""`): Optional seed. Empty uses the local date.
- `invert` (`boolean`, default `false`): Light rings on dark paper.
