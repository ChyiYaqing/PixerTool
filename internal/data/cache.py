from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Optional, Union

from .models import AppState, app_state_from_dict, app_state_to_dict


class FileStateCache:
    """Atomic JSON file cache for persisting and recovering AppState snapshots."""

    def __init__(self, path: Union[str, Path]) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def save(self, state: AppState) -> None:
        """Atomically persist AppState to disk using a temp file and os.replace."""
        payload = json.dumps(app_state_to_dict(state), ensure_ascii=True, indent=2)
        with self._lock:
            parent = self.path.parent
            parent.mkdir(parents=True, exist_ok=True)
            tmp_path: Optional[str] = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=str(parent),
                    prefix=f".{self.path.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    tmp_path = tmp_file.name
                    tmp_file.write(payload)
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())
                os.replace(tmp_path, self.path)
                tmp_path = None
            finally:
                if tmp_path is not None:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

    def load(self) -> Optional[AppState]:
        """Load cached AppState from disk, returning None if missing or corrupt."""
        with self._lock:
            try:
                raw = self.path.read_text(encoding="utf-8")
            except OSError:
                return None

        if not raw.strip():
            return None

        try:
            data = json.loads(raw)
            return app_state_from_dict(data)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None
