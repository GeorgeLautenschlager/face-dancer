"""Outbound prose renderer for the Discord host (issue #53)."""

from uuid import uuid4

import pytest

from face_dancer.hosts.discord.renderer import render
from face_dancer.protocol import Delta, EffectOp, ProposeDelta, RollResult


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
