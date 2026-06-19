"""Tests for the turn harness: build_loop wires a bundle; play_turn drives one turn."""

import random
from uuid import uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts import StructuredHost, TurnRecord, build_loop, play_turn
from face_dancer.membrane import NullModelGateway
from face_dancer.protocol import Delta, EffectOp, Intent, ProposeDelta
from face_dancer.state import DynamicState


def _bundle(hp: int = 20) -> Bundle:
    return Bundle(name="Tester", state=DynamicState(hp=hp))


def _reduce_hp(cid, amount: int) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE, tags=frozenset(), payload={"target": "hp", "amount": amount}
        ),
    )


def test_build_loop_wires_the_bundle_artifacts() -> None:
    bundle = _bundle()
    gateway = NullModelGateway()
    rng = random.Random(0)
    loop = build_loop(bundle, gateway=gateway, rng=rng)
    assert loop.sheet is bundle.sheet
    assert loop.state is bundle.state
    assert loop.rider is bundle.rider
    assert loop.gateway is gateway
    assert loop.rng is rng


def test_play_turn_runs_both_directions() -> None:
    cid_out, cid_in = uuid4(), uuid4()
    bundle = _bundle(hp=20)
    host = StructuredHost(
        legal_actions=frozenset({"strike"}),
        intent_propose=_reduce_hp(cid_out, 3),
        world_event=_reduce_hp(cid_in, 5),
    )
    loop = build_loop(bundle, gateway=NullModelGateway())
    record = play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="strike"))
    assert isinstance(record, TurnRecord)
    assert record.outbound.result is bundle.state  # shared mutable state
    assert record.inbound is not None
    assert record.inbound.result is bundle.state
    assert record.outbound.result.hp == 12  # 20 - 3 (outbound) - 5 (inbound)
    assert record.inbound.result.hp == 12


def test_play_turn_with_no_world_event_yields_none_inbound() -> None:
    cid = uuid4()
    bundle = _bundle(hp=20)
    host = StructuredHost(
        legal_actions=frozenset({"wait"}),
        intent_propose=_reduce_hp(cid, 1),
        world_event=None,
    )
    loop = build_loop(bundle, gateway=NullModelGateway())
    record = play_turn(loop, host, intent=Intent(correlation_id=cid, action="wait"))
    assert record.outbound.result.hp == 19
    assert record.inbound is None
