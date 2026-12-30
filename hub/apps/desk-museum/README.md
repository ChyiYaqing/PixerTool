# Desk Museum

Each day one ordinary desk object is hung as a museum piece: a line drawing in a vitrine, and a wall label that takes it far too seriously.

## Preview & Check

```bash
pixer-hub check hub/apps/desk-museum --out-png preview.png
```

## Run & Configure

```bash
pixer-hub install desk-museum
pixer-hub run desk-museum --host 192.168.1.42
```

### Options

- `timezone` (`string`, default `"UTC"`): IANA time zone. Empty uses the computer's zone.
- `seed` (`string`, default `""`): Optional seed. Empty uses the local date.
- `invert` (`boolean`, default `false`): Dark gallery with light ink.
