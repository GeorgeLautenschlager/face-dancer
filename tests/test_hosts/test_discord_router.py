"""Routing classifier for the Discord host (issue #55): pure inbound-message verdicts."""

from uuid import UUID, uuid4

from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.router import (
    Action,
    DeliverToExchange,
    Ignore,
    ReplyError,
    StartExchange,
    classify,
)
from face_dancer.hosts.discord.transport import InboundMessage
from face_dancer.protocol import ApplyDelta, Delta, EffectOp, Message, ProposeDelta

CHAR = "char-1"


def _inbound(content: str, *, addressed: bool) -> InboundMessage:
    return InboundMessage(
        message_id="m1",
        channel_id="c1",
        author_id="dm",
        content=content,
        mentions=frozenset({CHAR}) if addressed else frozenset(),
        created_at=0.0,
    )


def _block(message: Message) -> str:
    return f"```facedancer\n{message.model_dump_json()}\n```"


def _propose() -> ProposeDelta:
    return ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 5}),
    )


def _apply(correlation_id: UUID) -> ApplyDelta:
    return ApplyDelta(
        correlation_id=correlation_id,
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 5}),
    )


def _store_with_open(delta_id: UUID) -> ExchangeStore:
    store = ExchangeStore(ttl_seconds=100, mint=lambda: delta_id)
    store.open()
    return store


def _classify(content: str, *, addressed: bool, store: ExchangeStore | None = None) -> Action:
    store = store if store is not None else ExchangeStore(ttl_seconds=100)
    return classify(_inbound(content, addressed=addressed), store=store, character_id=CHAR)


def test_unaddressed_prose_is_ignored():
    assert isinstance(_classify("hello there", addressed=False), Ignore)


def test_addressed_prose_is_ignored():
    assert isinstance(_classify("hey char", addressed=True), Ignore)


def test_addressed_propose_starts_an_exchange():
    propose = _propose()
    action = _classify(_block(propose), addressed=True)
    assert isinstance(action, StartExchange)
    assert action.propose == propose


def test_unaddressed_propose_is_ignored():
    assert isinstance(_classify(_block(_propose()), addressed=False), Ignore)


def test_addressed_malformed_block_replies_error():
    action = _classify("```facedancer\n{not json\n```", addressed=True)
    assert isinstance(action, ReplyError)
    assert action.reason  # non-empty, human-readable


def test_unaddressed_malformed_block_is_ignored():
    action = _classify("```facedancer\n{not json\n```", addressed=False)
    assert isinstance(action, Ignore)


def test_correlated_non_propose_delivers_when_addressed():
    delta_id = UUID(int=1)
    store = _store_with_open(delta_id)
    apply_msg = _apply(delta_id)
    action = _classify(_block(apply_msg), addressed=True, store=store)
    assert isinstance(action, DeliverToExchange)
    assert action.delta_id == delta_id
    assert action.message == apply_msg


def test_correlated_non_propose_delivers_even_when_unaddressed():
    delta_id = UUID(int=1)
    store = _store_with_open(delta_id)
    apply_msg = _apply(delta_id)
    action = _classify(_block(apply_msg), addressed=False, store=store)
    assert isinstance(action, DeliverToExchange)
    assert action.delta_id == delta_id
    assert action.message == apply_msg


def test_addressed_apply_with_unknown_exchange_replies_error():
    unknown = UUID(int=99)
    action = _classify(_block(_apply(unknown)), addressed=True)
    assert isinstance(action, ReplyError)
    assert str(unknown) in action.reason


def test_unaddressed_apply_with_unknown_exchange_is_ignored():
    action = _classify(_block(_apply(UUID(int=99))), addressed=False)
    assert isinstance(action, Ignore)


def test_closed_exchange_is_treated_as_unknown():
    delta_id = UUID(int=1)
    store = _store_with_open(delta_id)
    store.close(delta_id)
    action = _classify(_block(_apply(delta_id)), addressed=True, store=store)
    assert isinstance(action, ReplyError)


def test_closed_exchange_unaddressed_is_ignored():
    delta_id = UUID(int=1)
    store = _store_with_open(delta_id)
    store.close(delta_id)
    action = _classify(_block(_apply(delta_id)), addressed=False, store=store)
    assert isinstance(action, Ignore)


def test_router_public_exports_available_from_package():
    from face_dancer.hosts import discord as discord_host

    names = ("classify", "StartExchange", "DeliverToExchange", "ReplyError", "Ignore", "Action")
    for name in names:
        assert hasattr(discord_host, name)
