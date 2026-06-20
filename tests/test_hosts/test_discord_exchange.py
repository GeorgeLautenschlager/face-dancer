"""In-flight exchange store for the Discord host (issue #54): minting, correlation, expiry."""

from collections.abc import Callable
from uuid import UUID

import pytest

from face_dancer.hosts.discord.exchange import ExchangeStore


class _Clock:
    """A controllable monotonic clock for deterministic expiry tests."""

    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _minter(*ids: UUID) -> Callable[[], UUID]:
    """A deterministic mint() that yields the given ids in order."""
    iterator = iter(ids)
    return lambda: next(iterator)


def test_open_registers_a_retrievable_exchange():
    store = ExchangeStore(ttl_seconds=10, now=_Clock(0.0), mint=_minter(UUID(int=1)))
    exchange = store.open()
    assert exchange.delta_id == UUID(int=1)
    assert exchange.created_at == 0.0
    assert exchange.last_activity == 0.0
    assert store.get(UUID(int=1)) == exchange


def test_two_opens_are_distinct_and_both_live():
    store = ExchangeStore(ttl_seconds=10, now=_Clock(0.0), mint=_minter(UUID(int=1), UUID(int=2)))
    first = store.open()
    second = store.open()
    assert first.delta_id != second.delta_id
    assert len(store) == 2


def test_get_unknown_returns_none():
    store = ExchangeStore(ttl_seconds=10)
    assert store.get(UUID(int=99)) is None


def test_injected_mint_is_used():
    store = ExchangeStore(ttl_seconds=10, now=_Clock(0.0), mint=_minter(UUID(int=42)))
    assert store.open().delta_id == UUID(int=42)


def test_close_removes_the_exchange():
    store = ExchangeStore(ttl_seconds=10, now=_Clock(0.0), mint=_minter(UUID(int=1)))
    exchange = store.open()
    store.close(exchange.delta_id)
    assert store.get(exchange.delta_id) is None
    assert len(store) == 0


def test_close_unknown_raises_keyerror():
    store = ExchangeStore(ttl_seconds=10)
    with pytest.raises(KeyError):
        store.close(UUID(int=99))


def test_expire_removes_and_returns_an_idle_exchange():
    clock = _Clock(0.0)
    store = ExchangeStore(ttl_seconds=10, now=clock, mint=_minter(UUID(int=1)))
    exchange = store.open()
    clock.t = 11.0
    expired = store.expire()
    assert [e.delta_id for e in expired] == [exchange.delta_id]
    assert store.get(exchange.delta_id) is None


def test_expire_leaves_a_fresh_exchange():
    clock = _Clock(0.0)
    store = ExchangeStore(ttl_seconds=10, now=clock, mint=_minter(UUID(int=1)))
    exchange = store.open()
    clock.t = 5.0
    assert store.expire() == []
    assert store.get(exchange.delta_id) is not None


def test_expire_strict_boundary_at_ttl_is_not_expired():
    clock = _Clock(0.0)
    store = ExchangeStore(ttl_seconds=10, now=clock, mint=_minter(UUID(int=1)))
    exchange = store.open()
    clock.t = 10.0  # idle == ttl is NOT expired (strict >)
    assert store.expire() == []
    assert store.get(exchange.delta_id) is not None


def test_touch_spares_an_otherwise_stale_exchange():
    clock = _Clock(0.0)
    store = ExchangeStore(ttl_seconds=10, now=clock, mint=_minter(UUID(int=1)))
    exchange = store.open()
    clock.t = 8.0
    store.touch(exchange.delta_id)
    touched = store.get(exchange.delta_id)
    assert touched is not None
    assert touched.last_activity == 8.0  # touch moved the activity clock forward
    assert touched.created_at == 0.0  # but preserved creation time
    clock.t = 15.0  # idle since touch is 7 < 10, so it survives
    assert store.expire() == []
    assert store.get(exchange.delta_id) is not None


def test_open_rejects_a_duplicate_minted_id():
    store = ExchangeStore(ttl_seconds=10, now=_Clock(0.0), mint=_minter(UUID(int=1), UUID(int=1)))
    store.open()
    with pytest.raises(ValueError):
        store.open()


def test_expire_removes_multiple_idle_and_leaves_fresh():
    clock = _Clock(0.0)
    store = ExchangeStore(
        ttl_seconds=10,
        now=clock,
        mint=_minter(UUID(int=1), UUID(int=2), UUID(int=3)),
    )
    stale_one = store.open()
    stale_two = store.open()
    fresh = store.open()
    clock.t = 9.0
    store.touch(fresh.delta_id)  # keep the third alive
    clock.t = 11.0  # stale_one/stale_two idle 11 > 10; fresh idle 2 < 10
    expired_ids = {ex.delta_id for ex in store.expire()}
    assert expired_ids == {stale_one.delta_id, stale_two.delta_id}
    assert store.get(fresh.delta_id) is not None
    assert len(store) == 1


def test_touch_unknown_raises_keyerror():
    store = ExchangeStore(ttl_seconds=10)
    with pytest.raises(KeyError):
        store.touch(UUID(int=99))


def test_exchange_types_exported_from_package():
    from face_dancer.hosts import discord as discord_host

    assert hasattr(discord_host, "Exchange")
    assert hasattr(discord_host, "ExchangeStore")
