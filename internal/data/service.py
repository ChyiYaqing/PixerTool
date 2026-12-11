from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from .cache import FileStateCache
from .models import AppState, default_offline_state
from .sources import DataSource


class DataSyncService:
    """Asynchronous background polling and fault-tolerant cache fallback service."""

    def __init__(
        self,
        source: DataSource,
        cache: FileStateCache,
        *,
        poll_interval: float = 60.0,
        fetch_timeout: float = 3.0,
        on_update: Optional[Callable[[AppState], None]] = None,
    ) -> None:
        if poll_interval <= 0:
            raise ValueError("poll_interval must be positive")
        if fetch_timeout <= 0:
            raise ValueError("fetch_timeout must be positive")
        self.source = source
        self.cache = cache
        self.poll_interval = float(poll_interval)
        self.fetch_timeout = float(fetch_timeout)
        self.on_update = on_update

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state: Optional[AppState] = None
        self._last_sync_monotonic: Optional[float] = None
        self._has_synced = False

    def start(self) -> None:
        """Start the background daemon polling thread (idempotent)."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._wake_event.clear()
            thread = threading.Thread(
                target=self._poll_loop,
                name="pixer-data-sync",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def stop(self) -> None:
        """Stop the background polling thread promptly without hanging."""
        with self._lock:
            self._stop_event.set()
            self._wake_event.set()
            thread = self._thread
            self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=min(1.0, max(0.1, self.fetch_timeout)))

    def trigger_refresh(self) -> None:
        """Non-blocking wakeup of the background poller."""
        self._wake_event.set()

    def set_city(self, city: str) -> AppState:
        """Update the configured weather city on the data source and sync immediately."""
        self.source.set_city(city)
        return self.sync_once()

    def current(self) -> AppState:
        """Lock-protected non-blocking read of the latest known state."""
        with self._lock:
            if self._state is not None:
                return self._state
            cached = self.cache.load()
            if cached is not None:
                self._state = cached
                return cached
            fallback = default_offline_state()
            self._state = fallback
            return fallback

    def sync_once(self) -> AppState:
        """Fetch fresh state and persist to cache, degrading cleanly on any error."""
        fetched: Optional[AppState] = None
        try:
            fetched = self.source.fetch(timeout=self.fetch_timeout)
        except Exception:
            fetched = None

        if fetched is not None:
            try:
                self.cache.save(fetched)
            except OSError:
                pass
            with self._lock:
                prev_state = self._state
                had_synced = self._has_synced
                self._state = fetched
                self._last_sync_monotonic = time.monotonic()
                self._has_synced = True
                callback = self.on_update
                should_notify = callback is not None and (
                    not had_synced or fetched != prev_state
                )
            if should_notify and callback is not None:
                callback(fetched)
            return fetched

        with self._lock:
            prev_state = self._state
            had_synced = self._has_synced
            base = prev_state
            if base is None:
                base = self.cache.load()
            if base is None:
                base = default_offline_state()

            sync_age_sec = base.system.sync_age_sec
            if self._last_sync_monotonic is not None:
                elapsed = max(0, int(time.monotonic() - self._last_sync_monotonic))
                sync_age_sec = max(sync_age_sec, elapsed)

            degraded = base._replace(
                system=base.system._replace(
                    stale=True,
                    sync_age_sec=sync_age_sec,
                )
            )
            self._state = degraded
            self._has_synced = True
            callback = self.on_update
            should_notify = callback is not None and (
                not had_synced or degraded != prev_state
            )

        if should_notify and callback is not None:
            callback(degraded)
        return degraded

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake_event.wait(timeout=self.poll_interval)
            if self._stop_event.is_set():
                break
            self._wake_event.clear()
            try:
                self.sync_once()
            except Exception:
                # Never allow callback or unexpected errors to terminate the poller.
                pass
