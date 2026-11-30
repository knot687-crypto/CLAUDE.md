"""Mutable progress state of a job, rendered into the Discord status message."""

from __future__ import annotations

import time
from collections import deque
from typing import Optional


class Progress:
    MAX_NOTES = 40

    def __init__(self) -> None:
        self.stage = "Waiting in the queue…"
        self.source: Optional[str] = None
        self.title: Optional[str] = None
        self.total_files: Optional[int] = None
        self.file_index = 0
        self.file_name: Optional[str] = None
        self.file_done = 0
        self.file_total: Optional[int] = None
        self.sent = 0
        self.sent_bytes = 0
        self.links = 0
        self.skipped = 0
        self.failed = 0
        self.downloaded_bytes = 0
        self.notes: list[str] = []
        self.dirty = True
        self.started = time.monotonic()
        self._samples: deque[tuple[float, int]] = deque(maxlen=40)

    # ------------------------------------------------------------------ updates

    def set_stage(self, stage: str) -> None:
        if stage != self.stage:
            self.stage = stage
            self.dirty = True

    def start_file(self, name: Optional[str], total: Optional[int] = None,
                   index: Optional[int] = None) -> None:
        self.file_name = name
        self.file_total = total
        self.file_done = 0
        if index is not None:
            self.file_index = index
        self._samples.clear()
        self._samples.append((time.monotonic(), 0))
        self.dirty = True

    def clear_file(self) -> None:
        self.file_name = None
        self.file_total = None
        self.file_done = 0
        self._samples.clear()
        self.dirty = True

    def advance(self, amount: int) -> None:
        self.file_done += amount
        self.downloaded_bytes += amount
        self._sample()

    def set_file_progress(self, done: int, total: Optional[int]) -> None:
        """For external tools that report absolute progress."""
        if done > self.file_done:
            self.downloaded_bytes += done - self.file_done
        elif done < self.file_done:  # a new file/fragment started
            self._samples.clear()
        self.file_done = done
        if total:
            self.file_total = total
        self._sample()

    def _sample(self) -> None:
        now = time.monotonic()
        if not self._samples or now - self._samples[-1][0] >= 0.5:
            self._samples.append((now, self.file_done))
        self.dirty = True

    def note(self, text: str) -> None:
        if len(self.notes) < self.MAX_NOTES:
            self.notes.append(text)
        elif len(self.notes) == self.MAX_NOTES:
            self.notes.append("…and more")
        self.dirty = True

    # --------------------------------------------------------------- derived

    @property
    def speed(self) -> Optional[float]:
        """Bytes per second over roughly the last 8 seconds."""
        if len(self._samples) < 2:
            return None
        now = time.monotonic()
        recent = [s for s in self._samples if now - s[0] <= 8] or list(self._samples)
        (t0, b0), (t1, b1) = recent[0], self._samples[-1]
        if t1 - t0 < 0.5:
            return None
        return max(0.0, (b1 - b0) / (t1 - t0))

    @property
    def eta(self) -> Optional[float]:
        speed = self.speed
        if not speed or not self.file_total or self.file_done >= self.file_total:
            return None
        return (self.file_total - self.file_done) / speed

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started
