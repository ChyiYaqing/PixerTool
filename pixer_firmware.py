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
PROTOCOL.md has the analysis.
"""

from __future__ import annotations

import argparse
import hashlib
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
    # the area it keeps in S is the one this upload's refresh reads.
    #   ldrd  r2, r3, [r1]         ; x | y << 16, w | h << 16
    #   tst.w r2, #0xf800          ; x < 2048: a rectangle
    #   beq   1f
    #   ldr   r0, =panel_size
    #   ldr   r3, [r0]             ; otherwise the whole panel, as stock
    #   movs  r2, #0
    # 1: add  r0, sp, #0x14
    #   stm   r0!, {r2, r3}
    #   strd  r2, r3, [r1, #-44]   ; S
    (
        0x3DF0,
        "0a6805a802604f6847600b890381c64803884288adf81830",
        "d1e9002312f4784f02d0c7480368002205a80cc041e90b23",
    ),
    # 0x2000860a: stock stored the panel height into the area here.
    #   nop.w
    (0x3E0A, "adf81a20", "aff30080"),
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
)

# sendFile makes the slot it wrote the one the bootloader starts. The frame cannot
# say which slot it runs: its mcuImage query is unreachable, because the "mcu"
# prefix check for mcuVersion answers first. So the app always writes mcuimg2,
# and the caller must name the slot that is not running: the one not written last.
# That is 3 if this tool has never written to the frame or the app updated it last.
SLOTS = (2, 3)
# The MCU reads the path and the size with two separate recv() calls. If they
# arrive in one segment, it writes a file named "/sys/mcuimg2.bin110984" and then
# boots the slot whose name matched the first 11 characters: a slot it never wrote.
PATH_GAP = 1.0
WRITE_TIMEOUT = 60.0
MIN_BATTERY = 30


def check_stock(image: bytes) -> None:
    digest = hashlib.sha256(image).hexdigest()
    if digest != STOCK_SHA256:
        raise pixer.PixerError(
            f"not the stock MCU image (sha256 {digest}); expected {STOCK_SHA256}"
        )


def patch(image: bytes) -> bytes:
    """Return the patched image. Refuses anything but the stock image."""
    check_stock(image)
    patched = bytearray(image)
    for offset, stock, new in PATCHES:
        stock, new = bytes.fromhex(stock), bytes.fromhex(new)
        assert len(stock) == len(new) and image[offset : offset + len(stock)] == stock
        patched[offset : offset + len(new)] = new
    return bytes(patched)


def expect(sock: socket.socket, command: bytes, wanted: str, timeout: float) -> None:
    reply = pixer.query(sock, command, timeout)
    if reply != wanted:
        raise pixer.PixerError(f"Pixer answered {reply!r} to {command!r}; expected {wanted!r}")


def install(image: bytes, path: str, host: str, port: int, timeout: float = pixer.PROBE_TIMEOUT) -> None:
    """Write image to the MCU slot path, as the app's sendFile does, then restart the frame."""
    with pixer.connect_to_pixer(host, port, timeout) as sock:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        expect(sock, b"#TEST#", pixer.STATUS_GREETING, timeout)
        expect(sock, b"sendFile", "filepath", timeout)
        try:
            sock.sendall(path.encode("ascii"))
        except OSError as exc:
            raise pixer.PixerError(f"failed to send firmware path {path}: {exc}") from exc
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
        help="MCU slot to write with --install or --restore: the one the frame is not running",
    )
    parser.add_argument("--host", default=pixer.DEFAULT_HOST)
    parser.add_argument("--port", type=pixer.tcp_port, default=pixer.DEFAULT_PORT)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.install and args.restore:
            raise pixer.PixerError("choose --install or --restore, not both")
        if (args.install or args.restore) and args.slot is None:
            raise pixer.PixerError(
                "--slot is required: name the slot the frame is not running "
                "(3 if this tool has never written to it)"
            )
        stock = args.stock.read_bytes()
        patched = patch(stock)
        if args.output:
            args.output.write_bytes(patched)
            print(f"Wrote {args.output} (sha256 {hashlib.sha256(patched).hexdigest()})")
        if not (args.install or args.restore):
            return 0
        image = stock if args.restore else patched
        path = f"/sys/mcuimg{args.slot}.bin"
        with pixer.frame_lock(args.host, args.port, pixer.LOCK_WAIT):
            battery = pixer.read_battery(args.host, args.port)
            if battery < MIN_BATTERY:
                raise pixer.PixerError(f"battery is {battery}%; charge the frame to {MIN_BATTERY}% first")
            pixer.SHOWN_PATH.unlink(missing_ok=True)
            install(image, path, args.host, args.port)
        other = next(slot for slot in SLOTS if slot != args.slot)
        after_app = "" if other == 3 else ", or --slot 3 if the Pixer! app updates the firmware first"
        print(f"Wrote {path}; the frame is restarting into it. Next time, use --slot {other}{after_app}.")
        return 0
    except (OSError, ValueError, pixer.PixerError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
