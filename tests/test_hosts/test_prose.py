"""Tests for ProseHost: reads claim strings, commits proposes unchanged, never rolls."""

from uuid import uuid4

import pytest

from face_dancer.hosts import ProseHost
from face_dancer.protocol import (
    ApplyDelta,
    Claim,
    Contest,
    Delta,
    EffectOp,
    Intent,
    ProposeDelta,
    RollResult,
)


def _propose(cid: object, *, amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def test_commits_contested_propose_unchanged_and_records_prose() -> None:
    cid = uuid4()
    host = ProseHost()
    contest = Contest(correlation_id=cid, claims=[Claim(claim="I resist fire")])
    out = host.adjudicate_propose(_propose(cid, amount=10), contest)
    assert isinstance(out, ApplyDelta)
    assert out.correlation_id == cid
    assert out.delta.payload["amount"] == 10  # full strength: no mechanization
    assert host.read_claims == ["I resist fire"]


def test_uncontested_propose_commits_unchanged_with_no_prose() -> None:
    cid = uuid4()
    host = ProseHost()
    out = host.adjudicate_propose(_propose(cid, amount=7), None)
    assert out.delta.payload["amount"] == 7
    assert host.read_claims == []


def test_adjudicate_intent_returns_configured_propose() -> None:
    cid = uuid4()
    propose = _propose(cid, amount=3)
    host = ProseHost(intent_propose=propose)
    assert host.adjudicate_intent(Intent(correlation_id=cid, action="cast")) is propose


def test_adjudicate_roll_raises_not_implemented() -> None:
    host = ProseHost()
    with pytest.raises(NotImplementedError):
        host.adjudicate_roll(RollResult(correlation_id=uuid4(), natural=13, modifier=0, total=13))


def test_world_acts_returns_configured_event() -> None:
    cid = uuid4()
    event = _propose(cid, amount=5)
    host = ProseHost(world_event=event)
    assert host.world_acts() is event


def test_world_acts_defaults_to_none() -> None:
    assert ProseHost().world_acts() is None
