"""End-to-end: a GRANT_SAVE clause drives the full spine (loop -> roll -> save) via play_turn.

The host unit tests cover the roll pair in isolation; these drive it through
ResolutionLoop + play_turn with a real seeded roll(), proving the structured host
exercises the whole spine the spec claims it does. With random.Random(0) the natural
d20 is 13, so a +3 dexterity_save sheet modifier clears DC 15 (total 16, save passes ->
half damage) while a bare sheet does not (total 13, save fails -> full damage).
"""

import random
from uuid import uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts import StructuredHost, build_loop, play_turn
from face_dancer.membrane import NullModelGateway
from face_dancer.protocol import Delta, EffectOp, Intent, ProposeDelta
from face_dancer.rider import Clause, Rider, RiderEffect, Trigger
from face_dancer.sheet import Sheet
from face_dancer.state import DynamicState


def _grant_save_bundle(*, sheet: Sheet) -> Bundle:
    """HP 20, a mechanical clause that grants a dexterity save against fire."""
    clause = Clause(
        claim="fire lets me dive for cover, grant a save",
        trigger=Trigger(tags=frozenset({"fire"})),
        kind="mechanical",
        source="test",
        effect=RiderEffect(op=EffectOp.GRANT_SAVE, payload={"kind": "dexterity_save"}),
    )
    return Bundle(
        name="Tumbler",
        sheet=sheet,
        state=DynamicState(hp=20, resources={"potion": 3}),
        rider=Rider(clauses=[clause]),
    )


def _use_potion(cid: object) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset(),
            payload={"target": "resources", "key": "potion", "amount": 1},
        ),
    )


def _incoming_fire(cid: object, amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _play(sheet: Sheet) -> int:
    """Spend a potion, then take 10 fire that grants a save; return final HP.

    The outbound potion-use is uncontested (untagged) and rolls nothing, so the
    inbound fire's save is the first and only rng draw (natural 13 under seed 0).
    """
    bundle = _grant_save_bundle(sheet=sheet)
    cid_out, cid_in = uuid4(), uuid4()
    host = StructuredHost(
        legal_actions=frozenset({"use_item"}),
        intent_propose=_use_potion(cid_out),
        world_event=_incoming_fire(cid_in, 10),
        save_dc=15,
    )
    loop = build_loop(bundle, gateway=NullModelGateway(), rng=random.Random(0))
    play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="use_item"))
    return bundle.state.hp


def test_grant_save_through_the_loop_halves_on_a_passed_save() -> None:
    # +3 dexterity_save: natural 13 + 3 = 16 >= DC 15 -> save passes -> 10 // 2 = 5
    hp = _play(Sheet(modifiers={"dexterity_save": 3}))
    assert hp == 15  # 20 - 5


def test_grant_save_through_the_loop_keeps_full_on_a_failed_save() -> None:
    # bare sheet: natural 13 + 0 = 13 < DC 15 -> save fails -> full 10
    hp = _play(Sheet())
    assert hp == 10  # 20 - 10
