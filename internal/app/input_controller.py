"""Interactive terminal key listener feeding events into AppController.

Supports raw single-key input when attached to a POSIX TTY (restoring terminal
settings cleanly on exit) and graceful line-based input when reading from pipes.
"""

from __future__ import annotations

import os
import select
import sys
import threading
from typing import IO, Optional, Tuple, Union

try:
    import termios
    import tty
except ImportError:  # pragma: no cover - non-POSIX platforms
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

from .state_machine import AppController, KeyEvent

__all__ = [
    "TerminalKeyReader",
    "dispatch_key_sequence",
    "parse_key_sequence",
]

ParsedAction = Union[KeyEvent, Tuple[str, int]]


def parse_key_sequence(seq: str, page_count: int = 3) -> Optional[ParsedAction]:
    """Map a terminal key or ANSI escape sequence to a KeyEvent or page jump.

    Supported bindings:
    - ``n``, ``l``, ``Space``, Right Arrow (``\\x1b[C``) -> ``KeyEvent.NEXT_PAGE``
    - ``p``, ``h``, Left Arrow (``\\x1b[D``) -> ``KeyEvent.PREV_PAGE``
    - ``r`` -> ``KeyEvent.REFRESH_FULL``
    - ``s`` -> ``KeyEvent.SYNC_NOW``
    - ``1``..``9`` -> ``("goto", index)`` when within ``page_count``
    - ``q``, Ctrl-C (``\\x03``) -> ``KeyEvent.QUIT``
    """
    if not seq:
        return None
    if seq in ("\x1b[C", "\x1bOC"):
        return KeyEvent.NEXT_PAGE
    if seq in ("\x1b[D", "\x1bOD"):
        return KeyEvent.PREV_PAGE
    if seq == "\x03":
        return KeyEvent.QUIT

    token = seq.strip().lower() if seq != " " else " "
    if token in ("n", "l", " ", "next"):
        return KeyEvent.NEXT_PAGE
    if token in ("p", "h", "prev"):
        return KeyEvent.PREV_PAGE
    if token in ("r", "refresh"):
        return KeyEvent.REFRESH_FULL
    if token in ("s", "sync"):
        return KeyEvent.SYNC_NOW
    if token in ("q", "quit", "exit"):
        return KeyEvent.QUIT
    if len(token) == 1 and "1" <= token <= "9":
        idx = int(token) - 1
        if 0 <= idx < page_count:
            return ("goto", idx)
    return None


def dispatch_key_sequence(controller: AppController, seq: str) -> bool:
    """Parse ``seq`` and enqueue the matching action onto ``controller``.

    Returns ``True`` when a recognized action was enqueued, ``False`` otherwise.
    """
    action = parse_key_sequence(seq, page_count=len(controller.pages))
    if action is None:
        return False
    if isinstance(action, KeyEvent):
        controller.post_key(action)
        return True
    kind, index = action
    if kind == "goto":
        controller.post_goto_page(index)
        return True
    return False


class TerminalKeyReader:
    """Background stdin key listener for interactive ``--live`` sessions."""

    def __init__(
        self,
        controller: AppController,
        stream: Optional[IO[str]] = None,
        *,
        poll_interval: float = 0.1,
    ) -> None:
        self._controller = controller
        self._stream = stream if stream is not None else sys.stdin
        self._poll_interval = max(0.01, float(poll_interval))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        thread = threading.Thread(
            target=self._run,
            name="pixer-terminal-keys",
            daemon=True,
        )
        self._thread = thread
        thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.2, self._poll_interval * 3))

    def _is_posix_tty(self) -> bool:
        if termios is None or tty is None:
            return False
        try:
            return bool(self._stream.isatty()) and self._stream.fileno() >= 0
        except (AttributeError, OSError, ValueError):
            return False

    def _run(self) -> None:
        if self._is_posix_tty():
            self._run_raw_tty()
        else:
            self._run_stream_lines()

    def _run_raw_tty(self) -> None:
        fd = self._stream.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            while not self._stop_event.is_set():
                ready, _, _ = select.select([fd], [], [], self._poll_interval)
                if not ready:
                    continue
                chunk = os.read(fd, 1)
                if not chunk:
                    break
                seq = chunk.decode("utf-8", errors="ignore")
                if seq == "\x1b":
                    more, _, _ = select.select([fd], [], [], 0.02)
                    if more:
                        seq += os.read(fd, 2).decode("utf-8", errors="ignore")
                dispatch_key_sequence(self._controller, seq)
                if seq in ("q", "Q", "\x03"):
                    break
        except OSError:
            return
        finally:
            try:
                termios.tcsetattr(fd, termios.TCSADRAIN, saved)
            except OSError:
                pass

    def _run_stream_lines(self) -> None:
        try:
            fd = self._stream.fileno()
        except (AttributeError, OSError, ValueError):
            fd = -1

        while not self._stop_event.is_set():
            if fd >= 0:
                try:
                    ready, _, _ = select.select([fd], [], [], self._poll_interval)
                except (OSError, ValueError):
                    break
                if not ready:
                    continue
            line = self._stream.readline()
            if not line:
                break
            seq = line.rstrip("\r\n")
            if not seq:
                continue
            dispatch_key_sequence(self._controller, seq)
            if seq.strip().lower() in ("q", "quit", "exit"):
                break
