#!/usr/bin/env python3
"""Patch the Pixer MCU firmware for flash-free and partial updates, and install it.

Stock firmware ignores the byte after #MOVE#: every upload first fills the
panel white, then redraws it with waveform mode 2 (GC16), which flashes.
The patched firmware keeps that for "d", the byte the app and PixerTool send.
A digit 0-9 skips the white fill and redraws with that waveform mode instead.
Any other byte redraws with mode 2 and no fill.

Stock firmware also loads every upload as the whole panel. The patched firmware
reads the 8-byte file name as a rectangle (x, y, w, h, little-endian 16-bit)
and loads the pixels into just that area. "imagebin", the name the app sends,
reads as x >= 2048, which still loads the whole panel. A digit after #MOVE#
then refreshes only that area, so the rest of the panel is not driven.

Between uploads, stock firmware also powers the display controller off, and
the MCU's deep sleep parks its supply pin (weak pull-down), so the picture in its memory
fades within seconds. After a refresh the patched firmware keeps the
controller powered and the MCU awake, and a rectangle sent minutes later still
lands on the picture shown, unless the frame restarted or lost power in
between. This costs power: the patch suits a frame kept on USB power.

Stock firmware closes every LAN connection after a restart until the frame is
reset and set up again; the patched firmware keeps accepting them. Each
installed image names its slot in mcuVersion, so the next install finds the
slot that is not running. PROTOCOL.md has the analysis.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import socket
import sys
import time
from pathlib import Path
from typing import Optional

import pixer_upload as pixer


# pixer.bin from Pixer! 3.06.2 (res/raw/pixer.bin), MCU firmware GBT_170206-1_7.8A.
STOCK_SHA256 = "cd4d8bd6d084243cd9280e80f0a5ae22621d1e7f2949b58463926cc60b25b01c"
STOCK_SIZE = 110984

# (file offset, stock bytes, patched bytes). The image loads at 0x20004800, so
# the addresses in the comments are file offset + 0x20004800.
PATCHES = (
    # #MOVE# handler, 0x200067ec: the byte (already in r1) goes into the display
    # message's second word instead of the "#MOVE#: %c" log line.
    #   str.w r1, [sp, #168]
    #   nop
    (0x1FEC, "a0a011f066fa", "cdf8a81000bf"),
    # Display routine, 0x2000891c, and the "displayText: %s" log string after it
    # (freed below). It reads the byte from its caller's message. A digit
    # refreshes only the area the upload loaded, which the block writer keeps in
    # S (0x20006a70); the panel is loaded turned 180 degrees, so that area is
    # (W - w - x, H - h - y, w, h) on the panel.
    #   push    {r0-r4, lr}
    #   ldr     r4, [sp, #28]      ; byte from the #MOVE# message
    #   ldr     r3, =S
    #   ldrd    r0, r1, [r3]       ; x | y << 16, w | h << 16
    #   ldr     r2, =panel_size
    #   ldr     r2, [r2]           ; W | H << 16
    #   cmp     r4, #'d'
    #   itt     eq
    #   moveq   r0, #0             ; "d": the whole panel, as stock
    #   moveq   r1, r2
    #   uqsub16 r2, r2, r1         ; W - w | H - h
    #   uqsub16 r0, r2, r0         ; W - w - x | H - h - y
    #   strd    r0, r1, [sp]       ; x, y, w, h
    #   subs.w  r0, r4, #'0'
    #   cmp     r0, #10
    #   it      hs
    #   movhs   r0, #2             ; not a digit: GC16, as stock
    #   str     r0, [sp, #8]       ; mode
    #   ldr     r0, =ite_spi
    #   bl      0x2001bd98         ; as stock
    #   bl      0x20009844         ; as stock
    #   cmp     r4, #'d'
    #   it      eq
    #   bleq    0x2000827e         ; white FILL_RECT, only for "d"
    #   mov     r0, sp
    #   bl      0x200099ec         ; DPY_AREA (0x0034)
    #   pop     {r0-r4, pc}
    (
        0x411C,
        "1fb5994801686c462160416861600089208196490888adf804004888adf806"
        "00904813f02bfa00f07ffffff79afc684601f04ef800901fbd646973706c61"
        "79546578743a20257300",
        "1fb5079c984bd3e90001984a1268642c04bf00201146d2fa51f2d2fa50f0cd"
        "e90001b4f130000a2828bf022002908d4813f024fa00f078ff642c08bffff7"
        "91fc684601f045f81fbd",
    ),
    # displayText, 0x20008732: its log line, the only user of that string, goes.
    #   nop.w
    (0x3F32, "0ff0c4fa", "aff30080"),
    # Literal read at 0x20008920: the stock area template, unused since the
    # display routine above replaced its reader, becomes S.
    (0x4384, "46f00120", "706a0020"),
    # S, 0x20006a70: the "#MOVE#: %c" log string, unused since the patch above.
    # It starts as the whole panel: x, y, w, h = 0, 0, 1872, 1404.
    (0x2270, "234d4f5645233a20", "0000000050077c05"),
    # #file# handler, 0x2000685c, after it receives the name into sl. The name goes
    # into the "fileName=%s" string, which only the log line it replaces used.
    #   adr   r0, 0x20006a9c
    #   ldm.w sl, {r2, r3}
    #   stm   r0!, {r2, r3}
    #   nop
    #   nop
    (0x205C, "6d448fa051462c7411f02bfa", "8fa09ae80c000cc000bf00bf"),
    # Block writer, 0x200085f0, for the block at offset 0: the LD_IMG_AREA area.
    # r1 points at the name (the literal below); stock copied a zero template.
    # The display task runs it, from the same queue as the #MOVE# message, so
    # the area it keeps in S is the one this upload's refresh reads. A whole
    # panel load also puts bytes 2 and 3 of its name into the upload reply (below).
    #   ldmia  r1!, {r2, r3}       ; x | y << 16, w | h << 16; r1 = name + 8
    #   tst.w  r2, #0xf800         ; x < 2048: a rectangle
    #   beq    1f
    #   ldr    r0, =panel_size
    #   ldr    r3, [r0]            ; otherwise the whole panel, as stock
    #   lsrs   r2, r2, #16
    #   strh.w r2, [r1, #264]      ; the reply's mark, 0x20006bac
    #   movs   r2, #0
    # 1: add   r0, sp, #0x14
    #   stm    r0!, {r2, r3}
    #   strd   r2, r3, [r1, #-52]  ; S
    #   ldr    r1, =0x20008704     ; as stock at 0x20008608; the stock store of
    #                              ; the panel height after it is gone
    (
        0x3DF0,
        "0a6805a802604f6847600b890381c64803884288adf818303e49adf81a20",
        "0cc912f4784f05d0c7480368120ca1f80821002205a80cc041e90d233d49",
    ),
    # Literal read at 0x200085ea: the area template 0x2001f050 becomes the name.
    (0x3F00, "50f00120", "9c6a0020"),
    # Display task, 0x2000ae78. Stock cuts the IT8951 supply after each message
    # unless an upload is in progress, so between uploads the picture in its
    # memory fades and a later rectangle shows the rest of the panel gray. After
    # a #MOVE# refresh the supply now stays on. r7 says whether it is on: 0 off,
    # 1 upload in progress (stock), 2 on after a refresh.
    # Message 14, an upload cut short: power off, not the #MOVE# tail.
    #   b     0x2000b054
    (0x66F0, "9ce0", "b0e0"),
    # Before waiting, the task clears its busy bit (bit 0, r0 = 0); once every
    # task is idle the MCU may enter deep sleep, which parks GPIO22 with a weak
    # pull-down. r1 says
    # set (1) or clear (0); it is now r7 >> 1, so the bit stays set while r7 is 2.
    #   lsrs  r1, r7, #1
    (0x67AC, "0146", "7908"),
    # Before each message, power on only when r7 is 0.
    #   cmp   r7, #0
    #   bne   0x2000afd0
    (0x67C6, "012f02d0", "002f02d1"),
    # After the #MOVE# refresh, which ends with the panel power (0x38) off.
    #   movs  r7, #2
    #   b     0x2000afaa           ; wait for the next message
    (0x682C, "002711e0", "0227bce7"),
    # End of the power-off tail, which runs as stock (skipped while r7 is 1):
    # then clear r7.
    #   b     0x2000ae90           ; movs r7, #0; b 0x2000afaa
    (0x685A, "a6e7", "19e7"),
    # TransferTask, 0x20006b7e, right after sl_Accept. Every command read
    # (0x20005a50) and the #file# data loop check the flag 0x20038ea5 and give up
    # while it is 0. Stock sets it only on the hotspot (wifiCfg.mode 0), so after
    # a restart on the home network every connection was closed at once. The flag
    # is now set in either mode; AP_TIMER_UPDATE is still sent only on the hotspot.
    #   movs   r0, #1
    #   strb.w r0, [r8]            ; 0x20038ea5 = 1
    #   ldr    r0, [r6]            ; wifiCfg.mode
    #   cbnz   r0, 0x20006b98
    #   movs   r5, #32
    (0x237E, "306850b90120202588f80000", "012088f80000306838b92025"),
    # The reply to an upload, "#end1#" at 0x20006ba8, starts as "#end0#": until
    # a whole picture has been loaded since the frame started, the display
    # controller's memory holds nothing of the panel's picture. The first block of
    # a whole picture replaces the last two bytes, the mark, with two bytes of its
    # name: PixerTool picks them at random, the app's "imagebin" gives "ag".
    # PixerTool forgets its copy of the panel before every upload, so after one cut
    # short its next update sends the whole picture anyway.
    # The app reads the reply's 6 bytes without looking at them.
    (0x23AC, "31", "30"),
    # The end of every upload, 0x200068ea, finished or cut short: add 2 to the
    # mark's second byte, then send the string from where it is, not from a copy.
    # A computer whose last reply had another mark then sees that someone else
    # uploaded in between. The byte is odd from the start and PixerTool picks odd
    # ones, as "g" is, so it never becomes 0, which would end the string.
    #   adr    r5, 0x20006ba8
    #   ldrb   r0, [r5, #5]
    #   adds   r0, #2
    #   strb   r0, [r5, #5]
    #   b      0x200067c4          ; send the string at r5, as stock
    #   nop
    (0x20EA, "04adaea1284610f006fe66e7", "afa568790230687167e700bf"),
    # Restart, 0x20011bb4: hibernate, then boot by timer. Stock sleeps 330 ticks
    # (10 ms) of the 32768 Hz clock. "reset" now takes a number of seconds from the
    # 9th byte of the command ("resetin 600"), and sleeps that plus one second.
    # The command buffer is zeroed before each read, so plain "reset" reads 0.
    # 131070 seconds is the most that fits. Nothing here returns.
    #   bl     0x20018774          ; atoi
    #   adds   r0, #1              ; 0x20011bb8
    #   lsls   r0, r0, #15
    #   movs   r1, #0
    #   bl     0x20014f8c          ; wake after r1:r0 ticks
    #   movs   r0, #1
    #   bl     0x20018b4c          ; wake by timer
    #   bl     0x2001c13c          ; hibernate
    (
        0xD3B4,
        "08b54ff4a570002103f0e6f9012006f0c3ff0af0b9fa08bd",
        "06f0defd0130c003002103f0e5f9012006f0c2ff0af0b8fa",
    ),
    # The reset command, 0x20004fd2.
    #   add    r0, sp, #32         ; the command + 8
    #   bl     0x20011bb4
    (0x7D2, "0cf0effdfee7", "08a80cf0eefd"),
    # A Wi-Fi drop that restarts the frame, 0x200061b2: no number to read.
    #   movs   r0, #0
    #   bl     0x20011bb8
    (0x19B2, "0bf0fffcfee7", "00200bf000fd"),
    # sendFile, 0x20004c34, after atoi of the size. Stock opened the file and,
    # once that many bytes were written, made it the slot to boot, whatever the
    # size. A path or size that TCP split reads as a small size: "/sys/mcuimg"
    # then "3.bin" reads as 3, and "110984" cut short as at most 11098. A size
    # under 16 KiB now takes sendFile's error exit, as a failed recv does,
    # before the file is opened. The app's other files still pass: ble_new.bin
    # is 25293 bytes and ite_new.bin 547328; its 4-byte ota_info.bin goes only
    # to an MCU version below 1700000, and this one reads as 1702061. The log
    # line "file %s (%d, max %d)" that stood here is dropped for room.
    #   cmp.w  r7, #0x4000
    #   bge    0x20004c40          ; as stock
    #   mov.w  r4, #-1
    #   b      0x20004e44          ; logs "[ERROR] sendFile - sl_Recv: -1", returns -1
    (0x434, "17a923469ba03a4613f03ff8", "b7f5804f02da4ff0ff3401e1"),
    # Turn-off timer task, 0x2000b706. The task starts a 300 s timer at boot
    # (0x2000b53a) and powers the frame off (message 6 to the power task, then
    # "poff" to the BLE chip) when it expires. Only hotspot events and #UPDT#'s
    # connection ever stop it, so a frame that booted on the home network went off
    # 5 minutes later. It now powers off on expiry only on the hotspot (mode 0).
    # The two cases that only log, GPIO (2, sent at 0x2000b67a) and
    # STA_CONNECTED (22, sent at 0x20006152), now log "invalid msg".
    #   ldrb.w r0, [sp]            ; message type
    #   cmp    r0, #32
    #   beq    0x2000b6d4          ; AP_TIMER_UPDATE, as stock
    #   cmp    r0, #1
    #   bne    0x2000b6d0          ; "invalid msg"
    #   ldr    r0, =0x20038a38     ; the literal below
    #   ldr    r0, [r0]            ; wifiCfg.mode
    #   cmp    r0, #0
    #   bne    0x2000b6ea          ; home network: stay on
    #   mov    r0, sp
    #   strb   r4, [r0]            ; message 6: power off, as stock
    #   bl     0x20008dc2
    #   b      0x2000b6ea
    #   nop
    #   nop
    (
        0x6F06,
        "9df80000401e06d0401ee8d01438e4d00a38dcd0d9e78df800406846fdf74efbe0e7",
        "9df800002028e2d00128ded15a4800680028e7d168460470fdf750fbe2e700bf00bf",
    ),
    # 0x2000b87c: "STA_" of the STA_CONNECTED log string, unused since the patch
    # above, holds the address of wifiCfg.mode.
    (0x707C, "5354415f", "388a0320"),
    # #file# data loop, 0x20006886: the "sl_Recv %d/%d" log after each 1024-byte
    # block goes. The UART has 115200 baud and its driver polls, so it held up
    # the receiving task. While all four block buffers are in use, the loop now
    # looks again after 1 ms, not 10.
    #   nop
    #   nop
    (0x2086, "11f01afa", "00bf00bf"),
    #   movs   r0, #1              ; 0x2000689a
    (0x209A, "0a20", "0120"),
    # On getting an address, 0x20006136: the Wi-Fi chip stays awake (3, as stock
    # sets while it connects), where stock went back to saving power. A connection
    # after a second of silence took 20 to 120 ms; now it takes 2 to 8.
    #   movs   r1, #3
    (0x1936, "2946", "0321"),
    # Block writer, 0x2000864c: a picture's block goes to the display controller
    # through the loop below. The shared SPI routine (0x200123f8) keeps its variables
    # in memory and takes twice the instructions. It stays as it is for the other
    # callers: the icon loader sends 3200 bytes without looking at the controller's
    # ready pin, which the block writer does before each block.
    #   bl     0x200097fa
    (0x3E4C, "0cf026fd", "01f0d5f8"),
    # 0x200097fa, over the helper that starts a read of the controller's memory and
    # the start of that read, 0x20009822, which nothing calls and no longer works.
    # Every task here has the same priority, so none runs until the one before it
    # waits. This loop kept the processor for a whole block while the next one lay
    # in the Wi-Fi chip; now it lets the receive task in every 32 words:
    #   push   {r4, r5, r6, lr}    ; r0 SPI base, r1 block, r3 its bytes
    #   add.w  r4, r0, #0x12c
    #   mov    r5, r1
    #   lsrs   r6, r3, #1
    #   ldrh.w r2, [r5], #2        ; 0x20009804: the next two bytes
    #   ldr    r0, [r4, #4]        ; until the sender is empty
    #   lsls   r0, r0, #30
    #   bpl    0x20009808
    #   str    r2, [r4, #12]
    #   ldr    r0, [r4, #4]        ; until they are out
    #   lsls   r0, r0, #31
    #   beq    0x20009810
    #   ldr    r0, [r4, #16]
    #   subs   r6, r6, #1
    #   lsls   r0, r6, #27         ; 32 words sent?
    #   bne    0x20009804
    #   bl     0x200131a8          ; Task_yield
    #   cmp    r6, #0
    #   bne    0x20009804
    #   pop    {r4, r5, r6, pc}
    (
        0x4FFA,
        "0eb5adf80000000cadf804100422adf80200080cadf80600"
        "69461220fff7f9fd0ebd1320fff7b5bd38b515460c46",
        "70b500f596740d465e0835f8022b60688007fcd5e2606068"
        "c007fcd02069761ef006f2d109f0c3fc002eeed170bd",
    ),
)

# The version string the mcuVersion command answers, at 0x2001ef4c: the boot
# code's data table (LZSS-packed at 0x2001f3c0) points the reply at it. install()
# writes the slot into the patched image's copy, so the frame reports the slot of
# the image it is running, even after the bootloader falls back to the other slot.
# The app reads the middle field (170206-1) to decide on updates; it is kept.
VERSION_OFFSET = 0x1A74C
STOCK_VERSION = "GBT_170206-1_7.8A"
PATCHED_VERSION = "GBT_170206-1_PXV{slot}"
# The letter before the slot: T for images that only name their slot (2026-12-18
# I and J), U from the one whose sendFile refuses a size under 16 KiB, V from the
# one that marks each upload and sleeps on "resetin".
RUNNING_VERSION = re.compile(r"GBT_170206-1_PX([TUV])([23])")

# sendFile makes the slot it wrote the one the bootloader starts. Stock firmware
# cannot say which slot it runs: its mcuImage query is unreachable, because the
# "mcu" prefix check for mcuVersion answers first. An image this tool installed
# names its slot in mcuVersion; otherwise the caller must name the slot that is
# not running: the one not written last, or 3 if only the app has written it.
SLOTS = (2, 3)
# The MCU reads the path and the size with two separate recv(..., 64) calls. If
# they arrive in one segment, it writes a file named "/sys/mcuimg2.bin110984" and
# then boots the slot whose name matched the first 11 characters: a slot it never
# wrote. A pause after the path makes that unlikely. Padding the path with NULs
# to 64 bytes rules it out, but a path split in two would leave the size read as
# 0, which only an image that refuses_short_size() turns away; so padding is used
# only when the frame runs one.
PATH_GAP = 1.0
PATH_FIELD = 64
WRITE_TIMEOUT = 60.0
MIN_BATTERY = 30


def check_stock(image: bytes) -> None:
    digest = hashlib.sha256(image).hexdigest()
    if digest != STOCK_SHA256:
        raise pixer.PixerError(
            f"not the stock MCU image (sha256 {digest}); expected {STOCK_SHA256}"
        )


def patch(image: bytes, slot: int) -> bytes:
    """Return the patched image for slot. Refuses anything but the stock image."""
    if not (isinstance(slot, int) and not isinstance(slot, bool) and slot in SLOTS):
        raise ValueError(f"slot must be one of {', '.join(map(str, SLOTS))}")
    check_stock(image)
    version = PATCHED_VERSION.format(slot=slot).encode("ascii")
    patched = bytearray(image)
    for offset, stock, new in (
        *PATCHES,
        (VERSION_OFFSET, STOCK_VERSION.encode("ascii").hex(), version.hex()),
    ):
        stock, new = bytes.fromhex(stock), bytes.fromhex(new)
        assert len(stock) == len(new) and image[offset : offset + len(stock)] == stock
        patched[offset : offset + len(new)] = new
    return bytes(patched)


def running_slot(mcu_version: str) -> Optional[int]:
    """The slot an image from patch() reports it runs from; None for any other image."""
    match = RUNNING_VERSION.fullmatch(mcu_version)
    return int(match.group(2)) if match else None


def refuses_short_size(mcu_version: str) -> bool:
    """Whether the running image's sendFile refuses a size under 16 KiB, so a padded path is safe."""
    match = RUNNING_VERSION.fullmatch(mcu_version)
    return bool(match) and match.group(1) >= "U"


def choose_slot(mcu_version: str, slot: Optional[int]) -> int:
    """The slot to write: slot if given, else the one the frame is not running.

    Refuses the slot the frame reports it runs.
    """
    running = running_slot(mcu_version)
    if slot is None:
        if running is None:
            raise pixer.PixerError(
                f"the frame runs {mcu_version!r}, which does not say its slot: name the slot "
                "it is not running with --slot (3 if this tool has never written to it)"
            )
        return next(other for other in SLOTS if other != running)
    if slot == running:
        raise pixer.PixerError(f"the frame runs slot {slot}; write the other one")
    return slot


def expect(sock: socket.socket, command: bytes, wanted: str, timeout: float) -> None:
    reply = pixer.query(sock, command, timeout)
    if reply != wanted:
        raise pixer.PixerError(f"Pixer answered {reply!r} to {command!r}; expected {wanted!r}")


def install(
    image: bytes, path: str, host: str, port: int, timeout: float = pixer.PROBE_TIMEOUT, pad_path: bool = False
) -> None:
    """Write image to the MCU slot path, as the app's sendFile does, then restart the frame.

    pad_path sends the path as a 64-byte field instead of pausing after it: only
    for a running image that refuses_short_size().
    """
    with pixer.connect_to_pixer(host, port, timeout) as sock:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        expect(sock, b"#TEST#", pixer.STATUS_GREETING, timeout)
        expect(sock, b"sendFile", "filepath", timeout)
        try:
            sock.sendall(path.encode("ascii").ljust(PATH_FIELD, b"\0") if pad_path else path.encode("ascii"))
        except OSError as exc:
            raise pixer.PixerError(f"failed to send firmware path {path}: {exc}") from exc
        if not pad_path:
            time.sleep(PATH_GAP)
        expect(sock, str(len(image)).encode("ascii"), "Start", timeout)
        sock.settimeout(WRITE_TIMEOUT)
        try:
            sock.sendall(image)
        except socket.timeout as exc:
            raise pixer.PixerError(f"timed out sending firmware data to {path}") from exc
        except OSError as exc:
            raise pixer.PixerError(f"connection failed while sending firmware data to {path}: {exc}") from exc
        try:
            reply = pixer.read_reply(sock, WRITE_TIMEOUT)
        except socket.timeout as exc:
            raise pixer.PixerError(f"Pixer did not confirm writing {path}") from exc
        except OSError as exc:
            raise pixer.PixerError(f"connection failed while confirming {path}: {exc}") from exc
        if pixer.printable(reply) != "OK!":
            raise pixer.PixerError(f"Pixer answered {pixer.printable(reply)!r} after writing {path}")
        try:
            sock.settimeout(timeout)
            sock.sendall(b"reset")
        except OSError as exc:
            raise pixer.PixerError(f"wrote {path}, but failed to send reset: {exc}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("stock", type=Path, help="stock pixer.bin from the Pixer! app")
    parser.add_argument("--output", type=Path, help="write the patched image here")
    parser.add_argument("--install", action="store_true", help="install the patched image on the frame")
    parser.add_argument("--restore", action="store_true", help="install the stock image on the frame")
    parser.add_argument(
        "--slot",
        type=int,
        choices=SLOTS,
        help="MCU slot to write: the one the frame is not running; "
        "found by itself when the frame runs an image this tool installed",
    )
    parser.add_argument("--host", default=pixer.DEFAULT_HOST)
    parser.add_argument("--port", type=pixer.tcp_port, default=pixer.DEFAULT_PORT)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.install and args.restore:
            raise pixer.PixerError("choose --install or --restore, not both")
        if args.output and args.slot is None:
            raise pixer.PixerError("--output needs --slot: the image names the slot it is written to")
        stock = args.stock.read_bytes()
        check_stock(stock)
        if args.output:
            patched = patch(stock, args.slot)
            args.output.write_bytes(patched)
            print(f"Wrote {args.output} (sha256 {hashlib.sha256(patched).hexdigest()})")
        if not (args.install or args.restore):
            return 0
        with pixer.frame_lock(args.host, args.port, pixer.LOCK_WAIT):
            status = pixer.read_status(args.host, args.port)
            battery = int(status["Battery"].removesuffix("%"))
            if battery < MIN_BATTERY:
                raise pixer.PixerError(f"battery is {battery}%; charge the frame to {MIN_BATTERY}% first")
            slot = choose_slot(status["MCU firmware"], args.slot)
            image = stock if args.restore else patch(stock, slot)
            path = f"/sys/mcuimg{slot}.bin"
            pixer.SHOWN_PATH.unlink(missing_ok=True)
            install(image, path, args.host, args.port, pad_path=refuses_short_size(status["MCU firmware"]))
        if args.restore:
            other = next(s for s in SLOTS if s != slot)
            print(f"Wrote stock {path}; the frame is restarting into it. Next time, use --slot {other}.")
        else:
            print(f"Wrote {path}; the frame is restarting into it and will report {PATCHED_VERSION.format(slot=slot)}.")
        return 0
    except (OSError, ValueError, pixer.PixerError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
