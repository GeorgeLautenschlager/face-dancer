# Discord transport adapter + mention addressing (issue #51)

**Date:** 2026-06-20
**Issue:** #51 (Phase 1, issue A)
**Parent:** Brief B decomposition — `docs/superpowers/specs/2026-06-20-discord-host-decomposition-design.md`
**Executor:** Sonnet subagent (budget approved for this issue; overrides the local-Blueberry default).

## 1. Purpose

Give the Discord host a transport seam: a swappable boundary over which it receives
channel messages and posts prose, plus the pure predicate that decides whether a message
addresses this character. This is the repo's first async surface. It establishes the
*loop-side* contract only — the synchronous-core-to-async-edge bridge belongs to #55 (C2),
and this issue must not preclude it.

This issue is deliberately small. It delivers a tested in-memory transport and a thin,
integration-only real client behind the same boundary; nothing downstream (ingest, exchange
state, rendering, adjudication) is in scope.

## 2. Boundary it follows

The membrane's `ModelGateway` → `NullModelGateway` / `ModelCallRecorder` is the precedent: a
`Protocol`, an in-memory implementation that tests drive, and a real implementation behind the
same interface. `Transport` mirrors that shape exactly.

## 3. Decisions (settled during brainstorming)

- **Inbound delivery is a push handler.** The transport invokes one host-registered
  `async def handle(msg)` per channel message. Maps directly onto `discord.py`'s `on_message`
  event and feeds C2's dispatcher with no intermediate buffer.
- **Addressing: signal here, gate in C2.** The transport delivers *every* channel message with
  a normalized `mentions` set; a pure `is_addressed` predicate is unit-tested here. The
  act-vs-ignore decision lives in C2's dispatcher, alongside `delta_id` correlation, so an
  un-mentioned mid-exchange follow-up (e.g. the DM's roll-result line) is not dropped. The
  end-to-end "unaddressed chatter does not trigger the character" assertion lives in the
  acceptance suite (#56, E).
- **Real client now, integration-only.** Ship the `Transport` Protocol + a fully unit-tested
  `FakeTransport`, *and* a thin real `DiscordTransport` behind the same boundary.
  `discord.py` is a new optional dependency; its import is guarded so the package imports
  without it, and the real client is excluded from CI (no live token).

## 4. Layout

New subpackage `src/face_dancer/hosts/discord/` (the concrete host grows here across #52–#56):

- `transport.py` — `InboundMessage`, `InboundHandler`, `Transport` Protocol, `is_addressed`,
  `FakeTransport`.
- `client.py` — `DiscordTransport`, the thin real adapter (guarded `import discord`).
- `__init__.py` — exports the public names.

Tests: `tests/hosts/discord/test_transport.py`.

Note on the package name: internal modules always reference the third-party library by its
absolute name (`import discord`) and this subpackage by its full path
(`face_dancer.hosts.discord`); there is no bare `import discord` that intends the subpackage, so
no shadowing occurs.

## 5. Interfaces

```python
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class InboundMessage:
    message_id: str           # transport-native id, normalized to str
    channel_id: str
    author_id: str
    content: str              # raw text; tagged-block extraction is #52's job
    mentions: frozenset[str]  # transport ids mentioned in this message
    created_at: float         # epoch seconds; C1 orders interleaved messages by this


InboundHandler = Callable[[InboundMessage], Awaitable[None]]


class Transport(Protocol):
    def subscribe(self, handler: InboundHandler) -> None: ...
    async def send(self, text: str) -> str: ...   # posts prose, returns the new message_id


def is_addressed(message: InboundMessage, character_id: str) -> bool:
    return character_id in message.mentions
```

- One `Transport` instance serves one channel for v0 (multi-channel deferred with
  multi-character orchestration).
- `subscribe` registers the single push handler C2 will own. C2 subscribes exactly once, so a
  second registration is a programmer error: `subscribe` raises (e.g. `RuntimeError`) if a
  handler is already registered. This surfaces the bug rather than silently dropping a handler.
- `send` returns the posted message's id so callers can later correlate/thread.

## 6. Components

### FakeTransport (the tested surface)
- State: `sent: list[str]` (captured outbound text), the registered handler, a monotonic
  counter for synthetic message ids.
- `subscribe(handler)` — stores the handler.
- `async def send(text) -> str` — appends `text` to `sent`, returns a synthetic id
  (e.g. `"fake-1"`, `"fake-2"`).
- `async def deliver(msg: InboundMessage) -> None` — test helper; invokes the registered
  handler with `msg`, simulating an inbound channel message. Delivering with no subscriber is a
  test bug; assert/raise a clear error.

### DiscordTransport (thin, integration-only)
- Constructed with a `discord.py` client, a channel id, and the bot's user id.
- Wires the client's `on_message` event: builds an `InboundMessage` from the discord message
  (map `message.mentions` → a `frozenset` of stringified user ids; `created_at` → epoch
  seconds), then awaits the registered handler.
- `async def send(text)` — `await channel.send(text)`; returns `str(message.id)`.
- `import discord` is guarded (module-level try/except or a deferred import in `__init__`) so
  `face_dancer.hosts.discord` imports cleanly when `discord.py` is absent.
- Not exercised in CI; a docstring notes it requires the `[discord]` extra and a live client.

## 7. Dependency

Add an optional extra to `pyproject.toml`:

```toml
[project.optional-dependencies]
discord = ["discord.py>=2"]
```

Core dependencies stay `pydantic>=2` only; `discord.py` is pulled in only by the `[discord]`
extra.

## 8. Tests (no live Discord)

1. **FakeTransport round-trip** — `subscribe` a handler, `deliver` an `InboundMessage`, assert
   the handler received exactly that message; `send` two strings, assert `sent` captured both
   and the returned ids are distinct.
2. **deliver without subscriber** — raises a clear error.
3. **double-subscribe raises** — a second `subscribe` while a handler is registered raises, per §5.
4. **`is_addressed` truth table** — character id present in `mentions` → True; absent → False;
   present among several mentions → True; empty `mentions` → False.

All async tests run under the repo's test runner; add `pytest-asyncio` to the `dev` extra if
not already present (the suite has no async tests today).

## 9. Out of scope (named to prevent scope creep)

- Tagged-block / structured parsing — #52 (B).
- Any `Session` / `adjudicate_*` wiring and the sync↔async bridge — #55 (C2).
- Outbound prose rendering — #53 (D).
- `delta_id` minting, exchange tracking, correlation, timeouts — #54 (C1).
- Live-Discord integration testing, secrets/token handling, bot lifecycle/reconnect.

## 10. Acceptance

- `Transport`, `InboundMessage`, `InboundHandler`, `is_addressed`, `FakeTransport` exported from
  `face_dancer.hosts.discord`.
- `FakeTransport` passes the §8 tests; `is_addressed` passes its truth table.
- `DiscordTransport` exists behind the boundary; the package imports with `discord.py` absent.
- `mypy --strict` and `ruff` clean; new `[discord]` extra declared.
