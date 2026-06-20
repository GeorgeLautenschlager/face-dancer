"""The transport seam: the boundary over which the Discord host receives and posts messages.

Mirrors the membrane's ModelGateway precedent — a Protocol, an in-memory fake the tests
drive, and (in client.py) a thin real implementation behind the same interface. This is the
host's first async surface; only the transport side is async. The act-vs-ignore decision is
NOT made here: the transport delivers every message with a normalized mentions set, and
is_addressed is the pure signal C2's dispatcher gates on.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from itertools import count
from typing import Protocol


@dataclass(frozen=True)
class InboundMessage:
    """One channel message, normalized to be transport-agnostic."""

    message_id: str
    channel_id: str
    author_id: str
    content: str  # raw text; tagged-block extraction is #52's job
    mentions: frozenset[str]  # transport ids mentioned in this message
    created_at: float  # epoch seconds; C1 orders interleaved messages by this


InboundHandler = Callable[[InboundMessage], Awaitable[None]]


class Transport(Protocol):
    """Receive channel messages via a single push handler; post prose back."""

    def subscribe(self, handler: InboundHandler) -> None: ...

    async def send(self, text: str) -> str: ...  # posts prose, returns the new message_id


def is_addressed(message: InboundMessage, character_id: str) -> bool:
    """True when this character is mentioned in the message (the phase-1 turn model)."""
    return character_id in message.mentions


class FakeTransport:
    """In-memory Transport for tests: captures outbound text, replays inbound on demand."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self._handler: InboundHandler | None = None
        self._ids = count(1)

    def subscribe(self, handler: InboundHandler) -> None:
        if self._handler is not None:
            raise RuntimeError("a handler is already subscribed")
        self._handler = handler

    async def send(self, text: str) -> str:
        self.sent.append(text)
        return f"fake-{next(self._ids)}"

    async def deliver(self, message: InboundMessage) -> None:
        """Test helper: simulate an inbound channel message by invoking the handler."""
        if self._handler is None:
            raise RuntimeError("no handler subscribed; call subscribe() first")
        await self._handler(message)
