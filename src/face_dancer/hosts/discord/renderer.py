"""Render the character's outbound replies into readable channel prose.

Pure and model-free (AC P1-#2): no I/O, no model call. Phase 1 renders the two messages the
character emits outward — Contest (the claims it surfaces) and RollResult (the roll it reports).
Other message types are out of scope and raise. Posting the string is transport's job (#51).
"""

from __future__ import annotations

from face_dancer.protocol import Claim, ClaimEffect, Contest, EffectOp, Message, RollResult

_EFFECT_PHRASES: dict[EffectOp, str] = {
    EffectOp.NEGATE: "negates it",
    EffectOp.GRANT_SAVE: "calls for a saving throw",
    EffectOp.REDUCE: "reduces the amount",
    EffectOp.MODIFY_ROLL: "modifies the roll",
    EffectOp.REPLACE: "replaces the effect",
}


def render(message: Message, *, speaker: str) -> str:
    """Render an outbound character message into channel prose. speaker is the character name."""
    if isinstance(message, Contest):
        return _render_contest(message, speaker)
    if isinstance(message, RollResult):
        return _render_roll_result(message, speaker)
    raise ValueError(f"no phase-1 renderer for {message.type!r}")


def _render_roll_result(result: RollResult, speaker: str) -> str:
    if result.modifier > 0:
        modifier = f" + {result.modifier}"
    elif result.modifier < 0:
        modifier = f" - {abs(result.modifier)}"
    else:
        modifier = ""
    return f"{speaker} rolls {result.total} (natural {result.natural}{modifier})."


def _render_contest(contest: Contest, speaker: str) -> str:
    # claim values are mechanical phrase fragments (no trailing punctuation), so the single
    # terminating period below is correct; the renderer does not normalize claim punctuation.
    if not contest.claims:
        return f"{speaker} raises no objection."
    rendered = "; ".join(_render_claim(claim) for claim in contest.claims)
    return f"{speaker} contests: {rendered}."


def _render_claim(claim: Claim) -> str:
    if claim.effect is None:
        return claim.claim
    return f"{claim.claim} ({_effect_phrase(claim.effect)})"


def _effect_phrase(effect: ClaimEffect) -> str:
    """Translate a ClaimEffect into the parenthetical phrase for channel prose."""
    if effect.op is EffectOp.SCALE:
        factor = effect.payload.get("factor")
        if factor == 0.5:
            return "halves the amount"
        if factor == 2:
            return "doubles the amount"
        if factor is None:
            return "scales the amount"
        return f"scales the amount by ×{factor}"
    return _EFFECT_PHRASES[effect.op]
