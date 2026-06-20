"""In-flight exchange bookkeeping: mint delta_ids, correlate inbound messages, expire abandoned.

Pure and synchronous — the model-free heart C2 (#55) wraps with asyncio futures and the inbound
dispatcher. delta_id is the protocol correlation_id; the host mints it on inbound. now and mint
are injected so timing and id behavior are deterministic in tests (mirrors the roll engine's
injected rng). Not thread-safe by design: C2 confines all access to the event-loop thread.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import UUID, uuid4


@dataclass(frozen=True)
class Exchange:
    """One in-flight exchange's bookkeeping. last_activity drives expiry."""

    delta_id: UUID
    created_at: float
    last_activity: float


class ExchangeStore:
    """A registry of live exchanges keyed by delta_id, with activity-based expiry."""

    def __init__(
        self,
        *,
        ttl_seconds: float,
        now: Callable[[], float] = time.monotonic,
        mint: Callable[[], UUID] = uuid4,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._now = now
        self._mint = mint
        self._exchanges: dict[UUID, Exchange] = {}

    def open(self) -> Exchange:
        """Mint a delta_id and register a new live exchange at the current time."""
        moment = self._now()
        exchange = Exchange(delta_id=self._mint(), created_at=moment, last_activity=moment)
        if exchange.delta_id in self._exchanges:
            raise ValueError(f"mint() returned a duplicate delta_id {exchange.delta_id!r}")
        self._exchanges[exchange.delta_id] = exchange
        return exchange

    def get(self, delta_id: UUID) -> Exchange | None:
        """Return the live exchange for delta_id, or None if it is unknown."""
        return self._exchanges.get(delta_id)

    def touch(self, delta_id: UUID) -> None:
        """Reset an exchange's last_activity to now. Raises KeyError if unknown."""
        exchange = self._exchanges[delta_id]
        self._exchanges[delta_id] = replace(exchange, last_activity=self._now())

    def close(self, delta_id: UUID) -> None:
        """Remove a completed exchange. Raises KeyError if unknown."""
        del self._exchanges[delta_id]

    def expire(self) -> list[Exchange]:
        """Remove and return every exchange idle longer than ttl_seconds (strict >)."""
        moment = self._now()
        expired = [
            ex for ex in self._exchanges.values() if moment - ex.last_activity > self._ttl_seconds
        ]
        for ex in expired:
            del self._exchanges[ex.delta_id]
        return expired

    def __len__(self) -> int:
        return len(self._exchanges)
