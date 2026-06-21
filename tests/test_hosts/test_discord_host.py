"""DiscordHost for the Discord host (issue #60): dispatch + the full reactive round-trip."""

import asyncio
import random
from uuid import UUID, uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.host import DiscordHost
from face_dancer.hosts.discord.transport import FakeTransport, InboundMessage
from face_dancer.membrane import NullModelGateway
from face_dancer.protocol import ApplyDelta, Delta, EffectOp, ProposeDelta, RequestRoll, RollResult
from face_dancer.rider import Clause, Rider, RiderEffect, Trigger
from face_dancer.sheet import Sheet
from face_dancer.state import DynamicState

CHAR = "char-1"
DELTA = UUID(int=7)


def _bundle() -> Bundle:
    clause = Clause(
        claim="fire lets me dive for cover, grant a save",
        trigger=Trigger(tags=frozenset({"fire"})),
        kind="mechanical",
        source="test",
        effect=RiderEffect(op=EffectOp.GRANT_SAVE, payload={"kind": "dexterity_save"}),
    )
    return Bundle(
        name="Tumbler",
        sheet=Sheet(modifiers={"dexterity_save": 3}),
        state=DynamicState(hp=20, resources={"potion": 3}),
        rider=Rider(clauses=[clause]),
    )


def _inbound(content: str, *, addressed: bool) -> InboundMessage:
    return InboundMessage(
        message_id=uuid4().hex,
        channel_id="c1",
        author_id="dm",
        content=content,
        mentions=frozenset({CHAR}) if addressed else frozenset(),
        created_at=0.0,
    )


def _block(message) -> str:
    return f"```facedancer\n{message.model_dump_json()}\n```"


def _apply(correlation_id, amount: int = 5) -> ApplyDelta:
    return ApplyDelta(
        correlation_id=correlation_id,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _host(transport, *, store=None, rng=None) -> DiscordHost:
    return DiscordHost(
        transport=transport,
        bundle=_bundle(),
        gateway=NullModelGateway(),
        store=store if store is not None else ExchangeStore(ttl_seconds=60),
        character_id=CHAR,
        timeout=5.0,
        rng=rng,
    )


async def test_dispatch_posts_error_for_unknown_exchange():
    transport = FakeTransport()
    host = _host(transport)
    host.start()
    await transport.deliver(_inbound(_block(_apply(uuid4())), addressed=True))
    assert any("unknown or expired exchange" in sent for sent in transport.sent)


async def test_dispatch_ignores_unaddressed_chatter():
    transport = FakeTransport()
    host = _host(transport)
    host.start()
    await transport.deliver(_inbound("just chatting in the channel", addressed=False))
    assert transport.sent == []


async def _until(predicate, *, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met within timeout")
        await asyncio.sleep(0.01)


async def test_full_reactive_round_trip_over_discord():
    transport = FakeTransport()
    bundle = _bundle()
    store = ExchangeStore(ttl_seconds=60, mint=lambda: DELTA)
    host = DiscordHost(
        transport=transport,
        bundle=bundle,
        gateway=NullModelGateway(),
        store=store,
        character_id=CHAR,
        timeout=5.0,
        rng=random.Random(0),
    )
    host.start()

    # 1. DM proposes 10 fire damage (addressed). Host mints DELTA; the character auto-contests.
    fire = ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": 10},
        ),
    )
    await transport.deliver(_inbound(_block(fire), addressed=True))
    await _until(lambda: len(transport.sent) >= 1)
    assert "saving throw" in transport.sent[0]
    assert str(DELTA) in transport.sent[0]  # the delta_id is surfaced for the DM to echo

    # 2. DM requests a dexterity save, carrying the minted delta_id. The character rolls.
    request = RequestRoll(correlation_id=DELTA, kind="dexterity_save", dc=15)
    await transport.deliver(_inbound(_block(request), addressed=False))
    await _until(lambda: len(transport.sent) >= 2)
    assert "rolls 16 (natural 13 + 3)" in transport.sent[1]

    # 3. The save passed (16 >= 15); the DM applies the halved 5 damage with the same delta_id.
    await transport.deliver(_inbound(_block(_apply(DELTA, amount=5)), addressed=False))
    await _until(lambda: store.get(DELTA) is None)  # the exchange closes on completion

    assert bundle.state.hp == 15  # 20 - 5, proving the interleaved round-trip applied correctly


async def test_dispatch_posts_error_when_the_dm_replies_with_the_wrong_type():
    transport = FakeTransport()
    store = ExchangeStore(ttl_seconds=60, mint=lambda: DELTA)
    host = _host(transport, store=store, rng=random.Random(0))
    host.start()

    fire = ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": 10},
        ),
    )
    await transport.deliver(_inbound(_block(fire), addressed=True))
    await _until(lambda: len(transport.sent) >= 1)  # the contest is posted

    # The DM replies with a roll_result (neither request_roll nor apply_delta) -> SessionError.
    bad = RollResult(correlation_id=DELTA, natural=10, modifier=0, total=10)
    await transport.deliver(_inbound(_block(bad), addressed=False))
    await _until(lambda: store.get(DELTA) is None)  # the exchange closes after the error

    assert any("could not be resolved" in sent for sent in transport.sent)


def test_async_shell_exports_available_from_package():
    from face_dancer.hosts import discord as discord_host

    names = (
        "DiscordHost",
        "DiscordSession",
        "ExchangeChannel",
        "SessionError",
        "ExchangeAbandoned",
        "Waiters",
    )
    for name in names:
        assert hasattr(discord_host, name)
