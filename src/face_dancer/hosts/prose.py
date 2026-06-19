"""The prose host: a dumb, prose-only test double that commits proposes unchanged."""

from face_dancer.protocol import ApplyDelta, Contest, Intent, ProposeDelta, RollResult


class ProseHost:
    """A dumb, prose-only host: reads claim strings, commits proposes unchanged.

    The progressive-enhancement fallback — it cannot mechanize ClaimEffects, so a
    contested propose commits at full strength. Configured with the propose it
    returns for the character's intent and the world event it originates.
    """

    def __init__(
        self,
        *,
        intent_propose: ProposeDelta | None = None,
        world_event: ProposeDelta | None = None,
    ) -> None:
        self._intent_propose = intent_propose
        self._world_event = world_event
        self.read_claims: list[str] = []

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta:
        assert self._intent_propose is not None
        return self._intent_propose

    def adjudicate_propose(self, propose: ProposeDelta, contest: Contest | None) -> ApplyDelta:
        if contest is not None:
            self.read_claims.extend(claim.claim for claim in contest.claims)
        return ApplyDelta(correlation_id=propose.correlation_id, delta=propose.delta)

    def adjudicate_roll(self, result: RollResult) -> ApplyDelta:
        raise NotImplementedError("a prose host does not request rolls")

    def world_acts(self) -> ProposeDelta | None:
        return self._world_event
