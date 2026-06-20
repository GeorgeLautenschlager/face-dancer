"""Outbound prose renderer for the Discord host (issue #53)."""

from uuid import uuid4

import pytest

from face_dancer.hosts.discord.renderer import render
from face_dancer.protocol import (
    Claim,
    ClaimEffect,
    Contest,
    Delta,
    EffectOp,
    ProposeDelta,
    RollResult,
)


def test_render_roll_result_positive_modifier():
    result = RollResult(correlation_id=uuid4(), natural=12, modifier=5, total=17)
    assert render(result, speaker="Markus") == "Markus rolls 17 (natural 12 + 5)."


def test_render_roll_result_negative_modifier():
    result = RollResult(correlation_id=uuid4(), natural=12, modifier=-3, total=9)
    assert render(result, speaker="Markus") == "Markus rolls 9 (natural 12 - 3)."


def test_render_roll_result_zero_modifier():
    result = RollResult(correlation_id=uuid4(), natural=15, modifier=0, total=15)
    assert render(result, speaker="Markus") == "Markus rolls 15 (natural 15)."


def test_render_unsupported_type_raises():
    propose = ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 5}),
    )
    with pytest.raises(ValueError):
        render(propose, speaker="Markus")


def _contest(claims):
    return Contest(correlation_id=uuid4(), claims=claims)


def test_render_contest_scale_half():
    contest = _contest(
        [
            Claim(
                claim="I'm fire-resistant",
                effect=ClaimEffect(op=EffectOp.SCALE, payload={"factor": 0.5}),
            )
        ]
    )
    assert render(contest, speaker="Markus") == (
        "Markus contests: I'm fire-resistant (halves the amount)."
    )


def test_render_contest_grant_save():
    contest = _contest(
        [
            Claim(
                claim="and I get a save",
                effect=ClaimEffect(op=EffectOp.GRANT_SAVE),
            )
        ]
    )
    assert render(contest, speaker="Markus") == (
        "Markus contests: and I get a save (calls for a saving throw)."
    )


def test_render_contest_multiple_claims_joined_with_one_period():
    contest = _contest(
        [
            Claim(
                claim="I'm fire-resistant",
                effect=ClaimEffect(op=EffectOp.SCALE, payload={"factor": 0.5}),
            ),
            Claim(
                claim="and I get a save",
                effect=ClaimEffect(op=EffectOp.GRANT_SAVE),
            ),
        ]
    )
    out = render(contest, speaker="Markus")
    assert out == (
        "Markus contests: I'm fire-resistant (halves the amount); "
        "and I get a save (calls for a saving throw)."
    )


def test_render_contest_claim_only_has_no_parenthetical():
    contest = _contest([Claim(claim="I simply refuse")])
    assert render(contest, speaker="Markus") == "Markus contests: I simply refuse."


def test_render_contest_empty_claims_guard():
    assert render(_contest([]), speaker="Markus") == "Markus raises no objection."


def test_render_contest_negate():
    contest = _contest([Claim(claim="I'm immune", effect=ClaimEffect(op=EffectOp.NEGATE))])
    assert render(contest, speaker="Markus") == "Markus contests: I'm immune (negates it)."


def test_render_contest_reduce():
    contest = _contest([Claim(claim="armor soaks some", effect=ClaimEffect(op=EffectOp.REDUCE))])
    assert render(contest, speaker="Markus") == (
        "Markus contests: armor soaks some (reduces the amount)."
    )


def test_render_contest_modify_roll():
    contest = _contest([Claim(claim="bless me", effect=ClaimEffect(op=EffectOp.MODIFY_ROLL))])
    assert render(contest, speaker="Markus") == "Markus contests: bless me (modifies the roll)."


def test_render_contest_replace():
    contest = _contest([Claim(claim="counterspell", effect=ClaimEffect(op=EffectOp.REPLACE))])
    assert render(contest, speaker="Markus") == (
        "Markus contests: counterspell (replaces the effect)."
    )


def test_render_contest_scale_double():
    contest = _contest(
        [
            Claim(
                claim="I'm vulnerable",
                effect=ClaimEffect(op=EffectOp.SCALE, payload={"factor": 2}),
            )
        ]
    )
    assert render(contest, speaker="Markus") == (
        "Markus contests: I'm vulnerable (doubles the amount)."
    )


def test_render_contest_scale_other_factor():
    contest = _contest(
        [
            Claim(
                claim="weird scaling",
                effect=ClaimEffect(op=EffectOp.SCALE, payload={"factor": 3}),
            )
        ]
    )
    assert render(contest, speaker="Markus") == (
        "Markus contests: weird scaling (scales the amount by ×3)."
    )


def test_render_contest_scale_no_factor():
    contest = _contest([Claim(claim="some scaling", effect=ClaimEffect(op=EffectOp.SCALE))])
    assert render(contest, speaker="Markus") == "Markus contests: some scaling (scales the amount)."


def test_render_exported_from_package():
    from face_dancer.hosts import discord as discord_host

    assert hasattr(discord_host, "render")
