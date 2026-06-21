"""The reply-waiter registry for the Discord host (issue #60)."""

from uuid import uuid4

import pytest

from face_dancer.hosts.discord.waiters import Waiters
from face_dancer.protocol import ApplyDelta, Delta, EffectOp


def _msg(correlation_id):
    return ApplyDelta(
        correlation_id=correlation_id,
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset(), payload={"amount": 1}),
    )


def test_register_then_resolve_delivers_the_message():
    waiters = Waiters()
    cid = uuid4()
    future = waiters.register(cid)
    msg = _msg(cid)
    assert waiters.resolve(cid, msg) is True
    assert future.result(timeout=1) == msg


def test_resolve_unknown_returns_false():
    assert Waiters().resolve(uuid4(), _msg(uuid4())) is False


def test_double_register_raises():
    waiters = Waiters()
    cid = uuid4()
    waiters.register(cid)
    with pytest.raises(RuntimeError):
        waiters.register(cid)


def test_cancel_drops_the_waiter():
    waiters = Waiters()
    cid = uuid4()
    waiters.register(cid)
    waiters.cancel(cid)
    assert waiters.resolve(cid, _msg(cid)) is False


def test_cancel_absent_is_a_noop():
    Waiters().cancel(uuid4())  # must not raise
