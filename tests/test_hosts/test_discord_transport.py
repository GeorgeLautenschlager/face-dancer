"""Transport boundary for the Discord host (issue #51): fake transport + addressing."""

from face_dancer.hosts.discord.transport import InboundMessage, is_addressed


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
