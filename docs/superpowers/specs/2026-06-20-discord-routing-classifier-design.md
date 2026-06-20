# Routing classifier (issue #55)

**Date:** 2026-06-20
**Issue:** #55 (Phase 1, issue C2a — the pure half of the original C2)
**Parent:** Brief B decomposition — `docs/superpowers/specs/2026-06-20-discord-host-decomposition-design.md`
**Executor:** local Pi subagent (Blueberry, qwen3.6-35b-a3b) via local-subagent-driven-development.

## 1. Why this is its own issue

The original C2 ("async Session adapter + inbound dispatcher") bundled two very different things:
a *routing decision* (which is pure and exhaustively testable) and an *async mechanism* (worker
threads, futures, `run_coroutine_threadsafe` — irreducibly hard). They are split so the pure
brain ships and is reviewed on its own, and the async shell (a separate follow-on issue) merely
executes this classifier's verdicts. This issue is the pure brain.

## 2. Purpose

Decide what the host should do with one inbound Discord message, as a pure synchronous function.
It routes *through* the pieces already built — `ingest` (#52), `is_addressed` (#51), and
`ExchangeStore.get` (#54) — and returns a verdict. It performs no I/O, mutates nothing, spawns
nothing.

## 3. Interface

```python
from dataclasses import dataclass
from uuid import UUID

from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.transport import InboundMessage
from face_dancer.protocol import Message, ProposeDelta


@dataclass(frozen=True)
class StartExchange:
    """An addressed propose_delta begins a new exchange; the shell mints + spawns."""

    propose: ProposeDelta


@dataclass(frozen=True)
class DeliverToExchange:
    """A correlated follow-up for a live exchange; the shell resolves that exchange's waiter."""

    delta_id: UUID
    message: Message


@dataclass(frozen=True)
class ReplyError:
    """Post a human-readable error/notice to the channel."""

    reason: str


@dataclass(frozen=True)
class Ignore:
    """Do nothing."""


Action = StartExchange | DeliverToExchange | ReplyError | Ignore


def classify(message: InboundMessage, *, store: ExchangeStore, character_id: str) -> Action: ...
```

`classify` is pure: it reads `message.content` through `ingest`, checks addressing via
`is_addressed`, and looks up `store.get(...)` (a read, no mutation). It returns an `Action`; it
does not mint, touch, close, post, or spawn — those are the shell's.

## 4. Decision table

Let `outcome = ingest(message.content)` and `addressed = is_addressed(message, character_id)`.

| `outcome` | `addressed` | live exchange for `correlation_id`? | verdict |
|-----------|-------------|-------------------------------------|---------|
| `NoStructuredBlock` | any | — | `Ignore()` |
| `Rejected(reason)` | `True` | — | `ReplyError(reason)` |
| `Rejected(reason)` | `False` | — | `Ignore()` |
| `Admitted`, msg is `ProposeDelta` | `True` | — | `StartExchange(msg)` |
| `Admitted`, msg is `ProposeDelta` | `False` | — | `Ignore()` |
| `Admitted`, msg is non-propose | — | yes (`store.get(msg.correlation_id)` is not None) | `DeliverToExchange(delta_id, msg)` |
| `Admitted`, msg is non-propose | `True` | no | `ReplyError("unknown or expired exchange: {correlation_id}")` |
| `Admitted`, msg is non-propose | `False` | no | `Ignore()` |

The `delta_id` in `DeliverToExchange` is the found exchange's `delta_id` (equivalently
`msg.correlation_id`).

"Non-propose" means any admitted `Message` that is not a `ProposeDelta`: `ApplyDelta`,
`RequestRoll`, `RollResult`, `Contest`, `Intent`.

## 5. Behaviors this encodes (and why)

- **New exchanges require a mention; correlated follow-ups do not.** A `ProposeDelta` only starts
  an exchange when addressed — the character is invoked explicitly, never barges in. But a
  non-propose that correlates to a live exchange is delivered regardless of addressing, because
  the DM's mid-exchange follow-up (roll request, apply) may not re-mention the bot. This is the
  "signal here, gate in C2" contract from #51 finally being enforced.
- **An `apply_delta` (or any non-propose) bearing an unknown / never-proposed / expired
  `delta_id` is never delivered** (AC P1-#5). "Not applied" holds whether the verdict is
  `ReplyError` (addressed — the DM gets told) or `Ignore` (unaddressed — silent, no channel
  spam). `store.get` returning `None` is exactly this case.
- **Prose is ignored in phase 1.** `NoStructuredBlock` yields `Ignore()` whether or not the
  message is addressed; the prose branch is where phase 2 will route to the parser. Silence now
  avoids the table-lawyer spam the brief warns about.
- **The classifier is direction-agnostic.** It routes any correlated non-propose to its exchange
  without checking whether that message type makes sense at the exchange's current step. The
  shell's `DiscordSession` enforces what each await-point expects (e.g. `adjudicate_propose`
  expects a `RequestRoll` or `ApplyDelta`); keeping that out of the classifier keeps it pure and
  small.

## 6. Layout

- Create: `src/face_dancer/hosts/discord/router.py` — the four `Action` dataclasses, the `Action`
  alias, and `classify`.
- Modify: `src/face_dancer/hosts/discord/__init__.py` — export `classify`, `StartExchange`,
  `DeliverToExchange`, `ReplyError`, `Ignore`, `Action`.
- Test: `tests/test_hosts/test_discord_router.py`.

## 7. Tests (synchronous; real ExchangeStore with an injected minter)

One per decision-table row, plus correlation specifics. A small helper builds an `InboundMessage`
with a given `content` and `mentions`, and another wraps a protocol message into a `facedancer`
block via `model_dump_json()`.

1. Unaddressed plain prose → `Ignore`.
2. Addressed plain prose → `Ignore`.
3. Addressed malformed block (e.g. broken JSON) → `ReplyError` with a non-empty reason.
4. Unaddressed malformed block → `Ignore`.
5. Addressed valid `propose_delta` → `StartExchange` whose `.propose` is that `ProposeDelta`.
6. Unaddressed valid `propose_delta` → `Ignore`.
7. A non-propose (e.g. `apply_delta`) whose `correlation_id` matches an exchange `open()`ed in the
   store → `DeliverToExchange` with that `delta_id` and the message. (Works whether or not the
   message is addressed — assert both.)
8. Addressed `apply_delta` whose `correlation_id` matches no live exchange → `ReplyError` whose
   reason mentions the unknown id.
9. Unaddressed `apply_delta` with an unknown `correlation_id` → `Ignore`.
10. A non-propose correlating to an exchange that was `open()`ed then `close()`d → `ReplyError`
    (addressed) / `Ignore` (unaddressed) — i.e. a closed exchange is "unknown" to `get`.

To make a correlated message in tests: `open()` an exchange in the store (with an injected minter
so its `delta_id` is known), then build the non-propose message with `correlation_id=that id`.

## 8. Out of scope (the async-shell issue)

- Threading, asyncio, futures, `run_coroutine_threadsafe` — all the async mechanism.
- `DiscordSession`, the dispatcher, the waiter registry.
- Minting / `touch` / `close` / spawning workers / posting / per-await timeouts. The classifier
  only *reads* `store.get`; the shell performs every mutation and side effect.
- Rendering (#53) and transport posting (#51) — invoked by the shell, not here.

## 9. Acceptance

- `classify` and the `Action` types exported from `face_dancer.hosts.discord`.
- Every §7 test passes; the decision table is exercised row-by-row, including the addressing
  asymmetry (new exchange needs a mention; correlated follow-up does not) and the unknown-id
  rejection (AC P1-#5).
- `mypy --strict` and `ruff` clean.
