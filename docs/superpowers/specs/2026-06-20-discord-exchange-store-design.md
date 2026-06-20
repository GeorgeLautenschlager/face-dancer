# Exchange store + delta_id minting (issue #54)

**Date:** 2026-06-20
**Issue:** #54 (Phase 1, issue C1)
**Parent:** Brief B decomposition — `docs/superpowers/specs/2026-06-20-discord-host-decomposition-design.md`
**Executor:** local Pi subagent (Blueberry, qwen3.6-35b-a3b) via local-subagent-driven-development.

## 1. Purpose

The pure, synchronous heart of the Discord host's exchange tracking. It mints `delta_id`s for
inbound exchanges, knows which are live, correlates an inbound message to the exchange it
belongs to, and expires abandoned ones. C2 (#55) wraps this with asyncio futures and the inbound
dispatcher; splitting the bookkeeping out keeps it model-free, single-threaded, and fully
test-driven, separate from the async glue.

`delta_id` is the brief's name for the protocol `correlation_id` (a `UUID` on every envelope);
the host mints it on inbound and uses it to reassemble interleaved channel messages.

## 2. Scope

In scope: minting, a live-exchange registry keyed by `delta_id`, correlation lookup, an
activity-based expiry policy, and lifecycle (open / touch / close).

Out of scope (named to prevent creep):
- asyncio futures, the inbound dispatcher, the future-based `Session` — all C2 (#55).
- Holding the `propose_delta` or accumulating an exchange's messages. "Reassembly" is just
  correlation via `get()`; the `ResolutionLoop` consumes each message through C2's future.
- Thread safety. The store is a plain synchronous structure; C2 confines all access to the
  event-loop thread.
- Rendering, posting, validation — other issues.

## 3. Determinism via injection

Following the roll engine's injected-`rng` precedent, the store takes two injected callables so
every timing and id test is exact:
- `now: Callable[[], float]` — defaults to `time.monotonic` (durations, not wall-clock).
- `mint: Callable[[], UUID]` — defaults to `uuid4`.

Tests pass a fake clock and a fixed-`UUID` minter; no real time, no random ids.

## 4. Interface

```python
import time
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID, uuid4


@dataclass(frozen=True)
class Exchange:
    """One in-flight exchange's bookkeeping. last_activity drives expiry."""

    delta_id: UUID
    created_at: float
    last_activity: float


class ExchangeStore:
    def __init__(
        self,
        *,
        ttl_seconds: float,
        now: Callable[[], float] = time.monotonic,
        mint: Callable[[], UUID] = uuid4,
    ) -> None: ...

    def open(self) -> Exchange: ...
    def get(self, delta_id: UUID) -> Exchange | None: ...
    def touch(self, delta_id: UUID) -> None: ...
    def close(self, delta_id: UUID) -> None: ...
    def expire(self) -> list[Exchange]: ...
    def __len__(self) -> int: ...
```

## 5. Behavior

- **`open()`** — mint a `delta_id` via `mint`, set `created_at = last_activity = now()`, register
  it, and return the `Exchange`. Consecutive calls yield distinct `delta_id`s, each live.
- **`get(delta_id)`** — pure lookup. Returns the current `Exchange`, or `None` if the id is
  unknown (never proposed, already closed, or already expired). The `None` path is how C2
  rejects an `apply_delta` bearing an unknown / never-proposed `delta_id` (AC P1-#5).
- **`touch(delta_id)`** — set the exchange's `last_activity` to `now()` (since `Exchange` is
  frozen, replace the stored record with `dataclasses.replace(ex, last_activity=now())`).
  Raises `KeyError` if the id is unknown.
- **`close(delta_id)`** — remove a completed exchange. Raises `KeyError` if the id is unknown.
- **`expire()`** — remove and return every live exchange where `now() - last_activity >
  ttl_seconds`. Strict `>`: an exchange whose idle time exactly equals the TTL is **not** yet
  expired. Order of the returned list is unspecified.
- **`__len__()`** — the number of live exchanges (for inspection and tests).

`touch`/`close` raise `KeyError` on an unknown id (a programmer error), deliberately distinct
from `get`, whose `None` is the expected correlation-miss the dispatcher handles routinely.

## 6. Layout

- Create: `src/face_dancer/hosts/discord/exchange.py` — `Exchange`, `ExchangeStore`.
- Modify: `src/face_dancer/hosts/discord/__init__.py` — export `Exchange`, `ExchangeStore`.
- Test: `tests/test_hosts/test_discord_exchange.py`.

## 7. Tests (synchronous, deterministic — fake clock + fixed minter)

1. `open()` returns an `Exchange` whose `delta_id` is the minted id, retrievable via `get()`.
2. Two `open()` calls yield distinct `delta_id`s; both are live; `len() == 2`.
3. `get()` on an unknown id returns `None`.
4. `close()` removes the exchange (`get()` then returns `None`); `len()` decreases.
5. `close()` on an unknown id raises `KeyError`.
6. `touch()` on an unknown id raises `KeyError`.
7. `touch()` advances `last_activity`, sparing an otherwise-stale exchange: open at t=0 with
   ttl=10; at t=8 `touch()`; at t=15 `expire()` returns `[]` and the exchange is still live
   (idle 7 < 10).
8. `expire()` removes and returns an idle exchange: open at t=0, ttl=10; at t=11 `expire()`
   returns that exchange and `get()` is then `None`.
9. `expire()` leaves a fresh exchange: open at t=0, ttl=10; at t=5 `expire()` returns `[]` and
   the exchange is still live.
10. TTL boundary is strict: open at t=0, ttl=10; at exactly t=10 `expire()` returns `[]` (idle
    == ttl is not expired).
11. The injected `mint` is used: with a fixed minter, `open().delta_id` equals the expected id.

## 8. Acceptance

- `Exchange`, `ExchangeStore` exported from `face_dancer.hosts.discord`.
- All §7 tests pass; `get()` returns `None` for unknown ids and `expire()` honors the strict TTL
  boundary.
- `mypy --strict` and `ruff` clean.
