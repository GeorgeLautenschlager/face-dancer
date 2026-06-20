"""The host seam: the Session adjudication Protocol plus a configured world event."""

from typing import Protocol

from face_dancer.protocol import (
    ApplyDelta,
    Contest,
    Intent,
    ProposeDelta,
    RequestRoll,
    RollResult,
)


class AffordanceError(Exception):
    """A host rejected an intent whose action it does not permit (affordance is host-owned)."""


class Host(Protocol):
    """A mock host: the Session adjudication seam plus a configured world event.

    Structurally a resolution Session (the three adjudicate_* verdicts), with
    world_acts() so a turn's inbound event has an origin. A real host wires these
    to transport and a real world; these mocks return scenario-configured messages.
    """

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta: ...

    def adjudicate_propose(
        self, propose: ProposeDelta, contest: Contest | None
    ) -> RequestRoll | ApplyDelta: ...

    def adjudicate_roll(self, result: RollResult) -> ApplyDelta: ...

    def world_acts(self) -> ProposeDelta | None: ...
