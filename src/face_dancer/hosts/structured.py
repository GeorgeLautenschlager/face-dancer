"""The structured host: an engine-like test double that mechanizes claim effects."""

from face_dancer.hosts.base import AffordanceError
from face_dancer.protocol import (
    ApplyDelta,
    Claim,
    Contest,
    Delta,
    EffectOp,
    Intent,
    ProposeDelta,
    RequestRoll,
    RollResult,
)


class StructuredHost:
    """An engine-like host: mechanizes claim effects, validates affordance, rolls.

    Reads each surfaced ClaimEffect and applies it to a reduce amount (SCALE/NEGATE);
    a GRANT_SAVE claim gates the change behind a roll. Validates an intent's action
    against a configured legal-action set. Configured with the intent-propose and
    the world event it originates, and the save DC.
    """

    def __init__(
        self,
        *,
        legal_actions: frozenset[str] = frozenset(),
        intent_propose: ProposeDelta | None = None,
        world_event: ProposeDelta | None = None,
        save_dc: int = 10,
    ) -> None:
        self._legal_actions = legal_actions
        self._intent_propose = intent_propose
        self._world_event = world_event
        self._save_dc = save_dc
        self._pending: ProposeDelta | None = None

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta:
        if intent.action not in self._legal_actions:
            raise AffordanceError(f"action {intent.action!r} is not permitted")
        assert self._intent_propose is not None
        return self._intent_propose

    def adjudicate_propose(
        self, propose: ProposeDelta, contest: Contest | None
    ) -> RequestRoll | ApplyDelta:
        claims = contest.claims if contest is not None else []
        for claim in claims:
            if claim.effect is not None and claim.effect.op is EffectOp.GRANT_SAVE:
                self._pending = propose
                kind = str(claim.effect.payload.get("kind", "saving_throw"))
                return RequestRoll(
                    correlation_id=propose.correlation_id, kind=kind, dc=self._save_dc
                )
        delta = self._mechanize(propose.delta, claims)
        return ApplyDelta(correlation_id=propose.correlation_id, delta=delta)

    def adjudicate_roll(self, result: RollResult) -> ApplyDelta:
        assert self._pending is not None
        propose = self._pending
        self._pending = None
        amount = int(propose.delta.payload.get("amount", 0))
        final = amount // 2 if result.total >= self._save_dc else amount
        delta = Delta(
            op=propose.delta.op,
            tags=propose.delta.tags,
            payload={**propose.delta.payload, "amount": final},
        )
        return ApplyDelta(correlation_id=result.correlation_id, delta=delta)

    def world_acts(self) -> ProposeDelta | None:
        return self._world_event

    @staticmethod
    def _mechanize(delta: Delta, claims: list[Claim]) -> Delta:
        payload = dict(delta.payload)
        amount = int(payload.get("amount", 0))
        for claim in claims:
            effect = claim.effect
            if effect is None:
                continue
            if effect.op is EffectOp.SCALE:
                amount = int(amount * float(effect.payload.get("factor", 1)))
            elif effect.op is EffectOp.NEGATE:
                amount = 0
        payload["amount"] = amount
        return Delta(op=delta.op, tags=delta.tags, payload=payload)
