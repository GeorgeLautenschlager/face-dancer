"""Tests for StructuredHost: mechanizes claims, drives the roll pair, validates affordance."""

from uuid import uuid4

import pytest

from face_dancer.hosts import AffordanceError, StructuredHost
from face_dancer.protocol import (
    ApplyDelta,
    Claim,
    ClaimEffect,
    Contest,
    Delta,
    EffectOp,
    Intent,
    ProposeDelta,
    RequestRoll,
    RollResult,
)


def _propose(cid, *, amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _contest(cid, *effects: ClaimEffect) -> Contest:
    return Contest(
        correlation_id=cid,
        claims=[Claim(claim="surfaced", effect=e) for e in effects],
    )


def test_scale_halves_a_reduce_amount() -> None:
    cid = uuid4()
    host = StructuredHost()
    contest = _contest(cid, ClaimEffect(op=EffectOp.SCALE, payload={"factor": 0.5}))
    out = host.adjudicate_propose(_propose(cid, amount=10), contest)
    assert isinstance(out, ApplyDelta)
    assert out.correlation_id == cid
    assert out.delta.payload["amount"] == 5


def test_negate_zeroes_a_reduce_amount() -> None:
    cid = uuid4()
    host = StructuredHost()
    contest = _contest(cid, ClaimEffect(op=EffectOp.NEGATE))
    out = host.adjudicate_propose(_propose(cid, amount=10), contest)
    assert out.delta.payload["amount"] == 0


def test_uncontested_propose_commits_unchanged() -> None:
    cid = uuid4()
    host = StructuredHost()
    out = host.adjudicate_propose(_propose(cid, amount=8), None)
    assert isinstance(out, ApplyDelta)
    assert out.delta.payload["amount"] == 8


def test_grant_save_returns_a_request_roll() -> None:
    cid = uuid4()
    host = StructuredHost(save_dc=15)
    contest = _contest(cid, ClaimEffect(op=EffectOp.GRANT_SAVE, payload={"kind": "dexterity_save"}))
    out = host.adjudicate_propose(_propose(cid, amount=10), contest)
    assert isinstance(out, RequestRoll)
    assert out.correlation_id == cid
    assert out.kind == "dexterity_save"
    assert out.dc == 15


def test_adjudicate_roll_halves_on_save_pass() -> None:
    cid = uuid4()
    host = StructuredHost(save_dc=15)
    host.adjudicate_propose(
        _propose(cid, amount=10),
        _contest(cid, ClaimEffect(op=EffectOp.GRANT_SAVE)),
    )
    out = host.adjudicate_roll(RollResult(correlation_id=cid, natural=13, modifier=3, total=16))
    assert isinstance(out, ApplyDelta)
    assert out.correlation_id == cid
    assert out.delta.payload["amount"] == 5  # 16 >= 15 -> halved


def test_adjudicate_roll_keeps_full_on_save_fail() -> None:
    cid = uuid4()
    host = StructuredHost(save_dc=15)
    host.adjudicate_propose(
        _propose(cid, amount=10),
        _contest(cid, ClaimEffect(op=EffectOp.GRANT_SAVE)),
    )
    out = host.adjudicate_roll(RollResult(correlation_id=cid, natural=5, modifier=3, total=8))
    assert out.delta.payload["amount"] == 10  # 8 < 15 -> full


def test_illegal_intent_action_raises_affordance_error() -> None:
    cid = uuid4()
    host = StructuredHost(legal_actions=frozenset({"attack"}))
    with pytest.raises(AffordanceError):
        host.adjudicate_intent(Intent(correlation_id=cid, action="fly"))


def test_permitted_intent_returns_configured_propose() -> None:
    cid = uuid4()
    propose = _propose(cid, amount=2)
    host = StructuredHost(legal_actions=frozenset({"attack"}), intent_propose=propose)
    assert host.adjudicate_intent(Intent(correlation_id=cid, action="attack")) is propose


def test_world_acts_returns_configured_event() -> None:
    cid = uuid4()
    event = _propose(cid, amount=4)
    host = StructuredHost(world_event=event)
    assert host.world_acts() is event
