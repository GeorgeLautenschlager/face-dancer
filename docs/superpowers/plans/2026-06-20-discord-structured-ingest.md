# Discord Structured-Branch Ingest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pure `ingest()` that turns a Discord message into a validated protocol message or a human-readable rejection, for issue #52 — the host's trust boundary.

**Architecture:** Extract a ` ```facedancer ` fenced block from the message text and route its body through the existing `face_dancer.protocol.validate()`. Return a three-way outcome union (`Admitted` / `Rejected` / `NoStructuredBlock`). All real validation is reused; this module only does block extraction and outcome shaping. Pure, synchronous, no I/O.

**Tech Stack:** Python 3.11+, pydantic (via the protocol layer), `re` for fence extraction, pytest, mypy --strict, ruff.

**Spec:** `docs/superpowers/specs/2026-06-20-discord-structured-ingest-design.md`

**Environment note:** run tests with `python -m pytest` (the repo's pyenv 3.12 interpreter). A `StrEnum` collection error means a wrong system python is in use, not a real failure.

---

### Task 1: Outcome types and the ingest happy path

**Files:**
- Create: `src/face_dancer/hosts/discord/ingest.py`
- Create: `tests/test_hosts/test_discord_ingest.py`

- [ ] **Step 1: Write the failing tests (admit a valid propose_delta; no-block prose)**

Create `tests/test_hosts/test_discord_ingest.py`:

```python
"""Structured-branch ingest for the Discord host (issue #52): the trust boundary."""

from uuid import uuid4

from face_dancer.hosts.discord.ingest import Admitted, NoStructuredBlock, ingest
from face_dancer.protocol import Delta, EffectOp, ProposeDelta


def _block(body: str) -> str:
    return f"```facedancer\n{body}\n```"


def _valid_propose() -> ProposeDelta:
    return ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 5}),
    )


def test_ingest_admits_valid_propose_delta():
    propose = _valid_propose()
    outcome = ingest(_block(propose.model_dump_json()))
    assert isinstance(outcome, Admitted)
    assert isinstance(outcome.message, ProposeDelta)
    assert outcome.message.correlation_id == propose.correlation_id


def test_ingest_returns_no_structured_block_for_plain_prose():
    outcome = ingest("Markus, the dragon breathes fire at you!")
    assert isinstance(outcome, NoStructuredBlock)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_hosts/test_discord_ingest.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'face_dancer.hosts.discord.ingest'`

- [ ] **Step 3: Implement the module (types + extraction + happy path)**

Create `src/face_dancer/hosts/discord/ingest.py`:

```python
"""The structured-branch trust boundary: a fenced block -> a validated message or a rejection.

Pure and routing-through: all real validation is face_dancer.protocol.validate(). This module
only extracts a ```facedancer fenced block from a Discord message and shapes the outcome.
Semantic routing (which message type, which exchange) and the never-proposed-delta_id check are
C2's job, not this module's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from face_dancer.protocol import Message, ProtocolError, validate

BLOCK_TAG = "facedancer"

_BLOCK_RE = re.compile(rf"```{BLOCK_TAG}\s*\n(.*?)```", re.DOTALL)


@dataclass(frozen=True)
class Admitted:
    """A block was found and validated into a protocol message."""

    message: Message


@dataclass(frozen=True)
class Rejected:
    """A block was found but failed the trust boundary. reason is safe to post back."""

    reason: str


@dataclass(frozen=True)
class NoStructuredBlock:
    """No facedancer block present; C2's router sends this to the prose path (phase 2)."""


IngestOutcome = Admitted | Rejected | NoStructuredBlock


def ingest(content: str) -> IngestOutcome:
    """Extract the facedancer block from a Discord message and validate it.

    Zero blocks -> NoStructuredBlock; more than one -> Rejected (ambiguity is not guessed);
    exactly one -> validate() its body into Admitted or, on any ProtocolError, Rejected.
    """
    blocks = _BLOCK_RE.findall(content)
    if not blocks:
        return NoStructuredBlock()
    if len(blocks) > 1:
        return Rejected("multiple structured blocks; send one at a time")
    try:
        message = validate(blocks[0].strip())
    except ProtocolError as exc:
        return Rejected(str(exc))
    return Admitted(message)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_hosts/test_discord_ingest.py -q`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/ingest.py tests/test_hosts/test_discord_ingest.py
git commit -m "feat(discord-host): structured ingest happy path + no-block outcome (#52)"
```

---

### Task 2: Rejection paths and apply_delta admission

**Files:**
- Modify: `tests/test_hosts/test_discord_ingest.py`

The implementation from Task 1 already handles these via `validate()`; this task proves it with tests. (If any test fails, fix `ingest.py` — but no change is expected.)

- [ ] **Step 1: Write the failing/confirming tests**

Append to `tests/test_hosts/test_discord_ingest.py`:

```python
from face_dancer.hosts.discord.ingest import Rejected
from face_dancer.protocol import ApplyDelta


def _valid_apply() -> ApplyDelta:
    return ApplyDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 3}),
    )


def test_ingest_admits_valid_apply_delta():
    outcome = ingest(_block(_valid_apply().model_dump_json()))
    assert isinstance(outcome, Admitted)
    assert isinstance(outcome.message, ApplyDelta)


def test_ingest_rejects_malformed_json():
    outcome = ingest(_block("{not valid json"))
    assert isinstance(outcome, Rejected)
    assert outcome.reason  # non-empty, human-readable


def test_ingest_rejects_unknown_message_type():
    outcome = ingest(_block('{"type": "nonsense", "correlation_id": "x"}'))
    assert isinstance(outcome, Rejected)
    assert "nonsense" in outcome.reason


def test_ingest_rejects_structurally_invalid_body():
    # type is valid but required fields (correlation_id, delta) are missing
    outcome = ingest(_block('{"type": "propose_delta"}'))
    assert isinstance(outcome, Rejected)
    assert outcome.reason
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest tests/test_hosts/test_discord_ingest.py -q`
Expected: PASS (6 passed). If any rejection test errors instead of returning `Rejected`, the `except ProtocolError` clause in `ingest.py` needs review — but `validate()` raises only the `ProtocolError` family, so it should pass unchanged.

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_ingest.py
git commit -m "test(discord-host): ingest rejects malformed/invalid/unknown payloads (#52)"
```

---

### Task 3: Multiple-block rejection and prose tolerance

**Files:**
- Modify: `tests/test_hosts/test_discord_ingest.py`

- [ ] **Step 1: Write the tests**

Append to `tests/test_hosts/test_discord_ingest.py`:

```python
def test_ingest_rejects_multiple_blocks():
    body = _valid_propose().model_dump_json()
    content = f"{_block(body)}\nand also\n{_block(body)}"
    outcome = ingest(content)
    assert isinstance(outcome, Rejected)
    assert "multiple" in outcome.reason


def test_ingest_tolerates_prose_around_single_block():
    content = f"Hey Markus, resolve this:\n{_block(_valid_propose().model_dump_json())}\nThanks!"
    outcome = ingest(content)
    assert isinstance(outcome, Admitted)
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest tests/test_hosts/test_discord_ingest.py -q`
Expected: PASS (8 passed)

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_ingest.py
git commit -m "test(discord-host): ingest rejects two blocks, tolerates surrounding prose (#52)"
```

---

### Task 4: Package exports

**Files:**
- Modify: `src/face_dancer/hosts/discord/__init__.py`
- Modify: `tests/test_hosts/test_discord_ingest.py`

- [ ] **Step 1: Write the failing export test**

Append to `tests/test_hosts/test_discord_ingest.py`:

```python
def test_ingest_public_exports_available_from_package():
    from face_dancer.hosts import discord as discord_host

    for name in ("ingest", "Admitted", "Rejected", "NoStructuredBlock", "IngestOutcome", "BLOCK_TAG"):
        assert hasattr(discord_host, name)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_hosts/test_discord_ingest.py::test_ingest_public_exports_available_from_package -q`
Expected: FAIL (names not found on the package)

- [ ] **Step 3: Add the exports**

Replace `src/face_dancer/hosts/discord/__init__.py` with:

```python
"""The Discord host: a concrete instance of the Session/Host seam over a real channel."""

from face_dancer.hosts.discord.client import DiscordTransport
from face_dancer.hosts.discord.ingest import (
    BLOCK_TAG,
    Admitted,
    IngestOutcome,
    NoStructuredBlock,
    Rejected,
    ingest,
)
from face_dancer.hosts.discord.transport import (
    FakeTransport,
    InboundHandler,
    InboundMessage,
    Transport,
    is_addressed,
)

__all__ = [
    "BLOCK_TAG",
    "Admitted",
    "DiscordTransport",
    "FakeTransport",
    "InboundHandler",
    "InboundMessage",
    "IngestOutcome",
    "NoStructuredBlock",
    "Rejected",
    "Transport",
    "ingest",
    "is_addressed",
]
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/test_hosts/test_discord_ingest.py::test_ingest_public_exports_available_from_package -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/__init__.py tests/test_hosts/test_discord_ingest.py
git commit -m "feat(discord-host): export structured-ingest public surface (#52)"
```

---

### Task 5: Full verification

**Files:** none (verification only)

- [ ] **Step 1: Run the full test suite**

Run: `python -m pytest -q`
Expected: PASS (all prior tests + the 9 new ingest tests)

- [ ] **Step 2: Type-check**

Run: `python -m mypy`
Expected: `Success: no issues found`

- [ ] **Step 3: Lint**

Run: `python -m ruff check src tests && python -m ruff format --check src tests`
Expected: clean

---

## Self-Review notes (for the executor)

- **Spec coverage:** block format + `BLOCK_TAG` (Task 1), the three-outcome union (Task 1), happy path + no-block (Task 1), rejection paths for malformed/unknown/invalid (Task 2), apply_delta admission proving type-agnosticism (Task 2), multiple-block rejection + prose tolerance (Task 3), exports (Task 4), mypy/ruff (Task 5). All spec §7 tests and §9 acceptance items map to a task.
- **Routes through validate():** no validation logic is reimplemented; `ingest` only extracts and shapes outcomes.
- **Type names consistent across tasks:** `Admitted`, `Rejected`, `NoStructuredBlock`, `IngestOutcome`, `ingest`, `BLOCK_TAG`.
- **Out of scope (do not add):** channel posting, the prose-vs-structured router, never-proposed-delta_id correlation (all C2/#55), rendering (#53), the prose parser (#57).
