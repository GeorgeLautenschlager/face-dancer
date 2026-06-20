# Discord Exchange Store Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pure, synchronous `ExchangeStore` that mints `delta_id`s, tracks live exchanges, correlates inbound messages, and expires abandoned ones, for issue #54.

**Architecture:** A plain dict-backed registry keyed by `delta_id` (a `UUID`). `now()` and `mint()` are injected (defaults `time.monotonic` / `uuid4`) so timing and id behavior are deterministic in tests, mirroring the roll engine's injected `rng`. No async, no futures — those are C2 (#55). The full class is written in Task 1; later tasks add tests for each behavior.

**Tech Stack:** Python 3.11+, stdlib only (`uuid`, `time`, `dataclasses`), pytest, mypy --strict, ruff.

**Spec:** `docs/superpowers/specs/2026-06-20-discord-exchange-store-design.md`

**Environment note:** run tooling via the module form — `python -m pytest`, `python -m mypy`, `python -m ruff`. The repo uses pyenv Python 3.12. A `StrEnum` collection error means the wrong system python is in use (not a real failure); use `python -m pytest`.

---

### Task 1: The ExchangeStore (full module) + open/get/len/mint tests

**Files:**
- Create: `src/face_dancer/hosts/discord/exchange.py`
- Create: `tests/test_hosts/test_discord_exchange.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_hosts/test_discord_exchange.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_hosts/test_discord_exchange.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'face_dancer.hosts.discord.exchange'`

- [ ] **Step 3: Write the full module**

Create `src/face_dancer/hosts/discord/exchange.py`:

```python
"""In-flight exchange bookkeeping: mint delta_ids, correlate inbound messages, expire abandoned.

Pure and synchronous — the model-free heart C2 (#55) wraps with asyncio futures and the inbound
dispatcher. delta_id is the protocol correlation_id; the host mints it on inbound. now and mint
are injected so timing and id behavior are deterministic in tests (mirrors the roll engine's
injected rng). Not thread-safe by design: C2 confines all access to the event-loop thread.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import UUID, uuid4


@dataclass(frozen=True)
class Exchange:
    """One in-flight exchange's bookkeeping. last_activity drives expiry."""

    delta_id: UUID
    created_at: float
    last_activity: float


class ExchangeStore:
    """A registry of live exchanges keyed by delta_id, with activity-based expiry."""

    def __init__(
        self,
        *,
        ttl_seconds: float,
        now: Callable[[], float] = time.monotonic,
        mint: Callable[[], UUID] = uuid4,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._now = now
        self._mint = mint
        self._exchanges: dict[UUID, Exchange] = {}

    def open(self) -> Exchange:
        """Mint a delta_id and register a new live exchange at the current time."""
        moment = self._now()
        exchange = Exchange(delta_id=self._mint(), created_at=moment, last_activity=moment)
        self._exchanges[exchange.delta_id] = exchange
        return exchange

    def get(self, delta_id: UUID) -> Exchange | None:
        """Return the live exchange for delta_id, or None if it is unknown."""
        return self._exchanges.get(delta_id)

    def touch(self, delta_id: UUID) -> None:
        """Reset an exchange's last_activity to now. Raises KeyError if unknown."""
        exchange = self._exchanges[delta_id]
        self._exchanges[delta_id] = replace(exchange, last_activity=self._now())

    def close(self, delta_id: UUID) -> None:
        """Remove a completed exchange. Raises KeyError if unknown."""
        del self._exchanges[delta_id]

    def expire(self) -> list[Exchange]:
        """Remove and return every exchange idle longer than ttl_seconds (strict >)."""
        moment = self._now()
        expired = [
            ex for ex in self._exchanges.values() if moment - ex.last_activity > self._ttl_seconds
        ]
        for ex in expired:
            del self._exchanges[ex.delta_id]
        return expired

    def __len__(self) -> int:
        return len(self._exchanges)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_hosts/test_discord_exchange.py -q`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/exchange.py tests/test_hosts/test_discord_exchange.py
git commit -m "feat(discord-host): ExchangeStore with minting + correlation (#54)"
```

---

### Task 2: close() tests

**Files:**
- Modify: `tests/test_hosts/test_discord_exchange.py`

The `close()` method already exists from Task 1; this task proves it. No implementation change expected.

- [ ] **Step 1: Write the tests**

Append to `tests/test_hosts/test_discord_exchange.py`:

```python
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
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest tests/test_hosts/test_discord_exchange.py -q`
Expected: PASS (6 passed)

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_exchange.py
git commit -m "test(discord-host): exchange close removes + raises on unknown (#54)"
```

---

### Task 3: expire() tests

**Files:**
- Modify: `tests/test_hosts/test_discord_exchange.py`

The `expire()` method already exists from Task 1; this task proves its idle / fresh / strict-boundary behavior.

- [ ] **Step 1: Write the tests**

Append to `tests/test_hosts/test_discord_exchange.py`:

```python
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
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest tests/test_hosts/test_discord_exchange.py -q`
Expected: PASS (9 passed)

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_exchange.py
git commit -m "test(discord-host): exchange expiry idle/fresh/strict-boundary (#54)"
```

---

### Task 4: touch() tests

**Files:**
- Modify: `tests/test_hosts/test_discord_exchange.py`

The `touch()` method already exists from Task 1; this task proves it extends the activity clock and raises on an unknown id.

- [ ] **Step 1: Write the tests**

Append to `tests/test_hosts/test_discord_exchange.py`:

```python
def test_touch_spares_an_otherwise_stale_exchange():
    clock = _Clock(0.0)
    store = ExchangeStore(ttl_seconds=10, now=clock, mint=_minter(UUID(int=1)))
    exchange = store.open()
    clock.t = 8.0
    store.touch(exchange.delta_id)
    clock.t = 15.0  # idle since touch is 7 < 10, so it survives
    assert store.expire() == []
    assert store.get(exchange.delta_id) is not None


def test_touch_unknown_raises_keyerror():
    store = ExchangeStore(ttl_seconds=10)
    with pytest.raises(KeyError):
        store.touch(UUID(int=99))
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest tests/test_hosts/test_discord_exchange.py -q`
Expected: PASS (11 passed)

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_exchange.py
git commit -m "test(discord-host): exchange touch extends activity clock (#54)"
```

---

### Task 5: Export and verification

**Files:**
- Modify: `src/face_dancer/hosts/discord/__init__.py`
- Modify: `tests/test_hosts/test_discord_exchange.py`

- [ ] **Step 1: Write the failing export test**

Append to `tests/test_hosts/test_discord_exchange.py`:

```python
def test_exchange_types_exported_from_package():
    from face_dancer.hosts import discord as discord_host

    assert hasattr(discord_host, "Exchange")
    assert hasattr(discord_host, "ExchangeStore")
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_hosts/test_discord_exchange.py::test_exchange_types_exported_from_package -q`
Expected: FAIL (names not found on the package)

- [ ] **Step 3: Add the exports**

Edit `src/face_dancer/hosts/discord/__init__.py`. Add this import alongside the existing imports:

```python
from face_dancer.hosts.discord.exchange import Exchange, ExchangeStore
```

Then add `"Exchange"` and `"ExchangeStore"` to the `__all__` list, keeping it alphabetically ordered (so they go after `"DiscordTransport"` and before `"FakeTransport"`).

- [ ] **Step 4: Run the export test to verify it passes**

Run: `python -m pytest tests/test_hosts/test_discord_exchange.py::test_exchange_types_exported_from_package -q`
Expected: PASS

- [ ] **Step 5: Full verification**

Run: `python -m pytest -q`
Expected: PASS (all prior tests + the 12 new exchange tests)

Run: `python -m mypy`
Expected: `Success: no issues found`

Run: `python -m ruff check src tests && python -m ruff format --check src tests`
Expected: clean

- [ ] **Step 6: Commit**

```bash
git add src/face_dancer/hosts/discord/__init__.py tests/test_hosts/test_discord_exchange.py
git commit -m "feat(discord-host): export Exchange + ExchangeStore (#54)"
```

---

## Self-Review notes (for the executor)

- **Spec coverage:** Exchange + ExchangeStore with open/get/__len__/mint (Task 1), close + KeyError (Task 2), expire idle/fresh/strict (Task 3), touch spares + KeyError (Task 4), exports (Task 5), mypy/ruff (Task 5). All spec §7 tests and §8 acceptance items map to a task.
- **Pure & synchronous:** no async, no futures, stdlib only.
- **Type/method names consistent:** `Exchange`, `ExchangeStore`, `open`, `get`, `touch`, `close`, `expire`, `delta_id`, `created_at`, `last_activity`, `ttl_seconds`, `now`, `mint`.
- **Note:** the full class is written in Task 1; Tasks 2–4 only add tests against already-present methods. Do not re-edit `exchange.py` in those tasks unless a test reveals a real bug.
- **Out of scope (do not add):** asyncio futures, the dispatcher, holding proposes/messages, thread locks.
