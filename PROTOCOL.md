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
`#end1#`. Firmware from `pixer_firmware.py` since `PXU` answers `#end0#` to an
upload of a rectangle until a whole picture has been loaded since the frame
started: the display controller's memory then held nothing of the panel, so the
rest of the panel is gone. The block writer sets the digit at `0x20006bac` when
it loads a whole picture; the SDK and the HAL then send the whole picture.

`PXV` firmware uses the last two of those six bytes as a mark (verified on
the frame 2026-12-22). A whole picture's first block copies bytes 2
and 3 of its 8-byte name there, and the end of every upload, finished or cut
short, adds 2 to the second one. PixerTool sends `im`, two random bytes, `ebin`:
the first byte is neither 0 nor `0`, the second is odd, so the count never
reaches 0. A sender whose reply is not its previous one plus 2 knows that
someone else uploaded in between. Two pictures get the same mark once in about
32000 times. Every other firmware reads that name as `imagebin`, because only
its first two bytes matter there.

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

`pixer_firmware.py` patches 139 bytes of the stock image: 58 for the waveform, 43 for the partial load, 9 for the controller power and 29 for refreshing only the loaded area,
all described below. The `#MOVE#` byte then reaches the display routine. For
`d`, what the app and PixerTool send, the routine fills the panel white and
redraws it with GC16, as stock. A digit skips the white fill and refreshes the
loaded area with that waveform mode. The patched image is installed with the app's own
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
fifth block still leaves that window open. On a 7.8"
frame, `--region 96,96,256,256 --waveform 3` drew its 256 x 256 square at the
top left, the right way up, and left the rest of the picture unchanged
(checked by eye, 2026-12-04). So the controller reads the area in the
uploaded image's coordinates, before its 180-degree rotation. That upload took
3.8 s against 6.9 s for the whole image, about 1.3 s of each being the
conversion.

The refresh used to cover the whole panel too: the display routine sent
`DPY_AREA` for the whole panel whatever was loaded. With a digit only the
pixels that differ change, but GL16 (`#MOVE#3`) still drives the black pixels
that stay black, so on a clock that ticked each second every black stroke on
the panel shimmered. Now, at block 0, the block writer also keeps the area it
loads in the 8 bytes of the `#MOVE#: %c` log string, unused since the waveform
patch. The display routine sends `DPY_AREA` for that area, or for the whole
panel after `d`. Both run in the display task, which reads block and `#MOVE#`
messages from one queue in the order the upload sent them, so the next upload
cannot change the area before this refresh reads it. The routine needed 16 more
bytes: the `displayText: %s` log string after it, whose one log line is
removed. The string starts as the whole panel, for a `#MOVE#` before any upload.

Uploads load with rotation 2, and `DPY_AREA` has no rotation argument. The
MCU's own status text and icons load with rotation 0, where image and panel
coordinates are the same, so they do not show which `DPY_AREA` takes. The
device does: the routine turns the loaded area 180 degrees, to
(1872 - x - w, 1404 - y - h, w, h), and on a 7.8" frame a clock redrawn each
second (36 KB rectangles, 0.7 to 0.9 s each) changed only its seconds while
the rest of the panel stayed still (checked by eye, 2026-12-07). So
`DPY_AREA` takes panel coordinates.

A rectangle only works while the controller still holds the picture around
it. Between uploads, stock firmware does not keep it. The display task runs its
power routine after each message; the routine drives GPIO22 low, and the
IT8951 loses its supply, so its memory fades. The exception is an upload in
progress: after each block the task marks the upload as running and skips the
power-off until `#MOVE#`. With the waveform and partial-load patches, which keep
that power logic, on a 7.8" frame a rectangle sent 3 s after a whole picture landed
cleanly, but after 10 s the rest of the panel showed light gray, after 30 s
darker gray and after about a minute two flat grays. A rectangle whose blocks
were spread over a minute, and later over ten minutes, so the supply stayed
on within one upload, showed correctly (checked by eye, 2026-12-04 and
2026-12-07).

Keeping the supply on is not enough by itself. Before it waits, each task
clears its bit in a busy word. When every bit is clear, the idle hook hands
over to TI's power framework, which may put the CC3200 into low-power deep
sleep (LPDS). The firmware's pin parking table sets GPIO22 (the supply) and
GPIO30 to high impedance with a weak pull-down for LPDS, and waking does not
restore their earlier high level. The IT8951 supply rail itself has not been
measured. Stock firmware runs the whole power-on routine before each message that
arrives with the supply off, so it never depends on what happened during
sleep. The network task keeps its
bit set while a connection is open, so the slow uploads above never let the
MCU sleep. A first version of the patch kept the supply on after a refresh
but still let the MCU sleep, and skipped the power-on routine. After 2 minutes
idle, the next upload got no acknowledgement, the panel did not change, and
the frame stopped answering until a 15-second reset. Most likely the
controller lost its state during sleep, and the MCU then waited forever for
it to report ready.

The patch keeps the supply on after a `#MOVE#` refresh, and only then. The
display task's flag for the supply gets a third value: 0 off, 1 upload in
progress (stock), 2 on after a refresh. While the flag is 2, the task keeps
its busy bit set, so the normal idle path cannot put the MCU to sleep. A
refresh that completes normally sends `LD_IMG_END`, waits for the LUT engine
to go idle, and then turns the panel drive power (`0x0038`) off, so the
controller is left with no transfer open. Other messages end as stock: an
upload cut short (message 14) always powers off, and the factory pattern
commands, the IT8951 update and the `temp` query power off unless an upload
is in progress. The `reset` command and some Wi-Fi disconnect paths put the
MCU into hibernation directly, whatever the flag says. After any of these, and
after a restart, the controller's picture can no longer be trusted, and the
protocol has no way to report it: send a whole picture before the next
rectangle. On a 7.8" frame with the patch, a whole picture followed by a
`--waveform 3` rectangle after 2 minutes, and again after 10 minutes, of idle
time landed cleanly, with the rest of the picture intact (checked by eye,
2026-12-07). While a picture is held, the MCU does not sleep and the
controller stays powered, so the frame draws more current. This has not been
measured, and the patch suits a frame kept on USB power.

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
it never wrote. Padding the path with NULs to 64 bytes makes that merge
harmless, but a 64-byte path split after its 16th byte then reads as size 0,
which stock firmware accepts: it writes an empty file and boots that slot. The
short path survives that split, so neither client-side scheme covers both on
stock firmware. A split inside the path or the size also reads as a small
size: `/sys/mcuimg` then `3.bin` reads as 3 and boots slot 3 after writing 3
bytes elsewhere, and a size cut short reads as at most 11098. `PXU` firmware
turns any size under 16 KiB away at `0x20004c34`, before the file is opened (the
app's BLE image, 25293 bytes, still passes), so `pixer_firmware.py` pads the path when the frame
runs `PXU` or later and pauses after it otherwise. The new image's guard counts only
from the install after the one that writes it.

The app asks `mcuImage` for the running slot and writes `/sys/mcuimg3.bin` when
the answer is `1`, otherwise `/sys/mcuimg2.bin`. On `GBT_170206-1_7.8A`,
`mcuVersion` is matched on its first three characters, so `mcuImage` gets the
version string instead and the app always writes `mcuimg2`. So stock firmware
cannot report the slot that runs. `pixer_firmware.py` writes the slot number
into the version string of the image it installs (`GBT_170206-1_PXV2` or
`GBT_170206-1_PXV3`, at `0x2001ef4c`; `PXU` images report the same way, and `PXT` images from 2026-12-18 report the
same way but take any size; the reply pointer at `0x200391bc` is set
from the LZSS-packed data table at `0x2001f3c0`). The frame then reports the
slot of the image actually running, even after the bootloader falls back, and
the next install writes the other slot. On any other image it writes only the
slot named with `--slot 2` or `--slot 3`. Writing the slot that is running could leave
the frame with no good image if the write failed partway. After the `reset`,
the frame runs the slot written last, by either tool. On this firmware,
nothing but `pixer_firmware.py` writes `mcuimg3`, so it is the first
choice; after that, the slot not written last is. On stock firmware, like any
restart, the `reset` leaves LAN connections closing immediately, and the frame
needs the 15-second reset and `--setup-wifi` before it accepts uploads again.
The patched image sets the connection flag in STA mode too (below), and a
restarted frame accepts LAN connections again within about 15 s (verified
2026-12-18).

The maintenance loop also contains factory commands (`fillRect`, `pattern1`,
`pattern2`, `logo`, `setVCOM`, `updateWF`, `setPanelID`). PixerTool does not
send them.

## Disassembly notes (not yet hardware-tested)

Static disassembly of stock `pixer.bin` (`GBT_170206-1_7.8A`, loaded at
`0x20004800`) establishes the exact mechanisms behind these firmware
limitations. `pixer_firmware.py` now applies the STA-flag fix below; the other
candidates are not applied.

- **LAN connections closing after a restart.** `TransferTask` reads every 6-byte
  command through `0x20005a50`, which checks a flag byte at `0x20038ea5`
  (`0x20005a54..0x20005a66`: `cbz r3, return 0`) before calling `sl_Recv`.
  The `#file#` image data loop checks the same byte again at `0x2000688a` /
  `0x2000688e` and `0x200068cc`. Right after `sl_Accept` succeeds (`0x20006b7e`),
  `TransferTask` checks `wifiCfg.mode` at `0x20038a38` (`0` AP, `1` STA) and
  branches over setting `0x20038ea5 = 1` whenever `mode != 0`
  (`0x20006b80: cbnz r0, 0x20006b98`). Socket close (`0x20006aea`) likewise
  skips clearing `0x20038ea5` in STA mode. LAN uploads work right after
  `--setup-wifi` only because `#UPDT#` flips `mode` to `1` while `0x20038ea5`
  is still `1` from the AP connection. After a restart clears RAM, `0x20038ea5`
  remains `0` in STA mode, so `0x20005a50` returns `0` and `TransferTask`
  immediately closes the socket at `0x20006ae4`. Note that `0x20006cb8` clears
  `0x20038ea5` only on SimpleLink event ID `6` (`SL_WLAN_STA_DISCONNECTED_EVENT`,
  an AP-mode event when a client leaves the frame's hotspot); a STA-mode router
  disconnect fires event ID `2` (`0x20006ce2` -> `0x200063f2` -> `0x20006184`,
  `EVENT_DISCONNECTION`), which writes `0x20038ea4` and `0x20038ea0` without
  touching `0x20038ea5` (unless `*(uint32_t*)0x20038e98 == 2`, where it calls
  `0x20011bb4` and halts at `0x200061b6: b .`, so a router drop breaks LAN
  uploads only if it resets the frame). Bypassing only `0x20005a66` is unsafe
  because the `#file#` data loop would still skip writing bytes and reply
  `#end1#` (`0x20006ba8`). The viable candidate fix is to set `0x20038ea5 = 1`
  unconditionally after `sl_Accept` (`0x20006b7e..0x20006b89`: `movs r0, #1;
  strb.w r0, [r8]; ldr r0, [r6]; cbnz r0, 0x20006b98; movs r5, #32`), keeping
  `AP_TIMER_UPDATE` (`0x20`) gated on `mode == 0` (leaving `0x20038ea5 == 1`
  in STA mode, which `0x2000b53a` reads for shutdown-timer control, matching
  the post-`--setup-wifi` state). `pixer_firmware.py` applies exactly this
  (file offset `0x237e`). Verified on the frame 2026-12-18.
- **Power-off 5 minutes after a boot on the home network.** The turn-off timer
  task (`0x2000b6bc`) calls `0x2000b53a` at boot, which starts a 300 s timer
  (`0x2001f0ac`) while `0x20038ea4` (a hotspot client is connected) is `0`.
  Its callback (`0x2000b698`) posts message 1, and the task asks the power task
  for message 6, `Power Off`. Only hotspot events (`AP_TIMER_UPDATE`) stop the
  timer, so after `--setup-wifi` it stays stopped, but every cold boot on the
  home network powered the frame off 5 minutes later. `pixer_firmware.py`
  rewrites the task's dispatch (`0x2000b706`, file offset `0x6f06`, plus the
  literal at `0x707c`) to power off on expiry only on the hotspot. Verified:
  the frame stayed on 8 minutes after a boot and rejoined by itself after a
  router restart.
- **LPDS parks the display supply.** Before LPDS, `back_up_soc_data`
  (`0x20010a5e`, the `0xe61` writes to `0x4402e108`/`0x4402e10c` identify it)
  calls `cc_io_park_safe` (`0x20011f0c`) on a 28-entry table at `0x20038724`,
  set up from the packed data table. Every entry is `WEAK_PULL_DOWN_STD`
  (`0x200`), including `{PIN_15, "GPIO_22"}` (the IT8951 supply, `0x20038784`)
  and `{PIN_53, "GPIO_30"}` (`0x34`), the second line the power-on routine
  (`0x20009762`) drives high. The loop skips pins 10 to 13
  (`0x20011f5a..0x20011f69`), none of which is in the table. Candidate, so the
  MCU may sleep while the controller keeps its picture: make that check skip
  pins 14 and 52 instead (`subs r0, #14; beq; cmp r0, #38; beq; b 0x20011f2e;
  nop x3`, bytes `0a3805d0401e03d0401e01d0401ee1d1` ->
  `0e3805d0262803d0e4e700bf00bf00bf`) and drop the busy-bit hold at `0x67ac`.
  Do not flash that candidate. TI's datasheet (SWAS032F, pin attributes) lists
  GPIO22 and GPIO30 as Hi-Z in LPDS, whatever they drove before, with at most an
  internal pull, which it rates at 5 to 10 uA. An unparked pin therefore stops
  driving, the controller loses its supply and the frame hangs as patch F did.
  Parking both pins with the weak pull-up could only work if the board has no
  stronger pull-down on them, which has not been measured.
- **Sleeping for a set time.** `reset` calls `0x20011bb4`, which hibernates the
  CC3200 for 330 ticks of its 32768 Hz clock and boots by timer. `PXV` reads a
  number of seconds from the 9th byte of the command, so `resetin 600` sleeps
  601 s and `reset` 1 s; the most is 131070. Unlike `Power Off` below, the BLE
  chip does not cut the supply, so the frame starts by itself. Verified on the
  frame 2026-12-22: `resetin 60` had it back on the LAN after 72 s, `reset`
  after 12 s.
- **Upload speed.** On a clean link the Wi-Fi is not the limit: in the upload
  traced, the frame's TCP window opened at 33 KB and filled, with nothing sent
  twice (packet loss can still stall an upload for seconds). Five things in the
  MCU cost time (measured on a 7.8" frame, 2027-01-02, one whole picture after 2 s of
  silence: 3.2 s before, 1.4 s now). The `#file#` loop logged each 1024-byte
  block on the 115200-baud UART with a polling driver (`0x20006886`), and slept
  10 ms when its four buffers were in use (`0x2000689a`). The shared SPI routine
  (`0x200123f8`) spends about 18,500 instructions on a block; the block writer
  now has its own loop with 8,000 (`0x200097fa`). That loop also yields every 32
  words: all tasks have priority 1, so the receive task used to wait for each
  block to be written before it could ask the Wi-Fi chip for the next (2.2 s
  before the yield). Raising the receive task's priority gained 0.05 s more but
  lets it interrupt code that relies on not being interrupted, such as the
  busy word (`0x2001ab8c`) and the power-off check (`0x2000b712`). Receiving
  without writing takes 1.6 s in 1024-byte pieces and 1.15 s in 2048-byte
  ones, which is about what the Wi-Fi chip delivers. The shared one stays
  as it was: the icon loader (`0x20008a64`) sends 3200 bytes, 128 at a time,
  without looking at the controller's ready pin, and its FIFO holds 2048.
  Whether it would overflow at the higher speed was not tested. And the Wi-Fi chip saved
  power on the home network (`0x20006136`), which made a connection after a
  second of silence wait 20 to 120 ms.
- **Reading the panel's picture back.** Stock firmware contains a complete burst
  read of the IT8951's memory (`0x20009822`: address, count, buffer; commands
  `0x12` and `0x13`) that nothing calls. A network command for it would have to
  run in the display task while the supply is on. Not built: the mark above
  covers the known use, noticing another computer's upload.
- **Sleep cuts the MCU's power.** `Power Off` (`0x20008d58`) sends `poff\n`
  to the BLE chip and spins at `0x20008d72: b .`; the BLE chip then switches
  the CC3200 off, so a sleeping frame has no Wi-Fi to wake from. The BLE
  firmware (`res/raw/ble.bin`, `GBT_BLE_v.A.14`) parses only `test`, `cgag`,
  `chgr`, `gagr`, `gagrd`, `gagwr`, `batt`, `what`, `poff`, `dfumode`,
  `fwversion`, `addr`, `startdog` and `stopdog` from the MCU, and the app
  never uses BLE. `ble.bin` is a serial DFU stream (SLIP frames) for a Nordic
  nRF51; unpacked, its code makes no SoftDevice call that adds a GATT service or
  characteristic (SVC `0xa0`, `0xa2`), so there is nothing to connect to and write.
- **`mcuImage` unreachable and slot-readback caveats.** At `0x200050ac` (file
  offset `0x08ac`), the maintenance loop compares the received command against
  `"mcuVersion"` (`0x2000536c`) with `movs r2, #3` (`0x200050b0`, file offset
  `0x08b0`, bytes `03 22`), shadowing `strncmp(..., "mcuImage", 8)` at
  `0x20005634` (as noted in `pixer_firmware.py`). Changing file offset `0x08b0`
  from `0x03` to `0x0a` (`movs r2, #10`) makes `mcuImage` reachable, where
  `0x20005642` formats `*(uint8_t*)0x20039120` with `sprintf("%i", ...)`.
  However, that byte is loaded at boot from `/sys/mcubootinfo.bin`
  (`0x20009f3e`) and overwritten immediately by `sendFile` (`0x20004d4e`: `1`
  when the 12th path character is `'2'`, `2` otherwise): the value is 0-based
  (`mcuimg2` -> `"1"`, `mcuimg3` -> `"2"`), reflects the pending slot between
  `sendFile` and reboot rather than the running image, and may disagree with
  the running image after a bootloader rollback.
- **`#WAKE#N` absent from MCU firmware strings.** No `#WAKE`, `#WKED`, `WAKE`,
  or `wake` ASCII string appears anywhere in `pixer.bin` (static string check;
  byte-by-byte comparison is not ruled out).
- **`sendFile` framing.** At `0x20004bb0` (file offset `0x03b0`), `sendFile`
  sends `"filepath"`, zeroes a 64-byte stack buffer, reads the path with
  `sl_Recv(..., 64, 0)` (`0x20004bea`, retrying on `EAGAIN` at `0x20004bf4`),
  copies it via `sprintf` (with no trailing NUL if all 64 bytes are filled),
  zeroes the buffer again, and calls a second `sl_Recv(..., 64, 0)`
  (`0x20004c18`, no `EAGAIN` retry; errors jump to `0x20004e44`) for the
  decimal length parsed with `atoi`.
