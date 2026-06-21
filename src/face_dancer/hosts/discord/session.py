"""The Discord Session: the host-side adjudication seam, backed by an ExchangeChannel.

Runs in the worker thread. Each adjudicate_* renders the character's outbound reply (#53), posts
it through the channel, then blocks on the DM's correlated reply and type-checks it. The channel
hides the sync<->async bridge so this is testable without threads. Phase 1 is reactive only:
adjudicate_intent raises.
"""

from __future__ import annotations

from typing import Protocol

from face_dancer.hosts.discord.renderer import render
from face_dancer.protocol import (
    ApplyDelta,
    Contest,
    Intent,
    Message,
    ProposeDelta,
    RequestRoll,
    RollResult,
)


class SessionError(Exception):
    """The DM's reply was the wrong message type for this adjudication step."""


class ExchangeAbandoned(Exception):
    """No DM reply arrived within the timeout; the exchange is abandoned."""


class ExchangeChannel(Protocol):
    """The seam DiscordSession posts through and awaits replies on (one per exchange)."""

    def post(self, text: str) -> None: ...

    def await_reply(self, timeout: float) -> Message: ...  # raises ExchangeAbandoned on timeout


class DiscordSession:
    """A Session backed by an ExchangeChannel. Satisfies the resolution Session protocol."""

    def __init__(self, *, channel: ExchangeChannel, speaker: str, timeout: float) -> None:
        self._channel = channel
        self._speaker = speaker
        self._timeout = timeout

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta:
        raise NotImplementedError("the Discord host is reactive-only in phase 1")

    def adjudicate_propose(
        self, propose: ProposeDelta, contest: Contest | None
    ) -> RequestRoll | ApplyDelta:
        if contest is not None:
            self._channel.post(render(contest, speaker=self._speaker))
        else:
            self._channel.post(f"{self._speaker} raises no objection.")
        reply = self._channel.await_reply(self._timeout)
        if not isinstance(reply, (RequestRoll, ApplyDelta)):
            raise SessionError(f"expected request_roll or apply_delta, got {reply.type!r}")
        return reply

    def adjudicate_roll(self, result: RollResult) -> ApplyDelta:
        self._channel.post(render(result, speaker=self._speaker))
        reply = self._channel.await_reply(self._timeout)
        if not isinstance(reply, ApplyDelta):
            raise SessionError(f"expected apply_delta, got {reply.type!r}")
        return reply
