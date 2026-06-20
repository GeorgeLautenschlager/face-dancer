# Discord Transport Adapter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the Discord host a swappable transport boundary — receive channel messages and post prose — plus a pure mention-addressing predicate, for issue #51.

**Architecture:** Mirror the membrane's `ModelGateway` precedent: a `Transport` Protocol, a fully unit-tested in-memory `FakeTransport`, and a thin integration-only `DiscordTransport` behind the same interface. This is the repo's first async surface; only the transport side is async (the sync↔async bridge is #55/C2's job). Addressing is a pure predicate here; the act-vs-ignore gate is deferred to C2.

**Tech Stack:** Python 3.11+, pydantic (core), `discord.py` (new optional `[discord]` extra), pytest + pytest-asyncio, mypy --strict, ruff.

**Spec:** `docs/superpowers/specs/2026-06-20-discord-transport-adapter-design.md`

---

### Task 1: Tooling & dependency setup

**Files:**
- Modify: `pyproject.toml`

No new behavior — this enables async tests and the optional discord client. Verify the suite still runs afterward.

- [ ] **Step 1: Add the `[discord]` optional extra and `pytest-asyncio` dev dep**

In `pyproject.toml`, change the `[project.optional-dependencies]` block to:

```toml
[project.optional-dependencies]
discord = ["discord.py>=2"]
dev = [
    "pytest>=8.0",
    "pytest-cov>=5.0",
    "pytest-asyncio>=0.23",
    "ruff>=0.5",
    "mypy>=1.10",
]
```

- [ ] **Step 2: Enable auto asyncio mode for pytest**

Change the `[tool.pytest.ini_options]` block to:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-v"
asyncio_mode = "auto"
```

`asyncio_mode = "auto"` lets plain `async def test_*` functions run without a per-test marker.

- [ ] **Step 3: Tell mypy to ignore the absent discord stubs**

Append to `pyproject.toml`:

```toml
[[tool.mypy.overrides]]
module = ["discord", "discord.*"]
ignore_missing_imports = true
```

- [ ] **Step 4: Install the updated dev extra**

Run: `pip install -e '.[dev]'`
Expected: completes successfully; `pytest-asyncio` installed.

- [ ] **Step 5: Verify the existing suite still passes**

Run: `pytest -q`
Expected: PASS (no new tests yet; nothing broken).

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml
git commit -m "build(discord-host): add [discord] extra + pytest-asyncio for transport adapter (#51)"
```

---

### Task 2: InboundMessage, Transport Protocol, and is_addressed

**Files:**
- Create: `src/face_dancer/hosts/discord/__init__.py` (empty for now; exports filled in Task 4)
- Create: `src/face_dancer/hosts/discord/transport.py`
- Create: `tests/test_hosts/test_discord_transport.py`

- [ ] **Step 1: Write the failing test for the addressing predicate**

Create `tests/test_hosts/test_discord_transport.py`:

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest tests/test_hosts/test_discord_transport.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'face_dancer.hosts.discord'`

- [ ] **Step 3: Create the empty package init**

Create `src/face_dancer/hosts/discord/__init__.py`:

```python
"""The Discord host: a concrete instance of the Session/Host seam over a real channel."""
```

- [ ] **Step 4: Write the transport module (types, Protocol, predicate)**

Create `src/face_dancer/hosts/discord/transport.py`:

```python
"""The transport seam: the boundary over which the Discord host receives and posts messages.

Mirrors the membrane's ModelGateway precedent — a Protocol, an in-memory fake the tests
drive, and (in client.py) a thin real implementation behind the same interface. This is the
host's first async surface; only the transport side is async. The act-vs-ignore decision is
NOT made here: the transport delivers every message with a normalized mentions set, and
is_addressed is the pure signal C2's dispatcher gates on.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from itertools import count
from typing import Protocol


@dataclass(frozen=True)
class InboundMessage:
    """One channel message, normalized to be transport-agnostic."""

    message_id: str
    channel_id: str
    author_id: str
    content: str  # raw text; tagged-block extraction is #52's job
    mentions: frozenset[str]  # transport ids mentioned in this message
    created_at: float  # epoch seconds; C1 orders interleaved messages by this


InboundHandler = Callable[[InboundMessage], Awaitable[None]]


class Transport(Protocol):
    """Receive channel messages via a single push handler; post prose back."""

    def subscribe(self, handler: InboundHandler) -> None: ...

    async def send(self, text: str) -> str: ...  # posts prose, returns the new message_id


def is_addressed(message: InboundMessage, character_id: str) -> bool:
    """True when this character is mentioned in the message (the phase-1 turn model)."""
    return character_id in message.mentions
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `pytest tests/test_hosts/test_discord_transport.py -q`
Expected: PASS (4 passed)

- [ ] **Step 6: Commit**

```bash
git add src/face_dancer/hosts/discord/__init__.py src/face_dancer/hosts/discord/transport.py tests/test_hosts/test_discord_transport.py
git commit -m "feat(discord-host): InboundMessage, Transport Protocol, is_addressed (#51)"
```

---

### Task 3: FakeTransport

**Files:**
- Modify: `src/face_dancer/hosts/discord/transport.py`
- Modify: `tests/test_hosts/test_discord_transport.py`

- [ ] **Step 1: Write the failing tests for FakeTransport**

Append to `tests/test_hosts/test_discord_transport.py`:

```python
import pytest

from face_dancer.hosts.discord.transport import FakeTransport


async def test_fake_transport_delivers_inbound_to_subscriber():
    transport = FakeTransport()
    received: list[InboundMessage] = []

    async def handler(msg: InboundMessage) -> None:
        received.append(msg)

    transport.subscribe(handler)
    msg = _msg(mentions=frozenset({"char-1"}))
    await transport.deliver(msg)

    assert received == [msg]


async def test_fake_transport_captures_sent_with_distinct_ids():
    transport = FakeTransport()
    id1 = await transport.send("first")
    id2 = await transport.send("second")

    assert transport.sent == ["first", "second"]
    assert id1 != id2


async def test_fake_transport_deliver_without_subscriber_raises():
    transport = FakeTransport()
    with pytest.raises(RuntimeError):
        await transport.deliver(_msg(mentions=frozenset()))


def test_fake_transport_double_subscribe_raises():
    transport = FakeTransport()

    async def handler(msg: InboundMessage) -> None:
        return None

    transport.subscribe(handler)
    with pytest.raises(RuntimeError):
        transport.subscribe(handler)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_hosts/test_discord_transport.py -q`
Expected: FAIL with `ImportError: cannot import name 'FakeTransport'`

- [ ] **Step 3: Implement FakeTransport**

Append to `src/face_dancer/hosts/discord/transport.py`:

```python
class FakeTransport:
    """In-memory Transport for tests: captures outbound text, replays inbound on demand."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self._handler: InboundHandler | None = None
        self._ids = count(1)

    def subscribe(self, handler: InboundHandler) -> None:
        if self._handler is not None:
            raise RuntimeError("a handler is already subscribed")
        self._handler = handler

    async def send(self, text: str) -> str:
        self.sent.append(text)
        return f"fake-{next(self._ids)}"

    async def deliver(self, message: InboundMessage) -> None:
        """Test helper: simulate an inbound channel message by invoking the handler."""
        if self._handler is None:
            raise RuntimeError("no handler subscribed; call subscribe() first")
        await self._handler(message)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pytest tests/test_hosts/test_discord_transport.py -q`
Expected: PASS (8 passed)

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/transport.py tests/test_hosts/test_discord_transport.py
git commit -m "feat(discord-host): in-memory FakeTransport for tests (#51)"
```

---

### Task 4: Package exports

**Files:**
- Modify: `src/face_dancer/hosts/discord/__init__.py`
- Modify: `tests/test_hosts/test_discord_transport.py`

- [ ] **Step 1: Write the failing test for the public surface**

Append to `tests/test_hosts/test_discord_transport.py`:

```python
def test_public_exports_available_from_package():
    from face_dancer.hosts import discord as discord_host

    assert hasattr(discord_host, "InboundMessage")
    assert hasattr(discord_host, "InboundHandler")
    assert hasattr(discord_host, "Transport")
    assert hasattr(discord_host, "FakeTransport")
    assert hasattr(discord_host, "is_addressed")
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest tests/test_hosts/test_discord_transport.py::test_public_exports_available_from_package -q`
Expected: FAIL (attributes not found on the package)

- [ ] **Step 3: Fill in the package exports**

Replace `src/face_dancer/hosts/discord/__init__.py` with:

```python
"""The Discord host: a concrete instance of the Session/Host seam over a real channel."""

from face_dancer.hosts.discord.transport import (
    FakeTransport,
    InboundHandler,
    InboundMessage,
    Transport,
    is_addressed,
)

__all__ = [
    "FakeTransport",
    "InboundHandler",
    "InboundMessage",
    "Transport",
    "is_addressed",
]
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `pytest tests/test_hosts/test_discord_transport.py::test_public_exports_available_from_package -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/__init__.py tests/test_hosts/test_discord_transport.py
git commit -m "feat(discord-host): export transport public surface (#51)"
```

---

### Task 5: DiscordTransport (thin, integration-only)

**Files:**
- Create: `src/face_dancer/hosts/discord/client.py`
- Modify: `src/face_dancer/hosts/discord/__init__.py`
- Modify: `tests/test_hosts/test_discord_transport.py`

The package must import cleanly when `discord.py` is absent, so `client.py` references discord only under `TYPE_CHECKING` and through the caller-supplied client object — there is no runtime `import discord`.

- [ ] **Step 1: Write the failing test (importable without discord installed)**

Append to `tests/test_hosts/test_discord_transport.py`:

```python
def test_discord_transport_importable_without_discord_installed():
    # The package and the real-client symbol import even when discord.py is absent;
    # discord is referenced only via TYPE_CHECKING and the caller-supplied client.
    from face_dancer.hosts.discord import DiscordTransport

    assert isinstance(DiscordTransport, type)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest tests/test_hosts/test_discord_transport.py::test_discord_transport_importable_without_discord_installed -q`
Expected: FAIL with `ImportError: cannot import name 'DiscordTransport'`

- [ ] **Step 3: Implement the thin real client**

Create `src/face_dancer/hosts/discord/client.py`:

```python
"""The thin real Discord transport. Requires the [discord] extra; not exercised in CI.

discord.py is referenced only under TYPE_CHECKING and through the caller-supplied client,
so this module imports cleanly without discord.py installed. Constructing a DiscordTransport
requires a real discord.Client, which the caller can only have if discord.py is present.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from face_dancer.hosts.discord.transport import InboundHandler, InboundMessage

if TYPE_CHECKING:
    import discord


class DiscordTransport:
    """A Transport backed by a discord.py client, scoped to one channel.

    Wires the client's on_message event to the subscribed handler, filtering to this
    channel and ignoring the bot's own messages. Integration-only; not run in CI.
    """

    def __init__(
        self, client: discord.Client, channel_id: int, bot_user_id: int
    ) -> None:
        self._client = client
        self._channel_id = channel_id
        self._bot_user_id = bot_user_id
        self._handler: InboundHandler | None = None

        @client.event
        async def on_message(message: discord.Message) -> None:
            if self._handler is None:
                return
            if message.author.id == self._bot_user_id:
                return
            if message.channel.id != self._channel_id:
                return
            await self._handler(self._to_inbound(message))

    def subscribe(self, handler: InboundHandler) -> None:
        if self._handler is not None:
            raise RuntimeError("a handler is already subscribed")
        self._handler = handler

    async def send(self, text: str) -> str:
        channel = self._client.get_channel(self._channel_id)
        message = await channel.send(text)
        return str(message.id)

    @staticmethod
    def _to_inbound(message: discord.Message) -> InboundMessage:
        return InboundMessage(
            message_id=str(message.id),
            channel_id=str(message.channel.id),
            author_id=str(message.author.id),
            content=message.content,
            mentions=frozenset(str(user.id) for user in message.mentions),
            created_at=message.created_at.timestamp(),
        )
```

- [ ] **Step 4: Export DiscordTransport from the package**

Replace `src/face_dancer/hosts/discord/__init__.py` with:

```python
"""The Discord host: a concrete instance of the Session/Host seam over a real channel."""

from face_dancer.hosts.discord.client import DiscordTransport
from face_dancer.hosts.discord.transport import (
    FakeTransport,
    InboundHandler,
    InboundMessage,
    Transport,
    is_addressed,
)

__all__ = [
    "DiscordTransport",
    "FakeTransport",
    "InboundHandler",
    "InboundMessage",
    "Transport",
    "is_addressed",
]
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `pytest tests/test_hosts/test_discord_transport.py::test_discord_transport_importable_without_discord_installed -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/face_dancer/hosts/discord/client.py src/face_dancer/hosts/discord/__init__.py tests/test_hosts/test_discord_transport.py
git commit -m "feat(discord-host): thin integration-only DiscordTransport (#51)"
```

---

### Task 6: Full verification

**Files:** none (verification only)

- [ ] **Step 1: Run the full test suite**

Run: `pytest -q`
Expected: PASS (all prior tests + the new discord transport tests)

- [ ] **Step 2: Type-check**

Run: `mypy`
Expected: `Success: no issues found` (discord stubs ignored via the override)

- [ ] **Step 3: Lint**

Run: `ruff check src tests && ruff format --check src tests`
Expected: clean (no errors; formatting consistent)

- [ ] **Step 4: Confirm the package imports without the discord extra**

Run: `python -c "import face_dancer.hosts.discord as d; print(sorted(d.__all__))"`
Expected: prints the export list including `DiscordTransport`, with no ImportError.

---

## Self-Review notes (for the executor)

- **Spec coverage:** Transport Protocol + InboundMessage + InboundHandler (Task 2), is_addressed predicate (Task 2), FakeTransport with round-trip/deliver-without-subscriber/double-subscribe (Task 3), exports (Tasks 4–5), DiscordTransport behind a guarded boundary + optional `[discord]` extra (Tasks 1, 5), import-without-discord (Task 5), mypy/ruff (Task 6). All §10 acceptance items map to a task.
- **Async tests:** `asyncio_mode = "auto"` (Task 1) means plain `async def test_*` run directly; `pytest` is imported in the test file only for `pytest.raises`.
- **Type names are consistent across tasks:** `InboundMessage`, `InboundHandler`, `Transport`, `FakeTransport`, `DiscordTransport`, `is_addressed`.
