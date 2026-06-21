"""DiscordHost for the Discord host (issue #60): dispatch + the full reactive round-trip."""

import asyncio
import random
from uuid import UUID, uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.host import DiscordHost
from face_dancer.hosts.discord.transport import FakeTransport, InboundMessage
from face_dancer.membrane import NullModelGateway
from face_dancer.protocol import ApplyDelta, Delta, EffectOp, ProposeDelta, RequestRoll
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
