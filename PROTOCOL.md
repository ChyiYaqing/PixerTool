# Pixer local upload protocol

This protocol was recovered from `Pixer! 3.06.2` (`com.gigazone.main.pixer`).
The relevant decompiled methods are:

- `EditActivity.eternityImage`: grayscale dithering and 4-bit packing
- `ShareActivity.UploadImageTask.doInBackground`: direct-mode destination
- `ShareActivity.UploadImageTask.uploadFile(byte[], InetAddress, int, int, int)`: TCP framing

## Image format

The panel is 7.8" at 1872 x 1404, which the app addresses in either
orientation.

- Landscape input canvas: 1872 x 1404 pixels
- Portrait input canvas: 1404 x 1872 pixels, rotated while packing
- 16 grayscale levels (0 through 15)
- Two pixels per byte; the first pixel occupies the low nibble
- Payload size: 1,314,144 bytes in both orientations

The app first converts RGB with integer weights 19595, 38469, and 7471
(approximately Rec. 601). It then uses a one-dimensional error buffer that
persists between rows. Its quantization divisor is 17, producing 16 levels
from 8-bit grayscale.

## Transport

- Direct-mode host: `192.168.1.1`
- TCP port: `6000`
- No authentication or encryption

The sender opens one TCP connection and writes, without separators:

1. `#file#0008`
2. Payload length as eight zero-padded decimal digits
3. `imagebin`
4. Packed image bytes
5. `#MOVE#d`

For a normal Pixer image the complete header is:

```text
#file#000801314144imagebin
```

The Android app treats receipt of any six bytes after `#MOVE#d` as success; it
does not inspect their content. A 7.8" Pixer running stock firmware answers
`#end1#`.

## Status queries

The app's hotspot check (`MainActivityV2.checkPixer`) sends each command
without a separator and treats its next read of up to 64 bytes as the reply.
On a 7.8" frame with MCU firmware `GBT_170206-1_7.8A`, reached over a home
network, each reply arrived in a single read with no terminator, 8 to 210 ms
after the command:

| Command | Reply | Measured reply |
| --- | --- | --- |
| `#TEST#` | Greeting | `Hello PC!` |
| `bleVersion` | BLE firmware version | `GBT_BLE_v.A.14` |
| `iteVersion` | Display controller firmware version | `GBT_v.A.35` |
| `mcuVersion` | MCU firmware version | `GBT_170206-1_7.8A` |
| `batteryLevel` | Battery percentage | `100` |

When the greeting is longer than 9 characters, the app takes the text after
the first 9 as the BLE version and sends `bleVersion` without reading a
reply. That firmware variant has not been observed. PixerTool reads the BLE
version this way only when the longer greeting starts with `Hello PC!`, then
sends `bleVersion` and discards anything that arrives within 0.3 seconds. When the MCU version
has at least three `_`-separated fields, the app reads the second field, with
`-` removed, as a build number (`1702061` above).

TCP does not preserve message boundaries, so PixerTool keeps reading a reply
until the frame has been quiet for 0.3 seconds, 64 bytes have arrived, or the
connection closes.

The app's device page (`FrameInfoActivity.ConnTask`) instead sends `#STAT#`
to the address and port advertised by the mDNS service `_gigazone._tcp`, and
reads until `#END#`. The same frame answered with three comma-separated
fields: the 25-byte `MAC@serial` device identifier, the battery percentage,
and `#END#`. PixerTool does not send this query.

The app also sends commands that unpair the frame (`#TOFF#`, `#CLBT#`) and
that query or install firmware (`mcuImage`, `sendFile`). PixerTool never sends
the unpair commands. Only `pixer_firmware.py --install` and `--restore` send
`sendFile` (see "MCU firmware update").

## Dormant wake command

The APK also contains an unused UDP/6000 wake routine. It sends `#WAKE#N` and
expects `#WKED#`. Because no live call site exists in 3.06.2, the Mac tool does
not depend on it.

## Wi-Fi setup

The Android app's `PairingActivity` uses TCP port 6000 on the frame's hotspot.
It sends `#SSID#` and reads a two-digit ASCII count, then one 33-byte record per
network. Each record contains a 32-byte NUL-padded SSID and one ASCII security
type. Type `0` represents an open network.

Stock direct-mode firmware can return a fixed `00` followed by one blank
33-byte record with type `0`. PixerTool recognizes that response and uses
type `2` for the requested WPA2-Personal network.

The 134-byte setup request contains these fields in order. Text fields use UTF-8.

| Field | Bytes |
| --- | ---: |
| `#UPDT#` | 6 |
| SSID, NUL-padded | 32 |
| Password, NUL-padded or all zero for an open network | 32 |
| Account identifier, NUL-padded | 50 |
| Security type (`2` for WPA/WPA2-Personal) | 1 |
| Token with four decimal and eight lowercase hexadecimal digits | 12 |
| Official server selector (`1`) | 1 |

PixerTool uses `pixer@pixer.invalid` as a local account identifier. The frame
returns `#SMAC#` followed by a 25-byte device identifier in the form
`MAC@serial`, which the sender acknowledges with `#MACS#`. The original app
then checked connection status through its cloud service. PixerTool uses the
router's client list to confirm association separately. The setup request
travels in plaintext over the hotspot.

## Display refresh

The panel is driven by an ITE IT8951 controller: `res/raw/ite.bin` in the app
carries the header `ITEEPD8951_A0100` and the string `GBT_v.A.35`, which equals
the frame's reported `iteVersion`. Its command log names the user commands the
MCU sends: `USDEF_I80_CMD_DPY_AREA` (`0x0034`: x, y, w, h, mode),
`USDEF_I80_CMD_DPY_BUF_AREA` (`0x0037`) and `USDEF_I80_CMD_FILL_RECT`
(`0x003A`: x, y, w, h, mode, color).

The MCU firmware (`res/raw/pixer.bin`, the same `GBT_170206-1_7.8A` the frame
reports) is a TI CC3200 image loaded at `0x20004800`. Disassembly settles what
string searches could not:

- `#file#` does not write a file. Each received block goes straight to the
  IT8951 image buffer; the name is only logged.
- The `#MOVE#` handler reads one byte, logs it (`#MOVE#: %c`) and posts display
  message 12. The byte is not passed on, so it cannot select a mode.
- Message 12 sends `FILL_RECT(0, 0, w, h, mode 0, color 255)` and then
  `DPY_AREA(0, 0, w, h, mode 2)`. The area and mode come from a constant
  `{0, 0, 0, 0, 2}` with the panel size filled in. Mode 2 is GC16, the
  flashing full-quality waveform.
- The MCU does refresh small areas, but only for its own progress bar and
  status strip.

So with stock firmware every upload refreshes the whole panel with a flash, and
no network command changes that.

`pixer_firmware.py` patches 101 bytes of the stock image: 58 for the waveform and 43 for the partial load described below. The `#MOVE#` byte then
reaches the display routine. For `d`, what the app and PixerTool send, the
routine behaves as stock. A digit skips the white fill and refreshes the whole
area with that waveform mode. The patched image is installed with the app's own
`sendFile` path (see below). On stock firmware `--waveform` changes nothing, because the
byte is ignored. On a 7.8" frame with the patch installed, `#MOVE#3` updated the
picture without the white fill or a flash, and `#MOVE#d` still flashed as
stock (checked by eye, 2026-12-04). Replacing the whole picture with `#MOVE#3`
left a ghost of the old one; `#MOVE#2` (GC16 without the white fill) flashed
once and cleared it (checked by eye, 2026-12-04). The other digits have not
been tried.

The patch also lets an upload carry only a rectangle. Stock firmware handles
`#file#` like this:

1. It reads the four-digit name length and the eight-digit size.
2. It reads the name and logs it.
3. It reads the data in 1024-byte buffers and passes each one to the display
   task with its offset.

At offset 0 the display task sends `LD_IMG_AREA` (`0x0021`). The arguments are
endian 0, 4 bits a pixel and rotation 2, followed by the area: `{0, 0}` from a
template plus the panel size. It then writes each buffer as 1024 bytes,
whatever the buffer holds. The patched firmware copies the 8-byte name into
the RAM that held the `fileName=%s` log string, and uses it as the area: x, y,
w, h, each a little-endian 16-bit value. When x is 2048 or more, as it is for
`imagebin`, the area stays the whole panel. `pixer_upload.py --region` sends
a rectangle of 16-pixel columns, whose size is a whole number of 1024-byte
blocks, so no block runs past its end. The name waits in that slot until the
display task takes the first block. The MCU has four block buffers, freed in
order, so when an upload of at least five blocks completes, the next
upload's name cannot arrive before then. A transfer cut short before its
fifth block still leaves that window open. The `#MOVE#` refresh still covers the
whole panel, which with a digit changes only the pixels that differ. On a 7.8"
frame, `--region 96,96,256,256 --waveform 3` drew its 256 x 256 square at the
top left, the right way up, and left the rest of the picture unchanged
(checked by eye, 2026-12-04). So the controller reads the area in the
uploaded image's coordinates, before its 180-degree rotation. That upload took
3.8 s against 6.9 s for the whole image, about 1.3 s of each being the
conversion.

## MCU firmware update

After `#TEST#`, the MCU's maintenance loop accepts `sendFile`. It answers
`filepath`, reads the path with one `recv` of up to 64 bytes, reads the decimal
size with a second `recv`, answers `Start`, writes the data and answers `OK!`.
If the path names `/sys/mcuimgN.bin`, it then records that slot in
`/sys/mcubootinfo.bin` as the image to boot. `reset` restarts the MCU.

Because path and size are separate reads, each must arrive whole in its own
`recv`. TCP does not promise that; a pause after the path makes it very likely,
not certain. If both land in one `recv`, the MCU writes a file named after both, but still
switches the boot slot from the first 11 characters of that name, to a slot
it never wrote.

The app asks `mcuImage` for the running slot and writes `/sys/mcuimg3.bin` when
the answer is `1`, otherwise `/sys/mcuimg2.bin`. On `GBT_170206-1_7.8A`,
`mcuVersion` is matched on its first three characters, so `mcuImage` gets the
version string instead and the app always writes `mcuimg2`. So the slot that
runs cannot be read back, and `pixer_firmware.py` writes only the slot named
with `--slot 2` or `--slot 3`. Writing the slot that is running could leave
the frame with no good image if the write failed partway. After the `reset`,
the frame runs the slot written last, by either tool. On this firmware,
nothing but `pixer_firmware.py` writes `mcuimg3`, so it is the first
choice; after that, the slot not written last is. Like any restart on this firmware,
the `reset` leaves LAN connections closing immediately. After installing, the
frame needs the 15-second reset and `--setup-wifi` before it accepts uploads again.

The maintenance loop also contains factory commands (`fillRect`, `pattern1`,
`pattern2`, `logo`, `setVCOM`, `updateWF`, `setPanelID`). PixerTool does not
send them.
