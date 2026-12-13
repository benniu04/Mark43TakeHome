"""Tiny JSON-file cache so re-runs don't repeat LLM work."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)


class JsonCache:
    def __init__(self, path: Path, enabled: bool = True):
        self.path = path
        self.enabled = enabled
        self._data: dict = {}
        if enabled and path.exists():
            try:
                self._data = json.loads(path.read_text())
            except (json.JSONDecodeError, OSError) as e:
                log.warning("Ignoring unreadable cache %s: %s", path, e)

    def get(self, key: str):
        return self._data.get(key) if self.enabled else None

    def set(self, key: str, value) -> None:
        if not self.enabled:
            return
        self._data[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write-then-rename so a crash mid-write can't corrupt the cache.
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False))
        tmp.replace(self.path)


def short_hash(*parts: object) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16]
