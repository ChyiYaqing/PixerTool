# Window Seat

A clock beside an aircraft window. Each half hour the window shows another photograph taken from an aircraft: Fuji, Everest, Mont Blanc, the Maldives, Greenland, Venice, London and more, 48 in all, with a caption below that says where it is. Beside it are the date, the time in large figures, and a calendar of the month with today marked; weeks start on Monday. The colon blinks once a second.

## Run

```bash
pixer-hub install window-seat
pixer-hub run window-seat --host 192.168.1.42 --every 0.01
```

This needs the patched ("partial") firmware. Each run draws the next second and waits for it to start, so the colon keeps the beat of the clock; `--every 0.01` only leaves a short pause between runs. Stop it with Ctrl-C.

- Each second only a small rectangle around the colon is sent, without a flash; each minute, one around the time.
- When the view changes, on the hour and at half past, the whole panel is redrawn with one flash, so no ghost of the old view stays. The SDK also does this 30 minutes after the last flash.
- The colon stays on while a long song on the `music` line moves, so that one rectangle does not take in the time between them.
- The colon pauses a few seconds while a whole picture is sent, and for a second when a Wi-Fi upload is slow.
- Keep the frame on USB power.

For a single run, or once a minute from cron, turn the blinking off, or the colon may be left out until the next run; add `--firmware stock` on stock firmware:

```bash
pixer-hub cron window-seat --host 192.168.1.42 --set blink=false
```

## Options

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `timezone` | string | empty | IANA time zone such as `Asia/Shanghai`. Empty uses the time zone of the computer that runs the app. A computer without time zone data needs `pip install tzdata` for a name. |
| `language` | string | `en` | Language of the date, the calendar and the caption below the window, `en` or `zh`. |
| `blink` | boolean | `true` | Blink the colon each second. `false` keeps it on. |
| `music` | boolean | `false` | Show the song and artist this computer is playing, from any player, in one line below the time. The line is empty while nothing plays, and shows the reason when the song cannot be read. A song too long for the line rests ten seconds at its start, then moves on a step each second, while `blink` is on; otherwise it is cut. Needs macOS, and `pixer-hub` must run on the Mac that plays. |

## Preview

```bash
pixer-hub check hub/apps/window-seat --out-png preview.png
```

The preview is drawn at `preview_at` in UTC, with the colon on.

## Photographs and type

No network at run time. The photographs in `views/` are public domain, CC0 or CC BY, from Wikimedia Commons; [CREDITS.md](CREDITS.md) names each author, source and licence. The catalog has 48 photographs, and the view changes each half hour. The same local clock time on the next day shows the same photograph. To use your own, overwrite one in `hub/apps/window-seat/views` with a 512x848 JPEG, keep its name, and build and install your copy. Its caption is in `views/captions.json`, in catalog order: the place, then two lines of up to 720 pixels; `caption-type-zh.ttf` holds only the characters used there and in the date and calendar.

`make_cabin.py` draws the cabin wall and the window's frame. It is a developer tool that needs NumPy.

`clock-type.ttf` is a subset of Quicksand at weight 650 (Latin letters, digits and punctuation), renamed as its license asks, Copyright 2011 The Quicksand Project Authors, under the [SIL Open Font License 1.1](FONT-LICENSE.txt). `caption-type-zh.ttf` is a subset of Noto Sans SC, Copyright 2014-2021 Adobe, whose reserved name "Source" it does not use, under the [same licence](FONT-LICENSE-ZH.txt). The app code is [MIT](LICENSE).
