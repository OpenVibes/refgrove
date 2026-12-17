"""Live events for the apps (Server-Sent Events). One library, so every subscriber gets every event.

`publish` may be called from any thread. Each subscriber has a bounded queue; a slow client drops its oldest events.
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass(eq=False)
class Sub:
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=2000))


class Bus:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.subs: set[Sub] = set()
        self._lock = threading.Lock()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self) -> Sub:
        s = Sub()
        with self._lock:
            self.subs.add(s)
        return s

    def unsubscribe(self, s: Sub) -> None:
        with self._lock:
            self.subs.discard(s)

    def publish(self, event: dict[str, Any]) -> None:
        loop = self.loop
        if loop is None or loop.is_closed() or not self.subs:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(event)
        else:
            loop.call_soon_threadsafe(self._deliver, event)

    def _deliver(self, event: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self.subs)
        for s in subs:
            if s.queue.full():
                try:
                    s.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            s.queue.put_nowait(event)
