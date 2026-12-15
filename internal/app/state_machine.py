"""Thread-safe application state machine, key-event router, and event loop.

Coordinates ``DisplayRenderer`` (via dependency injection), switchable e-ink
``Page`` instances, and ``DataSyncService`` without touching hardware sockets
or UI drawing primitives directly.
"""

from __future__ import annotations

import math
import queue
import threading
import time
from enum import Enum
from typing import Any, Callable, Optional, Sequence, TYPE_CHECKING

from pixer.hal import DisplayRenderer, FlushResult, PixerError

if TYPE_CHECKING:
    from internal.data import AppState, DataSyncService
    from internal.ui.pages import Page

__all__ = [
    "AppController",
    "KeyEvent",
]

_EVENT_KEY = "key"
_EVENT_DATA = "data"
_EVENT_GOTO = "goto"
_EVENT_CITY = "city"
_EVENT_WAKE = "wake"


class KeyEvent(Enum):
    """Logical navigation and refresh key events."""

    NEXT_PAGE = "next_page"
    PREV_PAGE = "prev_page"
    REFRESH_FULL = "refresh_full"
    SYNC_NOW = "sync_now"
    QUIT = "quit"


class AppController:
    """Thread-safe e-ink application controller and refresh policy state machine.

    Owns page navigation, partial-refresh rollover counting per page (clearing
    e-ink ghosting via ``FlushFull`` once ``page.spec.full_refresh_every``
    consecutive partial updates have occurred), and an event queue that
    decouples concurrent key presses and async data updates from rendering.
    """

    def __init__(
        self,
        renderer: DisplayRenderer,
        pages: Sequence[Page],
        data_sync: DataSyncService,
        *,
        full_refresh_after: Optional[float] = None,
        page_interval: float = 0.0,
        resilient_flushes: bool = False,
        on_flush_error: Optional[Callable[[Exception], None]] = None,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        if not pages:
            raise ValueError("pages must contain at least one Page")
        if full_refresh_after is not None and full_refresh_after <= 0:
            raise ValueError("full_refresh_after must be positive or None")
        if not math.isfinite(page_interval) or page_interval < 0:
            raise ValueError("page_interval must be finite and non-negative")

        self._renderer: DisplayRenderer = renderer
        self._pages: tuple[Page, ...] = tuple(pages)
        self._data_sync: DataSyncService = data_sync
        self._full_refresh_after: Optional[float] = full_refresh_after
        self._page_interval = page_interval if len(pages) > 1 else 0.0
        self._next_page_at: Optional[float] = None
        self._resilient_flushes: bool = resilient_flushes
        self._on_flush_error: Optional[Callable[[Exception], None]] = on_flush_error
        self._monotonic: Callable[[], float] = monotonic_fn

        self._lock = threading.RLock()
        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._stop_event = threading.Event()

        self._current_page_index: int = 0
        self._last_state: Optional[AppState] = None
        self._last_frame: Optional[bytes] = None
        self._last_error: Optional[str] = None
        self._last_full_flush_at: Optional[float] = None
        self._partial_counts: list[int] = [0] * len(self._pages)
        self._history: list[FlushResult] = []
        self._stopped: bool = False

    @property
    def pages(self) -> tuple[Page, ...]:
        return self._pages

    @property
    def current_page_index(self) -> int:
        with self._lock:
            return self._current_page_index

    @property
    def current_page(self) -> Page:
        with self._lock:
            return self._pages[self._current_page_index]

    @property
    def last_state(self) -> Optional[AppState]:
        with self._lock:
            return self._last_state

    @property
    def partial_count(self) -> int:
        """Consecutive partial refreshes on the active page since the last full flush."""
        with self._lock:
            return self._partial_counts[self._current_page_index]

    @property
    def partial_counts(self) -> tuple[int, ...]:
        """Per-page consecutive partial refresh counters."""
        with self._lock:
            return tuple(self._partial_counts)

    @property
    def history(self) -> list[FlushResult]:
        """Snapshot list of all FlushResult records produced so far."""
        with self._lock:
            return list(self._history)

    @property
    def is_stopping(self) -> bool:
        return self._stop_event.is_set()

    @property
    def last_frame(self) -> Optional[bytes]:
        """Latest rendered 1872x1404 4-bit framebuffer bytes, if any."""
        with self._lock:
            return self._last_frame

    @property
    def last_error(self) -> Optional[str]:
        """Last non-fatal flush error captured when resilient_flushes is enabled."""
        with self._lock:
            return self._last_error

    def snapshot(self) -> dict[str, Any]:
        """Thread-safe JSON-serializable controller state summary."""
        with self._lock:
            page = self._pages[self._current_page_index]
            last_flush = self._history[-1] if self._history else None
            state = self._last_state
            system = getattr(state, "system", None)
            weather = getattr(state, "weather", None)
            source = getattr(self._data_sync, "source", None)
            city = (
                getattr(weather, "location", "")
                if weather is not None
                else (getattr(source, "city", None) or "")
            )
            return {
                "page_index": self._current_page_index,
                "page_id": page.spec.page_id,
                "page_title": page.spec.title,
                "pages": [
                    {"index": idx, "page_id": p.spec.page_id, "title": p.spec.title}
                    for idx, p in enumerate(self._pages)
                ],
                "partial_count": self._partial_counts[self._current_page_index],
                "full_refresh_every": page.spec.full_refresh_every,
                "flush_count": len(self._history),
                "last_flush_mode": last_flush.mode if last_flush is not None else None,
                "last_flush_degraded": last_flush.degraded if last_flush is not None else False,
                "last_error": self._last_error,
                "revision": getattr(state, "revision", 0) if state is not None else 0,
                "time_hm": getattr(state, "time_hm", "--:--") if state is not None else "--:--",
                "city": city,
                "stale": bool(getattr(system, "stale", False)) if system is not None else False,
                "battery_pct": getattr(system, "battery_pct", None) if system is not None else None,
                "has_frame": self._last_frame is not None,
            }

    def _full_refresh_due_locked(self) -> bool:
        if self._full_refresh_after is None:
            return False
        if self._last_full_flush_at is None:
            return True
        elapsed = self._monotonic() - self._last_full_flush_at
        return elapsed < 0 or elapsed >= self._full_refresh_after

    def _flush_full_locked(self, state: AppState, *, page_index: Optional[int] = None) -> FlushResult:
        idx = self._current_page_index if page_index is None else page_index
        buf = self._pages[idx].render(state)
        try:
            result = self._renderer.FlushFull(buf)
        finally:
            # Give each page its full dwell time and avoid rapid retries on low battery.
            if page_index is not None and self._page_interval:
                self._next_page_at = self._monotonic() + self._page_interval
        self._current_page_index = idx
        self._last_frame = buf
        self._partial_counts[idx] = 0
        self._last_full_flush_at = self._monotonic()
        self._last_state = state
        self._last_error = None
        self._history.append(result)
        return result

    def start(self) -> FlushResult:
        """Initialize the display, fetch initial state, and perform a cold-start FlushFull."""
        with self._lock:
            self._stop_event.clear()
            self._stopped = False
            self._renderer.Init()
            state = self._data_sync.sync_once()
            return self._flush_full_locked(state, page_index=self._current_page_index)

    def stop(self) -> None:
        """Signal shutdown and release data-sync and renderer resources idempotently."""
        self._stop_event.set()
        self._events.put((_EVENT_WAKE, None))
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            try:
                self._data_sync.stop()
            finally:
                self._renderer.Close()

    def handle_data_update(self, state: AppState) -> Optional[FlushResult]:
        """Apply a new AppState snapshot using partial or full refresh policy."""
        with self._lock:
            if self._last_state is None:
                return self._flush_full_locked(state)

            idx = self._current_page_index
            page = self._pages[idx]
            rect = page.dirty_rect(self._last_state, state)

            if rect is None and state == self._last_state:
                return None

            limit = page.spec.full_refresh_every
            if (
                rect is not None
                and self._partial_counts[idx] < limit
                and not self._full_refresh_due_locked()
            ):
                buf = page.render(state)
                self._last_frame = buf
                result = self._renderer.FlushPartial(buf, rect)
                if result.mode == "full" or result.degraded:
                    self._partial_counts[idx] = 0
                    self._last_full_flush_at = self._monotonic()
                else:
                    self._partial_counts[idx] += 1
                self._last_state = state
                self._last_error = None
                self._history.append(result)
                return result

            return self._flush_full_locked(state)

    def handle_goto_page(self, index: int) -> FlushResult:
        """Switch directly to page ``index`` (0-based) and issue a full refresh."""
        if isinstance(index, bool) or not isinstance(index, int):
            raise TypeError(f"expected int page index, got {type(index).__name__}")
        with self._lock:
            if not (0 <= index < len(self._pages)):
                raise IndexError(f"page index {index} out of range (0..{len(self._pages) - 1})")
            state = self._last_state if self._last_state is not None else self._data_sync.current()
            return self._flush_full_locked(state, page_index=index)

    def handle_set_city(self, city: str) -> Optional[FlushResult]:
        """Update the weather city on the data source, sync immediately, and refresh."""
        if not isinstance(city, str) or not city.strip():
            raise ValueError("city must be a non-empty string")
        fresh = self._data_sync.set_city(city.strip())
        return self.handle_data_update(fresh)

    def handle_key(self, event: KeyEvent) -> Optional[FlushResult]:
        """Process a logical key event synchronously under the controller lock."""
        if not isinstance(event, KeyEvent):
            raise TypeError(f"expected KeyEvent, got {type(event).__name__}")

        if event is KeyEvent.SYNC_NOW:
            fresh = self._data_sync.sync_once()
            return self.handle_data_update(fresh)

        with self._lock:
            if event is KeyEvent.QUIT:
                self._stop_event.set()
                self._events.put((_EVENT_WAKE, None))
                return None

            if event is KeyEvent.NEXT_PAGE:
                return self.handle_goto_page((self._current_page_index + 1) % len(self._pages))
            elif event is KeyEvent.PREV_PAGE:
                return self.handle_goto_page((self._current_page_index - 1) % len(self._pages))

            state = self._last_state if self._last_state is not None else self._data_sync.current()
            return self._flush_full_locked(state)

    def post_key(self, event: KeyEvent) -> None:
        """Enqueue a key event from any thread without blocking."""
        if not isinstance(event, KeyEvent):
            raise TypeError(f"expected KeyEvent, got {type(event).__name__}")
        self._events.put((_EVENT_KEY, event))

    def post_goto_page(self, index: int) -> None:
        """Enqueue a direct page selection (0-based) from any thread without blocking."""
        if isinstance(index, bool) or not isinstance(index, int):
            raise TypeError(f"expected int page index, got {type(index).__name__}")
        if not (0 <= index < len(self._pages)):
            raise IndexError(f"page index {index} out of range (0..{len(self._pages) - 1})")
        self._events.put((_EVENT_GOTO, index))

    def post_set_city(self, city: str) -> None:
        """Enqueue a weather city update from any thread without blocking."""
        if not isinstance(city, str) or not city.strip():
            raise ValueError("city must be a non-empty string")
        self._events.put((_EVENT_CITY, city.strip()))

    def post_data_update(self, state: AppState) -> None:
        """Enqueue an async data-update snapshot from any thread without blocking."""
        self._events.put((_EVENT_DATA, state))

    def step(self, timeout: float = 0.1) -> Optional[FlushResult]:
        """Wait for a queued event or the next page deadline, whichever comes first."""
        with self._lock:
            if self._next_page_at is not None:
                timeout = min(timeout, self._next_page_at - self._monotonic())
        try:
            if timeout <= 0:
                kind, payload = self._events.get_nowait()
            else:
                kind, payload = self._events.get(timeout=timeout)
        except queue.Empty:
            kind, payload = None, None

        try:
            if kind == _EVENT_KEY:
                return self.handle_key(payload)
            if kind == _EVENT_GOTO:
                return self.handle_goto_page(payload)
            if kind == _EVENT_CITY:
                return self.handle_set_city(payload)
            with self._lock:
                if self._stop_event.is_set():
                    return None
                if self._next_page_at is not None and self._monotonic() >= self._next_page_at:
                    # Combine a coincident data update and page change into a single flush.
                    state = payload if kind == _EVENT_DATA else self._last_state
                    if state is not None:
                        idx = (self._current_page_index + 1) % len(self._pages)
                        return self._flush_full_locked(state, page_index=idx)
                if kind == _EVENT_DATA:
                    return self.handle_data_update(payload)
            return None
        except (PixerError, NotImplementedError) as exc:
            if not self._resilient_flushes:
                raise
            with self._lock:
                self._last_error = str(exc)
            if self._on_flush_error is not None:
                self._on_flush_error(exc)
            return None
        finally:
            if kind is not None:
                self._events.task_done()

    def run_loop(self, poll_timeout: float = 0.1) -> None:
        """Process queued key and data events until QUIT or stop() is signaled."""
        while not self._stop_event.is_set():
            self.step(timeout=poll_timeout)
