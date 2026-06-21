# Discord Async Session + Dispatcher Shell Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire the Discord host's reactive round-trip (Option A): a synchronous `ResolutionLoop` runs off the event loop in a worker thread while a `DiscordSession` posts and blocks on the DM's correlated replies, for issue #60.

**Architecture:** Three modules, built pure-first. `Waiters` is a thread-safe `delta_id → Future` registry. `DiscordSession` satisfies the resolution `Session` protocol via an injected `ExchangeChannel` seam (so it is testable without threads). `DiscordHost` is the async orchestrator: it subscribes the transport, runs `classify` (#55), spawns each exchange's `resolve_inbound` via `asyncio.to_thread`, and bridges the worker's blocking post/await to the loop through a `_LoopChannel` + `Waiters`.

**Tech Stack:** Python 3.11+ stdlib `asyncio` / `concurrent.futures` / `threading`, the existing `face_dancer` core, pytest + pytest-asyncio (`asyncio_mode = "auto"`), mypy --strict, ruff.

**Spec:** `docs/superpowers/specs/2026-06-20-discord-async-shell-design.md`

**This is the hardest issue.** Tasks 1–2 are pure/mechanical. Task 3 (the async host) and Task 4 (the full round-trip integration test) are the genuinely-async parts; transcribe the given code exactly. If a step's behavior diverges from "Expected", stop and report `BLOCKED` rather than guessing at async control flow.

**Environment note:** run tooling via the module form — `python -m pytest`, `python -m mypy`, `python -m ruff`. The repo uses pyenv Python 3.12. A `StrEnum` collection error means the wrong system python is in use; use `python -m pytest`.

---

### Task 1: The Waiters registry

**Files:**
- Create: `src/face_dancer/hosts/discord/waiters.py`
- Create: `tests/test_hosts/test_discord_waiters.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_hosts/test_discord_waiters.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_hosts/test_discord_waiters.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'face_dancer.hosts.discord.waiters'`

- [ ] **Step 3: Write the module**

Create `src/face_dancer/hosts/discord/waiters.py`:

```python
"""The reply-waiter registry: a delta_id -> Future the worker blocks on and the loop resolves.

A worker thread (running ResolutionLoop off the event loop) blocks on a Future while the
event-loop dispatcher resolves it when the DM's correlated reply arrives. concurrent.futures.Future
is thread-safe; a Lock guards the registry dict. One waiter per delta_id at a time — an exchange
awaits exactly one reply per adjudication step.
"""

from __future__ import annotations

import threading
from concurrent.futures import Future
from uuid import UUID

from face_dancer.protocol import Message


class Waiters:
    """A thread-safe registry of pending reply Futures keyed by delta_id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._waiters: dict[UUID, Future[Message]] = {}

    def register(self, delta_id: UUID) -> Future[Message]:
        """Create and store a Future for delta_id. Raise if one is already registered."""
        future: Future[Message] = Future()
        with self._lock:
            if delta_id in self._waiters:
                raise RuntimeError(f"a reply is already awaited for exchange {delta_id}")
            self._waiters[delta_id] = future
        return future

    def resolve(self, delta_id: UUID, message: Message) -> bool:
        """Deliver a reply to the waiting Future. Return False if no waiter is registered."""
        with self._lock:
            future = self._waiters.pop(delta_id, None)
        if future is None:
            return False
        future.set_result(message)
        return True

    def cancel(self, delta_id: UUID) -> None:
        """Drop a waiter (e.g. after a timeout). A no-op if none is registered."""
        with self._lock:
            self._waiters.pop(delta_id, None)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_hosts/test_discord_waiters.py -q`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/waiters.py tests/test_hosts/test_discord_waiters.py
git commit -m "feat(discord-host): thread-safe reply-waiter registry (#60)"
```

---

### Task 2: The DiscordSession (against a fake channel)

**Files:**
- Create: `src/face_dancer/hosts/discord/session.py`
- Create: `tests/test_hosts/test_discord_session.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_hosts/test_discord_session.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_hosts/test_discord_session.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'face_dancer.hosts.discord.session'`

- [ ] **Step 3: Write the module**

Create `src/face_dancer/hosts/discord/session.py`:

```python
"""The Discord Session: the host-side adjudication seam, backed by an ExchangeChannel.

Runs in the worker thread. Each adjudicate_* renders the character's outbound reply (#53), posts
it through the channel, then blocks on the DM's correlated reply and type-checks it. The channel
hides the sync<->async bridge so this is testable without threads. Phase 1 is reactive only:
adjudicate_intent raises.
"""

from __future__ import annotations

from typing import Protocol

from face_dancer.hosts.discord.renderer import render
from face_dancer.protocol import (
    ApplyDelta,
    Contest,
    Intent,
    Message,
    ProposeDelta,
    RequestRoll,
    RollResult,
)


class SessionError(Exception):
    """The DM's reply was the wrong message type for this adjudication step."""


class ExchangeAbandoned(Exception):
    """No DM reply arrived within the timeout; the exchange is abandoned."""


class ExchangeChannel(Protocol):
    """The seam DiscordSession posts through and awaits replies on (one per exchange)."""

    def post(self, text: str) -> None: ...

    def await_reply(self, timeout: float) -> Message: ...


class DiscordSession:
    """A Session backed by an ExchangeChannel. Satisfies the resolution Session protocol."""

    def __init__(self, *, channel: ExchangeChannel, speaker: str, timeout: float) -> None:
        self._channel = channel
        self._speaker = speaker
        self._timeout = timeout

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta:
        raise NotImplementedError("the Discord host is reactive-only in phase 1")

    def adjudicate_propose(
        self, propose: ProposeDelta, contest: Contest | None
    ) -> RequestRoll | ApplyDelta:
        if contest is not None:
            self._channel.post(render(contest, speaker=self._speaker))
        else:
            self._channel.post(f"{self._speaker} raises no objection.")
        reply = self._channel.await_reply(self._timeout)
        if not isinstance(reply, (RequestRoll, ApplyDelta)):
            raise SessionError(f"expected request_roll or apply_delta, got {reply.type!r}")
        return reply

    def adjudicate_roll(self, result: RollResult) -> ApplyDelta:
        self._channel.post(render(result, speaker=self._speaker))
        reply = self._channel.await_reply(self._timeout)
        if not isinstance(reply, ApplyDelta):
            raise SessionError(f"expected apply_delta, got {reply.type!r}")
        return reply
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_hosts/test_discord_session.py -q`
Expected: PASS (7 passed)

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/session.py tests/test_hosts/test_discord_session.py
git commit -m "feat(discord-host): DiscordSession over an ExchangeChannel seam (#60)"
```

---

### Task 3: The DiscordHost orchestrator + simple dispatcher tests

**Files:**
- Create: `src/face_dancer/hosts/discord/host.py`
- Create: `tests/test_hosts/test_discord_host.py`

- [ ] **Step 1: Write the failing tests (the non-threaded verdict paths)**

Create `tests/test_hosts/test_discord_host.py`:

```python
"""DiscordHost for the Discord host (issue #60): dispatch + the full reactive round-trip."""

import asyncio
import random
from uuid import UUID, uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.host import DiscordHost
from face_dancer.hosts.discord.transport import FakeTransport, InboundMessage
from face_dancer.membrane import NullModelGateway
from face_dancer.protocol import ApplyDelta, Delta, EffectOp, ProposeDelta, RequestRoll
from face_dancer.rider import Clause, Rider, RiderEffect, Trigger
from face_dancer.sheet import Sheet
from face_dancer.state import DynamicState

CHAR = "char-1"
DELTA = UUID(int=7)


def _bundle() -> Bundle:
    clause = Clause(
        claim="fire lets me dive for cover, grant a save",
        trigger=Trigger(tags=frozenset({"fire"})),
        kind="mechanical",
        source="test",
        effect=RiderEffect(op=EffectOp.GRANT_SAVE, payload={"kind": "dexterity_save"}),
    )
    return Bundle(
        name="Tumbler",
        sheet=Sheet(modifiers={"dexterity_save": 3}),
        state=DynamicState(hp=20, resources={"potion": 3}),
        rider=Rider(clauses=[clause]),
    )


def _inbound(content: str, *, addressed: bool) -> InboundMessage:
    return InboundMessage(
        message_id=uuid4().hex,
        channel_id="c1",
        author_id="dm",
        content=content,
        mentions=frozenset({CHAR}) if addressed else frozenset(),
        created_at=0.0,
    )


def _block(message) -> str:
    return f"```facedancer\n{message.model_dump_json()}\n```"


def _apply(correlation_id, amount: int = 5) -> ApplyDelta:
    return ApplyDelta(
        correlation_id=correlation_id,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _host(transport, *, store=None, rng=None) -> DiscordHost:
    return DiscordHost(
        transport=transport,
        bundle=_bundle(),
        gateway=NullModelGateway(),
        store=store if store is not None else ExchangeStore(ttl_seconds=60),
        character_id=CHAR,
        timeout=5.0,
        rng=rng,
    )


async def test_dispatch_posts_error_for_unknown_exchange():
    transport = FakeTransport()
    host = _host(transport)
    host.start()
    await transport.deliver(_inbound(_block(_apply(uuid4())), addressed=True))
    assert any("unknown or expired exchange" in sent for sent in transport.sent)


async def test_dispatch_ignores_unaddressed_chatter():
    transport = FakeTransport()
    host = _host(transport)
    host.start()
    await transport.deliver(_inbound("just chatting in the channel", addressed=False))
    assert transport.sent == []
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_hosts/test_discord_host.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'face_dancer.hosts.discord.host'`

- [ ] **Step 3: Write the module**

Create `src/face_dancer/hosts/discord/host.py`:

```python
"""The Discord host: the async orchestrator wiring transport, classifier, and resolution loop.

Implements Option A (D1). The event loop runs the transport and dispatcher; each inbound
exchange's synchronous ResolutionLoop runs off-loop in a worker thread (asyncio.to_thread). A
_LoopChannel bridges the worker's blocking post/await_reply to the loop via
run_coroutine_threadsafe and a Waiters registry. The host mints the delta_id, surfaces it in
posts, and closes the exchange when the worker finishes or abandons.
"""

from __future__ import annotations

import asyncio
import random
from concurrent.futures import TimeoutError as FutureTimeoutError
from uuid import UUID

from face_dancer.bundle import Bundle
from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.router import (
    DeliverToExchange,
    ReplyError,
    StartExchange,
    classify,
)
from face_dancer.hosts.discord.session import DiscordSession, ExchangeAbandoned, SessionError
from face_dancer.hosts.discord.transport import InboundMessage, Transport
from face_dancer.hosts.discord.waiters import Waiters
from face_dancer.hosts.harness import build_loop
from face_dancer.membrane import ModelGateway
from face_dancer.protocol import Message, ProposeDelta
from face_dancer.resolution import ResolutionLoop


class _LoopChannel:
    """Bridges a worker thread's blocking post/await_reply to the event loop."""

    def __init__(
        self,
        *,
        delta_id: UUID,
        transport: Transport,
        loop: asyncio.AbstractEventLoop,
        waiters: Waiters,
    ) -> None:
        self._delta_id = delta_id
        self._transport = transport
        self._loop = loop
        self._waiters = waiters

    def post(self, text: str) -> None:
        message = f"{text}\n[delta_id: {self._delta_id}]"
        future = asyncio.run_coroutine_threadsafe(self._transport.send(message), self._loop)
        future.result()

    def await_reply(self, timeout: float) -> Message:
        future = self._waiters.register(self._delta_id)
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError as exc:
            self._waiters.cancel(self._delta_id)
            raise ExchangeAbandoned(f"exchange {self._delta_id} abandoned") from exc


class DiscordHost:
    """Drives reactive exchanges over a transport, model-free, via the resolution spine."""

    def __init__(
        self,
        *,
        transport: Transport,
        bundle: Bundle,
        gateway: ModelGateway,
        store: ExchangeStore,
        character_id: str,
        timeout: float,
        rng: random.Random | None = None,
    ) -> None:
        self._transport = transport
        self._bundle = bundle
        self._store = store
        self._character_id = character_id
        self._timeout = timeout
        self._waiters = Waiters()
        self._resolver: ResolutionLoop = build_loop(bundle, gateway=gateway, rng=rng)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self) -> None:
        """Capture the running event loop and subscribe to the transport."""
        self._loop = asyncio.get_running_loop()
        self._transport.subscribe(self._handle_inbound)

    async def _handle_inbound(self, message: InboundMessage) -> None:
        action = classify(message, store=self._store, character_id=self._character_id)
        if isinstance(action, StartExchange):
            await self._start_exchange(action.propose)
        elif isinstance(action, DeliverToExchange):
            self._store.touch(action.delta_id)
            self._waiters.resolve(action.delta_id, action.message)
        elif isinstance(action, ReplyError):
            await self._transport.send(action.reason)
        # Ignore: do nothing.

    async def _start_exchange(self, propose: ProposeDelta) -> None:
        exchange = self._store.open()
        minted = propose.model_copy(update={"correlation_id": exchange.delta_id})
        task = asyncio.create_task(self._run_exchange(exchange.delta_id, minted))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_exchange(self, delta_id: UUID, propose: ProposeDelta) -> None:
        assert self._loop is not None
        channel = _LoopChannel(
            delta_id=delta_id,
            transport=self._transport,
            loop=self._loop,
            waiters=self._waiters,
        )
        session = DiscordSession(
            channel=channel, speaker=self._bundle.name, timeout=self._timeout
        )
        try:
            await asyncio.to_thread(self._resolver.resolve_inbound, propose, session)
        except ExchangeAbandoned:
            await self._transport.send(f"Exchange {delta_id} expired (no response).")
        except SessionError as exc:
            await self._transport.send(f"Exchange {delta_id} could not be resolved: {exc}")
        finally:
            if self._store.get(delta_id) is not None:
                self._store.close(delta_id)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_hosts/test_discord_host.py -q`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/host.py tests/test_hosts/test_discord_host.py
git commit -m "feat(discord-host): async DiscordHost orchestrator + dispatch (#60)"
```

---

### Task 4: The full reactive round-trip integration test

**Files:**
- Modify: `tests/test_hosts/test_discord_host.py`

This drives the whole spine over `FakeTransport` with a worker thread: propose → contest → request_roll → roll_result → apply → state updated, model-free. With `random.Random(0)` the natural d20 is 13, so `dexterity_save +3` gives total 16 ≥ DC 15 (the save passes), and the DM applies the halved 5 damage.

- [ ] **Step 1: Write the test**

Append to `tests/test_hosts/test_discord_host.py`:

```python
async def _until(predicate, *, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met within timeout")
        await asyncio.sleep(0.01)


async def test_full_reactive_round_trip_over_discord():
    transport = FakeTransport()
    bundle = _bundle()
    store = ExchangeStore(ttl_seconds=60, mint=lambda: DELTA)
    host = DiscordHost(
        transport=transport,
        bundle=bundle,
        gateway=NullModelGateway(),
        store=store,
        character_id=CHAR,
        timeout=5.0,
        rng=random.Random(0),
    )
    host.start()

    # 1. DM proposes 10 fire damage (addressed). Host mints DELTA; the character auto-contests.
    fire = ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": 10},
        ),
    )
    await transport.deliver(_inbound(_block(fire), addressed=True))
    await _until(lambda: len(transport.sent) >= 1)
    assert "saving throw" in transport.sent[0]
    assert str(DELTA) in transport.sent[0]  # the delta_id is surfaced for the DM to echo

    # 2. DM requests a dexterity save, carrying the minted delta_id. The character rolls.
    request = RequestRoll(correlation_id=DELTA, kind="dexterity_save", dc=15)
    await transport.deliver(_inbound(_block(request), addressed=False))
    await _until(lambda: len(transport.sent) >= 2)
    assert "rolls 16 (natural 13 + 3)" in transport.sent[1]

    # 3. The save passed (16 >= 15); the DM applies the halved 5 damage with the same delta_id.
    await transport.deliver(_inbound(_block(_apply(DELTA, amount=5)), addressed=False))
    await _until(lambda: store.get(DELTA) is None)  # the exchange closes on completion

    assert bundle.state.hp == 15  # 20 - 5, proving the interleaved round-trip applied correctly
```

- [ ] **Step 2: Run the test**

Run: `python -m pytest tests/test_hosts/test_discord_host.py -q`
Expected: PASS (3 passed). If it hangs or times out, STOP and report `BLOCKED` with the output — do not modify the async control flow by guessing.

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_host.py
git commit -m "test(discord-host): full reactive round-trip over Discord, model-free (#60)"
```

---

### Task 5: Export and verification

**Files:**
- Modify: `src/face_dancer/hosts/discord/__init__.py`
- Modify: `tests/test_hosts/test_discord_host.py`

- [ ] **Step 1: Write the failing export test**

Append to `tests/test_hosts/test_discord_host.py`:

```python
def test_async_shell_exports_available_from_package():
    from face_dancer.hosts import discord as discord_host

    names = (
        "DiscordHost",
        "DiscordSession",
        "ExchangeChannel",
        "SessionError",
        "ExchangeAbandoned",
        "Waiters",
    )
    for name in names:
        assert hasattr(discord_host, name)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_hosts/test_discord_host.py::test_async_shell_exports_available_from_package -q`
Expected: FAIL (names not found on the package)

- [ ] **Step 3: Add the exports**

Replace the entire contents of `src/face_dancer/hosts/discord/__init__.py` with:

```python
"""The Discord host: a concrete instance of the Session/Host seam over a real channel."""

from face_dancer.hosts.discord.client import DiscordTransport
from face_dancer.hosts.discord.exchange import Exchange, ExchangeStore
from face_dancer.hosts.discord.host import DiscordHost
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
from face_dancer.hosts.discord.session import (
    DiscordSession,
    ExchangeAbandoned,
    ExchangeChannel,
    SessionError,
)
from face_dancer.hosts.discord.transport import (
    FakeTransport,
    InboundHandler,
    InboundMessage,
    Transport,
    is_addressed,
)
from face_dancer.hosts.discord.waiters import Waiters

__all__ = [
    "Action",
    "Admitted",
    "BLOCK_TAG",
    "DeliverToExchange",
    "DiscordHost",
    "DiscordSession",
    "DiscordTransport",
    "Exchange",
    "ExchangeAbandoned",
    "ExchangeChannel",
    "ExchangeStore",
    "FakeTransport",
    "Ignore",
    "InboundHandler",
    "InboundMessage",
    "IngestOutcome",
    "NoStructuredBlock",
    "Rejected",
    "ReplyError",
    "SessionError",
    "StartExchange",
    "Transport",
    "Waiters",
    "classify",
    "ingest",
    "is_addressed",
    "render",
]
```

- [ ] **Step 4: Run the export test to verify it passes**

Run: `python -m pytest tests/test_hosts/test_discord_host.py::test_async_shell_exports_available_from_package -q`
Expected: PASS

- [ ] **Step 5: Full verification**

Run: `python -m pytest -q`
Expected: PASS (all prior tests + the new waiters/session/host tests)

Run: `python -m mypy`
Expected: `Success: no issues found`

Run: `python -m ruff check src tests && python -m ruff format --check src tests`
Expected: clean

- [ ] **Step 6: Commit**

```bash
git add src/face_dancer/hosts/discord/__init__.py tests/test_hosts/test_discord_host.py
git commit -m "feat(discord-host): export the async session + dispatcher surface (#60)"
```

---

## Self-Review notes (for the executor)

- **Spec coverage:** Waiters register/resolve/cancel + double-register (Task 1); DiscordSession adjudicate_propose (contest / no-contest / wrong-type), adjudicate_roll (apply / wrong-type), adjudicate_intent, abandonment (Task 2); DiscordHost dispatch of ReplyError/Ignore (Task 3) and the full propose→contest→roll→apply→state round-trip proving AC P1-#3 / P1-#4 (Task 4); exports + mypy/ruff (Task 5).
- **Type/name consistency:** `Waiters.register/resolve/cancel`, `ExchangeChannel.post/await_reply`, `DiscordSession`, `SessionError`, `ExchangeAbandoned`, `DiscordHost.start/_handle_inbound/_start_exchange/_run_exchange`, `_LoopChannel`.
- **The async correctness rests on:** `resolve_inbound` running in `asyncio.to_thread` (off the loop) so it can block on `await_reply` while the loop's dispatcher delivers replies; the test's `_until` yields to the loop so the worker's `run_coroutine_threadsafe` posts and the exchange progresses. Do not move `resolve_inbound` onto the loop or remove the `_until` yields.
- **Out of scope (do not add):** real `discord.py` round-trip wiring, proactive `adjudicate_intent`, restart persistence, a `store.expire()` janitor, a success/apply confirmation post.
