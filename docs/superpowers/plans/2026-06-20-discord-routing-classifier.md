# Discord Routing Classifier Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pure, synchronous `classify(message, *, store, character_id)` that returns a routing verdict (`StartExchange` / `DeliverToExchange` / `ReplyError` / `Ignore`) for one inbound Discord message, for issue #55.

**Architecture:** `classify` reads the message through `ingest` (#52), checks `is_addressed` (#51), and consults `ExchangeStore.get` (#54), then returns one of four frozen-dataclass verdicts. No async, no I/O, no mutation — the async shell (#60) executes the verdicts. The full module is written in Task 1; later tasks add tests grouped by behavior.

**Tech Stack:** Python 3.11+, the existing `face_dancer.hosts.discord` modules and `face_dancer.protocol`, pytest, mypy --strict, ruff.

**Spec:** `docs/superpowers/specs/2026-06-20-discord-routing-classifier-design.md`

**Environment note:** run tooling via the module form — `python -m pytest`, `python -m mypy`, `python -m ruff`. The repo uses pyenv Python 3.12. A `StrEnum` collection error means the wrong system python is in use (not a real failure); use `python -m pytest`.

---

### Task 1: The classifier (full module) + addressing-gate tests

**Files:**
- Create: `src/face_dancer/hosts/discord/router.py`
- Create: `tests/test_hosts/test_discord_router.py`

- [ ] **Step 1: Write the failing tests (test helpers + the addressing-gate rows)**

Create `tests/test_hosts/test_discord_router.py`:

```python
"""Routing classifier for the Discord host (issue #55): pure inbound-message verdicts."""

from uuid import UUID, uuid4

from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.router import (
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


def _classify(content, *, addressed, store=None):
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_hosts/test_discord_router.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'face_dancer.hosts.discord.router'`

- [ ] **Step 3: Write the full module**

Create `src/face_dancer/hosts/discord/router.py`:

```python
"""The inbound routing classifier: one pure verdict per inbound Discord message.

Pure and synchronous — it routes through ingest (#52), is_addressed (#51), and ExchangeStore.get
(#54) and returns an Action the async shell (#60) executes. It performs no I/O, mutates nothing,
spawns nothing. New exchanges require a mention; correlated follow-ups do not. A non-propose
message bearing an unknown / never-proposed delta_id is never delivered (AC P1-#5).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.ingest import Admitted, NoStructuredBlock, Rejected, ingest
from face_dancer.hosts.discord.transport import InboundMessage, is_addressed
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


def classify(message: InboundMessage, *, store: ExchangeStore, character_id: str) -> Action:
    """Decide what the host should do with one inbound Discord message. Pure; no side effects."""
    outcome = ingest(message.content)
    addressed = is_addressed(message, character_id)

    if isinstance(outcome, NoStructuredBlock):
        return Ignore()

    if isinstance(outcome, Rejected):
        return ReplyError(outcome.reason) if addressed else Ignore()

    # outcome is Admitted from here.
    assert isinstance(outcome, Admitted)
    admitted = outcome.message
    if isinstance(admitted, ProposeDelta):
        return StartExchange(admitted) if addressed else Ignore()

    # A non-propose message must correlate to a live exchange by its correlation_id.
    exchange = store.get(admitted.correlation_id)
    if exchange is not None:
        return DeliverToExchange(exchange.delta_id, admitted)
    if addressed:
        return ReplyError(f"unknown or expired exchange: {admitted.correlation_id}")
    return Ignore()
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_hosts/test_discord_router.py -q`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/router.py tests/test_hosts/test_discord_router.py
git commit -m "feat(discord-host): routing classifier + addressing-gate verdicts (#55)"
```

---

### Task 2: Malformed-block (ReplyError) tests

**Files:**
- Modify: `tests/test_hosts/test_discord_router.py`

The behavior already exists from Task 1; this task proves the `Rejected` rows of the decision table. No implementation change expected.

- [ ] **Step 1: Write the tests**

Append to `tests/test_hosts/test_discord_router.py`:

```python
def test_addressed_malformed_block_replies_error():
    action = _classify("```facedancer\n{not json\n```", addressed=True)
    assert isinstance(action, ReplyError)
    assert action.reason  # non-empty, human-readable


def test_unaddressed_malformed_block_is_ignored():
    action = _classify("```facedancer\n{not json\n```", addressed=False)
    assert isinstance(action, Ignore)
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest tests/test_hosts/test_discord_router.py -q`
Expected: PASS (6 passed)

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_router.py
git commit -m "test(discord-host): classifier surfaces invalid blocks only when addressed (#55)"
```

---

### Task 3: Correlation tests (deliver / unknown / closed)

**Files:**
- Modify: `tests/test_hosts/test_discord_router.py`

The behavior already exists from Task 1; this task proves the non-propose correlation rows, including the addressing asymmetry and the unknown-id rejection (AC P1-#5).

- [ ] **Step 1: Write the tests**

Append to `tests/test_hosts/test_discord_router.py`:

```python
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
    action = _classify(_block(_apply(delta_id)), addressed=False, store=store)
    assert isinstance(action, DeliverToExchange)
    assert action.delta_id == delta_id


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
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest tests/test_hosts/test_discord_router.py -q`
Expected: PASS (11 passed)

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_router.py
git commit -m "test(discord-host): classifier correlation incl. unknown-delta_id rejection (#55)"
```

---

### Task 4: Export and verification

**Files:**
- Modify: `src/face_dancer/hosts/discord/__init__.py`
- Modify: `tests/test_hosts/test_discord_router.py`

- [ ] **Step 1: Write the failing export test**

Append to `tests/test_hosts/test_discord_router.py`:

```python
def test_router_public_exports_available_from_package():
    from face_dancer.hosts import discord as discord_host

    names = ("classify", "StartExchange", "DeliverToExchange", "ReplyError", "Ignore", "Action")
    for name in names:
        assert hasattr(discord_host, name)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_hosts/test_discord_router.py::test_router_public_exports_available_from_package -q`
Expected: FAIL (names not found on the package)

- [ ] **Step 3: Add the exports**

Replace the entire contents of `src/face_dancer/hosts/discord/__init__.py` with:

```python
"""The Discord host: a concrete instance of the Session/Host seam over a real channel."""

from face_dancer.hosts.discord.client import DiscordTransport
from face_dancer.hosts.discord.exchange import Exchange, ExchangeStore
from face_dancer.hosts.discord.ingest import (
    BLOCK_TAG,
    Admitted,
    IngestOutcome,
    NoStructuredBlock,
    Rejected,
    ingest,
)
from face_dancer.hosts.discord.renderer import render
from face_dancer.hosts.discord.router import (
    Action,
    DeliverToExchange,
    Ignore,
    ReplyError,
    StartExchange,
    classify,
)
from face_dancer.hosts.discord.transport import (
    FakeTransport,
    InboundHandler,
    InboundMessage,
    Transport,
    is_addressed,
)

__all__ = [
    "Action",
    "Admitted",
    "BLOCK_TAG",
    "DeliverToExchange",
    "DiscordTransport",
    "Exchange",
    "ExchangeStore",
    "FakeTransport",
    "Ignore",
    "InboundHandler",
    "InboundMessage",
    "IngestOutcome",
    "NoStructuredBlock",
    "Rejected",
    "ReplyError",
    "StartExchange",
    "Transport",
    "classify",
    "ingest",
    "is_addressed",
    "render",
]
```

- [ ] **Step 4: Run the export test to verify it passes**

Run: `python -m pytest tests/test_hosts/test_discord_router.py::test_router_public_exports_available_from_package -q`
Expected: PASS

- [ ] **Step 5: Full verification**

Run: `python -m pytest -q`
Expected: PASS (all prior tests + the 12 new router tests)

Run: `python -m mypy`
Expected: `Success: no issues found`

Run: `python -m ruff check src tests && python -m ruff format --check src tests`
Expected: clean

- [ ] **Step 6: Commit**

```bash
git add src/face_dancer/hosts/discord/__init__.py tests/test_hosts/test_discord_router.py
git commit -m "feat(discord-host): export the routing classifier surface (#55)"
```

---

## Self-Review notes (for the executor)

- **Spec coverage:** all eight decision-table rows are covered — `NoStructuredBlock`→Ignore (Task 1, prose tests), `Rejected` addressed/unaddressed (Task 2), `Admitted` ProposeDelta addressed/unaddressed (Task 1), non-propose correlated/unknown/closed with the addressing asymmetry (Task 3). Exports (Task 4), mypy/ruff (Task 4). AC P1-#5 (unknown-id rejection) is Task 3.
- **Pure & synchronous:** `classify` only reads `store.get`; no mint/touch/close, no async, no I/O.
- **Type/name consistency:** `classify`, `StartExchange.propose`, `DeliverToExchange.delta_id`/`.message`, `ReplyError.reason`, `Ignore`, `Action`.
- **Note:** the full module is written in Task 1; Tasks 2–3 only add tests against already-present behavior. Do not re-edit `router.py` in those tasks unless a test reveals a real bug.
- **Out of scope (do not add):** any async, futures, DiscordSession, dispatcher, minting/spawning, posting, timeouts — those are issue #60.
