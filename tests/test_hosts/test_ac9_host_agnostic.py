"""AC9: one bundle plays a full turn against two hosts unchanged; only outcomes differ."""

from uuid import uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts import ProseHost, StructuredHost, build_loop, play_turn
from face_dancer.membrane import NullModelGateway
from face_dancer.protocol import Delta, EffectOp, Intent, ProposeDelta
from face_dancer.rider import Clause, Rider, RiderEffect, Trigger
from face_dancer.state import DynamicState


def _fire_resistant_bundle() -> Bundle:
    """A character with HP 20 and a mechanical fire-resistance clause (SCALE 0.5)."""
    clause = Clause(
        claim="I resist fire",
        trigger=Trigger(tags=frozenset({"fire"})),
        kind="mechanical",
        source="test",
        effect=RiderEffect(op=EffectOp.SCALE, payload={"factor": 0.5}),
    )
    return Bundle(
        name="Salamander",
        state=DynamicState(hp=20, resources={"potion": 3}),
        rider=Rider(clauses=[clause]),
    )


def _use_potion(cid) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset(),
            payload={"target": "resources", "key": "potion", "amount": 1},
        ),
    )


def _incoming_fire(cid, amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _play_against(host_factory) -> tuple[int, int]:
    """Deserialize the shared bundle, build a loop identically, play one turn.

    Returns (final_hp, final_potion). The world deals 10 fire; the character first
    spends a potion. host_factory(cid_out, cid_in) supplies the configured host.
    """
    serialized = _fire_resistant_bundle().serialize()
    bundle = Bundle.deserialize(serialized)
    cid_out, cid_in = uuid4(), uuid4()
    host = host_factory(cid_out, cid_in)
    loop = build_loop(bundle, gateway=NullModelGateway())  # identical wiring for both
    play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="use_item"))
    return bundle.state.hp, bundle.state.resources["potion"]


def test_structured_host_mechanizes_fire_resistance() -> None:
    def factory(cid_out, cid_in):
        return StructuredHost(
            legal_actions=frozenset({"use_item"}),
            intent_propose=_use_potion(cid_out),
            world_event=_incoming_fire(cid_in, 10),
        )

    hp, potion = _play_against(factory)
    assert hp == 15  # 20 - (10 * 0.5): resistance mechanized
    assert potion == 2  # the outbound action committed too


def test_prose_host_takes_fire_at_full_strength() -> None:
    def factory(cid_out, cid_in):
        return ProseHost(
            intent_propose=_use_potion(cid_out),
            world_event=_incoming_fire(cid_in, 10),
        )

    hp, potion = _play_against(factory)
    assert hp == 10  # 20 - 10: prose reads the claim but cannot mechanize it
    assert potion == 2


def test_same_bundle_diverges_only_by_host_capability() -> None:
    def structured(cid_out, cid_in):
        return StructuredHost(
            legal_actions=frozenset({"use_item"}),
            intent_propose=_use_potion(cid_out),
            world_event=_incoming_fire(cid_in, 10),
        )

    def prose(cid_out, cid_in):
        return ProseHost(
            intent_propose=_use_potion(cid_out),
            world_event=_incoming_fire(cid_in, 10),
        )

    structured_hp, _ = _play_against(structured)
    prose_hp, _ = _play_against(prose)
    # Same character, same wiring, same world event — outcome differs only by host.
    assert structured_hp == 15
    assert prose_hp == 10
    assert structured_hp != prose_hp


def test_prose_host_read_the_resistance_claim_prose() -> None:
    cid_out, cid_in = uuid4(), uuid4()
    bundle = Bundle.deserialize(_fire_resistant_bundle().serialize())
    host = ProseHost(
        intent_propose=_use_potion(cid_out),
        world_event=_incoming_fire(cid_in, 10),
    )
    loop = build_loop(bundle, gateway=NullModelGateway())
    play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="use_item"))
    # It surfaced and "read" the claim prose — it just couldn't act on it mechanically.
    assert "I resist fire" in host.read_claims
