"""DiscordSession for the Discord host (issue #60): adjudicate_* over a fake channel."""

from uuid import uuid4

import pytest

from face_dancer.hosts.discord.session import DiscordSession, ExchangeAbandoned, SessionError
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


class _FakeChannel:
    def __init__(self, reply=None, *, abandon=False):
        self.posts = []
        self._reply = reply
        self._abandon = abandon

    def post(self, text):
        self.posts.append(text)

    def await_reply(self, timeout):
        if self._abandon:
            raise ExchangeAbandoned("timed out")
        assert self._reply is not None
        return self._reply


def _session(channel):
    return DiscordSession(channel=channel, speaker="Markus", timeout=1.0)


def _propose():
    return ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 10}),
    )


def _contest():
    return Contest(
        correlation_id=uuid4(),
        claims=[Claim(claim="I resist", effect=ClaimEffect(op=EffectOp.GRANT_SAVE))],
    )


def _request():
    return RequestRoll(correlation_id=uuid4(), kind="dexterity_save", dc=15)


def _apply():
    return ApplyDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset(), payload={"amount": 1}),
    )


def _roll():
    return RollResult(correlation_id=uuid4(), natural=10, modifier=2, total=12)


def test_adjudicate_propose_posts_contest_and_returns_request_roll():
    request = _request()
    channel = _FakeChannel(reply=request)
    result = _session(channel).adjudicate_propose(_propose(), _contest())
    assert result == request
    assert "Markus contests:" in channel.posts[0]


def test_adjudicate_propose_with_no_contest_posts_no_objection():
    apply_msg = _apply()
    channel = _FakeChannel(reply=apply_msg)
    result = _session(channel).adjudicate_propose(_propose(), None)
    assert result == apply_msg
    assert channel.posts[0] == "Markus raises no objection."


def test_adjudicate_propose_wrong_reply_type_raises():
    channel = _FakeChannel(reply=_roll())  # RollResult is neither RequestRoll nor ApplyDelta
    with pytest.raises(SessionError):
        _session(channel).adjudicate_propose(_propose(), _contest())


def test_adjudicate_roll_posts_result_and_returns_apply():
    apply_msg = _apply()
    channel = _FakeChannel(reply=apply_msg)
    result = _session(channel).adjudicate_roll(_roll())
    assert result == apply_msg
    assert "Markus rolls 12 (natural 10 + 2)." in channel.posts[0]


def test_adjudicate_roll_wrong_reply_type_raises():
    channel = _FakeChannel(reply=_request())
    with pytest.raises(SessionError):
        _session(channel).adjudicate_roll(_roll())


def test_adjudicate_intent_raises_not_implemented():
    with pytest.raises(NotImplementedError):
        _session(_FakeChannel()).adjudicate_intent(Intent(correlation_id=uuid4(), action="strike"))


def test_await_reply_abandoned_propagates():
    with pytest.raises(ExchangeAbandoned):
        _session(_FakeChannel(abandon=True)).adjudicate_roll(_roll())
