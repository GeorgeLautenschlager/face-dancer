"""The reply-waiter registry: a delta_id -> Future the worker blocks on and the loop resolves.

A worker thread (running ResolutionLoop off the event loop) blocks on a Future while the
event-loop dispatcher resolves it when the DM's correlated reply arrives. concurrent.futures.Future
is thread-safe; a Lock guards the registry dict. One waiter per delta_id at a time — an exchange
awaits exactly one reply per adjudication step.
"""

from __future__ import annotations

import threading
from concurrent.futures import Future
from uuid import UUID

from face_dancer.protocol import Message


class Waiters:
    """A thread-safe registry of pending reply Futures keyed by delta_id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._waiters: dict[UUID, Future[Message]] = {}

    def register(self, delta_id: UUID) -> Future[Message]:
        """Create and store a Future for delta_id. Raise if one is already registered."""
        future: Future[Message] = Future()
        with self._lock:
            if delta_id in self._waiters:
                raise RuntimeError(f"a reply is already awaited for exchange {delta_id}")
            self._waiters[delta_id] = future
        return future

    def resolve(self, delta_id: UUID, message: Message) -> bool:
        """Deliver a reply to the waiting Future. Return False if no waiter is registered."""
        with self._lock:
            future = self._waiters.pop(delta_id, None)
        if future is None:
            return False
        future.set_result(message)
        return True

    def cancel(self, delta_id: UUID) -> None:
        """Drop a waiter (e.g. after a timeout). A no-op if none is registered."""
        with self._lock:
            self._waiters.pop(delta_id, None)
