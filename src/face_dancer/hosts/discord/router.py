"""The inbound routing classifier: one pure verdict per inbound Discord message.

Pure and synchronous — it routes through ingest (#52), is_addressed (#51), and ExchangeStore.get
(#54) and returns an Action the async shell (#60) executes. It performs no I/O, mutates nothing,
spawns nothing. New exchanges require a mention; correlated follow-ups do not. A non-propose
message bearing an unknown / never-proposed delta_id is never delivered (AC P1-#5).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.ingest import NoStructuredBlock, Rejected, ingest
from face_dancer.hosts.discord.transport import InboundMessage, is_addressed
from face_dancer.protocol import Message, ProposeDelta


@dataclass(frozen=True)
class StartExchange:
    """An addressed propose_delta begins a new exchange; the shell mints + spawns."""

    propose: ProposeDelta


@dataclass(frozen=True)
class DeliverToExchange:
    """A correlated follow-up for a live exchange; the shell resolves that exchange's waiter."""

    delta_id: UUID
    message: Message


@dataclass(frozen=True)
class ReplyError:
    """Post a human-readable error/notice to the channel."""

    reason: str


@dataclass(frozen=True)
class Ignore:
    """Do nothing."""


Action = StartExchange | DeliverToExchange | ReplyError | Ignore


def classify(message: InboundMessage, *, store: ExchangeStore, character_id: str) -> Action:
    """Decide what the host should do with one inbound Discord message. Pure; no side effects."""
    outcome = ingest(message.content)
    addressed = is_addressed(message, character_id)

    if isinstance(outcome, NoStructuredBlock):
        return Ignore()

    if isinstance(outcome, Rejected):
        return ReplyError(outcome.reason) if addressed else Ignore()

    # outcome is Admitted here (the other two IngestOutcome variants returned above).
    admitted = outcome.message
    if isinstance(admitted, ProposeDelta):
        return StartExchange(admitted) if addressed else Ignore()

    # A non-propose message correlates to a live exchange by its correlation_id
    # (every Message subtype inherits Envelope.correlation_id).
    exchange = store.get(admitted.correlation_id)
    if exchange is not None:
        return DeliverToExchange(exchange.delta_id, admitted)
    if addressed:
        return ReplyError(f"unknown or expired exchange: {admitted.correlation_id}")
    return Ignore()
