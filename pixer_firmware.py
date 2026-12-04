#!/usr/bin/env python3
"""Patch the Pixer MCU firmware so #MOVE# picks the refresh waveform, and install it.

Stock firmware ignores the byte after #MOVE#: every upload first fills the
panel white, then redraws it with waveform mode 2 (GC16), which flashes.
The patched firmware keeps that for "d", the byte the app and PixerTool send.
A digit 0-9 skips the white fill and redraws with that waveform mode instead.
Any other byte redraws with mode 2 and no fill. PROTOCOL.md has the analysis.
"""

from __future__ import annotations

import argparse
import hashlib
import socket
import sys
import time
from pathlib import Path

import pixer_upload as pixer


# pixer.bin from Pixer! 3.06.2 (res/raw/pixer.bin), MCU firmware GBT_170206-1_7.8A.
STOCK_SHA256 = "cd4d8bd6d084243cd9280e80f0a5ae22621d1e7f2949b58463926cc60b25b01c"
STOCK_SIZE = 110984

# (file offset, stock bytes, patched bytes). Addresses in the comments are file
# offset + 0x20004000. The image loads at 0x20004800, but the only
# address-dependent instructions, branches and literal loads, are PC-relative.
PATCHES = (
    # #MOVE# handler, 0x20005fec: the byte (already in r1) goes into the display
    # message's second word instead of the "#MOVE#: %c" log line.
    #   str.w r1, [sp, #168]
    #   nop
    (0x1FEC, "a0a011f066fa", "cdf8a81000bf"),
    # Display routine, 0x2000811c. It reads the byte from its caller's message.
    #   push  {r0-r4, lr}
    #   ldr   r4, [sp, #28]        ; byte from the #MOVE# message
    #   movs  r0, #0
    #   str   r0, [sp]             ; x = y = 0
    #   ldr   r1, =panel_size
    #   ldr   r0, [r1]
    #   str   r0, [sp, #4]         ; w, h
    #   mov   r0, r4
    #   subs  r0, #'0'
    #   cmp   r0, #10
    #   it    hs
    #   movhs r0, #2               ; not a digit: GC16, as stock
    #   str   r0, [sp, #8]         ; mode
    #   ldr   r0, =ite_spi
    #   bl    0x2001b598           ; as stock
    #   bl    0x20009044           ; as stock
    #   cmp   r4, #'d'
    #   it    eq
    #   bleq  0x20007a7e           ; white FILL_RECT, only for "d"
    #   mov   r0, sp
    #   bl    0x200091ec           ; DPY_AREA (0x0034)
    #   pop   {r0-r4, pc}
    #   nop
    #   nop
    (
        0x411C,
        "1fb5994801686c462160416861600089208196490888adf804004888adf806"
        "00904813f02bfa00f07ffffff79afc684601f04ef800901fbd",
        "1fb5079c00200090984908680190204630380a2828bf02200290924813f02e"
        "fa00f082ff642c08bffff79bfc684601f04ff81fbd00bf00bf",
    ),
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
        sock.sendall(path.encode("ascii"))
        time.sleep(PATH_GAP)
        expect(sock, str(len(image)).encode("ascii"), "Start", timeout)
        sock.sendall(image)
        try:
            reply = pixer.read_reply(sock, WRITE_TIMEOUT)
        except socket.timeout as exc:
            raise pixer.PixerError(f"Pixer did not confirm writing {path}") from exc
        if pixer.printable(reply) != "OK!":
            raise pixer.PixerError(f"Pixer answered {pixer.printable(reply)!r} after writing {path}")
        sock.sendall(b"reset")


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


def main(argv: list[str] | None = None) -> int:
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
            install(image, path, args.host, args.port)
        other = next(slot for slot in SLOTS if slot != args.slot)
        print(
            f"Wrote {path}; the frame is restarting into it. Next time, use --slot {other}, "
            "or --slot 3 if the Pixer! app updates the firmware first."
        )
        return 0
    except (OSError, pixer.PixerError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
