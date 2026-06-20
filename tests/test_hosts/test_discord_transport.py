"""Transport boundary for the Discord host (issue #51): fake transport + addressing."""

import pytest

from face_dancer.hosts.discord.transport import FakeTransport, InboundMessage, is_addressed


def _msg(*, mentions: frozenset[str]) -> InboundMessage:
    return InboundMessage(
        message_id="m1",
        channel_id="c1",
        author_id="dm",
        content="hello",
        mentions=mentions,
        created_at=0.0,
    )


def test_is_addressed_true_when_character_mentioned():
    assert is_addressed(_msg(mentions=frozenset({"char-1"})), "char-1") is True


def test_is_addressed_false_when_not_mentioned():
    assert is_addressed(_msg(mentions=frozenset({"someone-else"})), "char-1") is False


def test_is_addressed_true_among_several_mentions():
    msg = _msg(mentions=frozenset({"a", "char-1", "b"}))
    assert is_addressed(msg, "char-1") is True


def test_is_addressed_false_with_no_mentions():
    assert is_addressed(_msg(mentions=frozenset()), "char-1") is False


async def test_fake_transport_delivers_inbound_to_subscriber():
    transport = FakeTransport()
    received: list[InboundMessage] = []

    async def handler(msg: InboundMessage) -> None:
        received.append(msg)

    transport.subscribe(handler)
    msg = _msg(mentions=frozenset({"char-1"}))
    await transport.deliver(msg)

    assert received == [msg]


async def test_fake_transport_captures_sent_with_distinct_ids():
    transport = FakeTransport()
    id1 = await transport.send("first")
    id2 = await transport.send("second")

    assert transport.sent == ["first", "second"]
    assert id1 != id2


async def test_fake_transport_deliver_without_subscriber_raises():
    transport = FakeTransport()
    with pytest.raises(RuntimeError):
        await transport.deliver(_msg(mentions=frozenset()))


async def test_fake_transport_send_without_subscriber_is_allowed():
    # Outbound is independent of subscription; posting prose needs no handler.
    transport = FakeTransport()
    sent_id = await transport.send("hello")

    assert transport.sent == ["hello"]
    assert sent_id == "fake-1"


def test_fake_transport_double_subscribe_raises():
    transport = FakeTransport()

    async def handler(msg: InboundMessage) -> None: ...

    transport.subscribe(handler)
    with pytest.raises(RuntimeError):
        transport.subscribe(handler)


def test_public_exports_available_from_package():
    from face_dancer.hosts import discord as discord_host

    assert hasattr(discord_host, "InboundMessage")
    assert hasattr(discord_host, "InboundHandler")
    assert hasattr(discord_host, "Transport")
    assert hasattr(discord_host, "FakeTransport")
    assert hasattr(discord_host, "DiscordTransport")
    assert hasattr(discord_host, "is_addressed")


def test_discord_transport_importable_without_discord_installed():
    # The package and the real-client symbol import even when discord.py is absent;
    # discord is referenced only via TYPE_CHECKING and the caller-supplied client.
    from face_dancer.hosts.discord import DiscordTransport

    assert isinstance(DiscordTransport, type)
