# Discord Host — Phase-1 Acceptance Suite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:local-subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a single, self-contained test file expressing the brief's Phase-1 acceptance criteria as executable end-to-end tests over the real `DiscordHost`, mirroring the v0 acceptance suite (`tests/test_acceptance/test_acceptance_criteria.py`).

**Architecture:** One file, `tests/test_acceptance/test_discord_acceptance_criteria.py`. Seven `async def` tests (run under the existing `asyncio_mode = auto` pytest config), one per brief §9 Phase-1 criterion, each driving the production path the criterion describes through `DiscordHost` over a `FakeTransport` and asserting the criterion's observable guarantee. Model-free criteria assert "no model call" via `recorded_model_calls()`. The behaviors already exist (built across issues #51–#60); this suite is the executable contract, not new functionality.

**Tech Stack:** Python 3.12 (pyenv), pytest (`asyncio_mode = auto`), pydantic. Run all tooling as `python -m pytest` / `python -m mypy` / `python -m ruff` (the repo's pyenv 3.12 interpreter — a `StrEnum` error means you are on the wrong interpreter, not a real failure).

---

## Critical notes for the implementer

- **This is a test-only issue. Do NOT modify anything under `src/`.** Every behavior asserted here already exists. If a test does not pass, **stop and report it as a finding** — it is a fact about the host, not a test to coerce into green by editing production code or weakening the assertion.
- **Interpreter:** run `python -m pytest ...` (pyenv 3.12). If you see a `StrEnum`/`enum` error, you are on the wrong Python — re-run with `python -m pytest`.
- **Async synchronization:** each exchange runs off the event loop in a worker thread. Tests must `await _until(predicate)` (defined in Task 1) to let the worker make progress before asserting. Never assert immediately after `deliver` without an `_until` for the terminal condition.
- **Determinism:** `random.Random(0)` yields natural `13`; the minted `delta_id` is pinned with `mint=lambda: DELTA`.
- After every task: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py -v` (expect PASS), then commit.

---

## Task 1: File scaffold, shared helpers, and P1-#1 (rejection)

**Files:**
- Create: `tests/test_acceptance/test_discord_acceptance_criteria.py`

- [ ] **Step 1: Create the file with the module docstring, imports, constants, and helpers**

```python
"""Phase-1 acceptance suite for the Discord host (brief §9, P1 criteria).

One end-to-end test per Phase-1 acceptance criterion, each driving the real DiscordHost over a
FakeTransport and asserting the criterion's observable guarantee. Model-free criteria additionally
prove "no model call" via instrumentation (assert_no_model_calls), asserted not assumed. This file
reads top-to-bottom as the executable Phase-1 contract for the Discord host. The behaviors it
asserts are built across issues #51-#60; this suite is the contract, not new functionality.
"""

import asyncio
import json
import random
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.host import DiscordHost
from face_dancer.hosts.discord.transport import FakeTransport, InboundMessage
from face_dancer.membrane import NullModelGateway, recorded_model_calls
from face_dancer.protocol import ApplyDelta, Delta, EffectOp, ProposeDelta, RequestRoll
from face_dancer.rider import Clause, Rider, RiderEffect, Trigger
from face_dancer.sheet import Sheet
from face_dancer.state import DynamicState

CHAR = "char-1"
DELTA = UUID(int=7)


@contextmanager
def assert_no_model_calls() -> Iterator[None]:
    """Run a block and assert the model gateway was never invoked inside it."""
    with recorded_model_calls() as rec:
        yield
    assert rec.calls == [], f"expected no model calls, got {[c.path for c in rec.calls]}"


def _caster_bundle() -> Bundle:
    """A 5e-flavored caster: HP 20, a mechanical fire rider that grants a dexterity save."""
    clause = Clause(
        claim="fire lets me dive for cover, grant a save",
        trigger=Trigger(tags=frozenset({"fire"})),
        kind="mechanical",
        source="test",
        effect=RiderEffect(op=EffectOp.GRANT_SAVE, payload={"kind": "dexterity_save"}),
    )
    return Bundle(
        name="Markus",
        sheet=Sheet(modifiers={"dexterity_save": 3}),
        state=DynamicState(hp=20, resources={"potion": 3}),
        rider=Rider(clauses=[clause]),
    )


def _marine_bundle() -> Bundle:
    """A non-5e (40K) marine: HP 20, a differently-tagged rider that negates psychic effects.

    Different tag vocabulary, different claim, different effect op than the caster — yet served by
    the identical host wiring, proving the host carries no rules knowledge.
    """
    clause = Clause(
        claim="Adeptus Astartes — I have a save against that",
        trigger=Trigger(tags=frozenset({"psychic"})),
        kind="mechanical",
        source="test",
        effect=RiderEffect(op=EffectOp.NEGATE, payload={}),
    )
    return Bundle(
        name="Brother Castor",
        state=DynamicState(hp=20),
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


def _fence(body: str) -> str:
    """Wrap a raw body string in a facedancer fenced block (the inbound structured form)."""
    return f"```facedancer\n{body}\n```"


def _block(message: object) -> str:
    """Wrap a protocol message's JSON in a facedancer fenced block."""
    return _fence(message.model_dump_json())  # type: ignore[attr-defined]


def _propose_fire(amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _apply(correlation_id: object, *, amount: int = 5) -> ApplyDelta:
    return ApplyDelta(
        correlation_id=correlation_id,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _make_host(transport: FakeTransport, bundle: Bundle, *, store=None, rng=None) -> DiscordHost:
    """The single host-construction site. Identical for every character; only the bundle differs."""
    return DiscordHost(
        transport=transport,
        bundle=bundle,
        gateway=NullModelGateway(),
        store=store if store is not None else ExchangeStore(ttl_seconds=60),
        character_id=CHAR,
        timeout=5.0,
        rng=rng,
    )


async def _until(predicate, *, timeout: float = 2.0) -> None:
    """Yield to the event loop until predicate() is true (the off-loop worker has progressed)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met within timeout")
        await asyncio.sleep(0.01)
```

- [ ] **Step 2: Append the P1-#1 test (malformed / invalid / unknown-op rejection)**

```python
# --- P1-#1: a malformed / invalid / unknown-op structured payload is rejected, not applied. ---


async def test_p1_01_malformed_structured_payload_rejected() -> None:
    """An addressed tagged block that is malformed, schema-invalid, or carries an unknown op is
    rejected with a human-readable error and does not mutate state."""
    valid = json.loads(_propose_fire().model_dump_json())

    malformed = _fence("this is not valid json at all {")
    invalid = _fence(json.dumps({**valid, "schema_version": 999}))
    unknown_op = _fence(json.dumps({**valid, "delta": {**valid["delta"], "op": "EXPLODE"}}))

    for payload in (malformed, invalid, unknown_op):
        transport = FakeTransport()
        bundle = _caster_bundle()
        host = _make_host(transport, bundle)
        host.start()

        await transport.deliver(_inbound(payload, addressed=True))

        # A human-readable error was posted, and nothing was applied to state.
        assert len(transport.sent) >= 1, f"expected a rejection notice for {payload!r}"
        assert transport.sent[0].strip() != ""
        assert bundle.state.hp == 20
        assert bundle.state.resources == {"potion": 3}
```

- [ ] **Step 3: Run the test (expect PASS — behavior already exists)**

Run: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py::test_p1_01_malformed_structured_payload_rejected -v`
Expected: PASS. If it FAILS, stop and report it as a finding — do not edit `src/`.

- [ ] **Step 4: Commit**

```bash
git add tests/test_acceptance/test_discord_acceptance_criteria.py
git commit -m "test(discord-host): P1-#1 rejection acceptance criterion (#56)"
```

---

## Task 2: P1-#2 — valid propose auto-contests as prose, no model call

**Files:**
- Modify: `tests/test_acceptance/test_discord_acceptance_criteria.py`

- [ ] **Step 1: Append the test**

```python
# --- P1-#2: a valid propose matching a mechanical rider auto-contests as prose, no model call. ---


async def test_p1_02_valid_propose_auto_contests_as_prose_no_model() -> None:
    """A valid inbound propose whose tags match a mechanical rider causes the character to
    auto-contest, rendered as readable channel prose, with no model call."""
    transport = FakeTransport()
    bundle = _caster_bundle()
    host = _make_host(transport, bundle, rng=random.Random(0))
    host.start()

    with assert_no_model_calls():
        await transport.deliver(_inbound(_block(_propose_fire(amount=10)), addressed=True))
        await _until(lambda: len(transport.sent) >= 1)

    # The contest surfaced the character's claim as prose (the renderer's saving-throw phrasing).
    assert "saving throw" in transport.sent[0]
```

- [ ] **Step 2: Run the test (expect PASS)**

Run: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py::test_p1_02_valid_propose_auto_contests_as_prose_no_model -v`
Expected: PASS. If FAIL, stop and report.

- [ ] **Step 3: Commit**

```bash
git add tests/test_acceptance/test_discord_acceptance_criteria.py
git commit -m "test(discord-host): P1-#2 auto-contest-as-prose acceptance criterion (#56)"
```

---

## Task 3: P1-#3 — minted delta_id reassembles an interleaved exchange

**Files:**
- Modify: `tests/test_acceptance/test_discord_acceptance_criteria.py`

- [ ] **Step 1: Append the test**

```python
# --- P1-#3: the host mints a delta_id and reassembles the exchange from interleaved messages. ---


async def test_p1_03_minted_delta_id_reassembles_interleaved_exchange() -> None:
    """The host mints a delta_id, surfaces it for the DM to echo, and correlates the exchange's
    later messages to it even when unrelated channel chatter is interleaved."""
    transport = FakeTransport()
    bundle = _caster_bundle()
    store = ExchangeStore(ttl_seconds=60, mint=lambda: DELTA)
    host = _make_host(transport, bundle, store=store, rng=random.Random(0))
    host.start()

    # 1. Addressed propose: the host mints DELTA and surfaces it in the contest post.
    await transport.deliver(_inbound(_block(_propose_fire(amount=10)), addressed=True))
    await _until(lambda: len(transport.sent) >= 1)
    assert str(DELTA) in transport.sent[0]

    # 2. Unrelated chatter interleaves; it must not disturb the live exchange.
    await transport.deliver(_inbound("meanwhile, someone else says something", addressed=False))

    # 3. The correlated roll request (carrying DELTA) reassembles to the right exchange.
    await transport.deliver(
        _inbound(_block(RequestRoll(correlation_id=DELTA, kind="dexterity_save", dc=15)),
                 addressed=False)
    )
    await _until(lambda: len(transport.sent) >= 2)
    assert "rolls 16 (natural 13 + 3)" in transport.sent[1]

    # 4. The correlated apply (same DELTA) completes and closes the reassembled exchange.
    await transport.deliver(_inbound(_block(_apply(DELTA, amount=5)), addressed=False))
    await _until(lambda: store.get(DELTA) is None)
    assert bundle.state.hp == 15
```

- [ ] **Step 2: Run the test (expect PASS)**

Run: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py::test_p1_03_minted_delta_id_reassembles_interleaved_exchange -v`
Expected: PASS. If FAIL, stop and report.

- [ ] **Step 3: Commit**

```bash
git add tests/test_acceptance/test_discord_acceptance_criteria.py
git commit -m "test(discord-host): P1-#3 delta_id reassembly acceptance criterion (#56)"
```

---

## Task 4: P1-#4 — full reactive round-trip, model-free

**Files:**
- Modify: `tests/test_acceptance/test_discord_acceptance_criteria.py`

- [ ] **Step 1: Append the test**

```python
# --- P1-#4: a full reactive round-trip completes over Discord, model-free. ---


async def test_p1_04_full_reactive_round_trip_model_free() -> None:
    """propose -> contest -> roll request -> roll result -> apply -> state updated, driven entirely
    by structured human messages, with no model call anywhere in the round-trip."""
    transport = FakeTransport()
    bundle = _caster_bundle()
    store = ExchangeStore(ttl_seconds=60, mint=lambda: DELTA)
    host = _make_host(transport, bundle, store=store, rng=random.Random(0))
    host.start()

    with assert_no_model_calls():
        # propose -> the character auto-contests
        await transport.deliver(_inbound(_block(_propose_fire(amount=10)), addressed=True))
        await _until(lambda: len(transport.sent) >= 1)
        assert "saving throw" in transport.sent[0]

        # roll request -> the character rolls and reports the result
        await transport.deliver(
            _inbound(_block(RequestRoll(correlation_id=DELTA, kind="dexterity_save", dc=15)),
                     addressed=False)
        )
        await _until(lambda: len(transport.sent) >= 2)
        assert "rolls 16 (natural 13 + 3)" in transport.sent[1]

        # apply -> the character updates its own state
        await transport.deliver(_inbound(_block(_apply(DELTA, amount=5)), addressed=False))
        await _until(lambda: store.get(DELTA) is None)

    assert bundle.state.hp == 15  # 20 - 5, the interleaved round-trip applied correctly
```

- [ ] **Step 2: Run the test (expect PASS)**

Run: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py::test_p1_04_full_reactive_round_trip_model_free -v`
Expected: PASS. If FAIL, stop and report.

- [ ] **Step 3: Commit**

```bash
git add tests/test_acceptance/test_discord_acceptance_criteria.py
git commit -m "test(discord-host): P1-#4 full round-trip acceptance criterion (#56)"
```

---

## Task 5: P1-#5 — apply bearing an unknown delta_id is rejected, not applied

**Files:**
- Modify: `tests/test_acceptance/test_discord_acceptance_criteria.py`

- [ ] **Step 1: Append the test**

```python
# --- P1-#5: an apply_delta bearing an unknown / never-proposed delta_id is rejected. ---


async def test_p1_05_apply_unknown_delta_id_rejected() -> None:
    """An inbound apply_delta whose delta_id was never minted/proposed is rejected with a notice
    and is not applied to state."""
    transport = FakeTransport()
    bundle = _caster_bundle()
    host = _make_host(transport, bundle)
    host.start()

    await transport.deliver(_inbound(_block(_apply(uuid4(), amount=5)), addressed=True))

    assert any("unknown or expired exchange" in sent for sent in transport.sent)
    assert bundle.state.hp == 20  # nothing applied
```

- [ ] **Step 2: Run the test (expect PASS)**

Run: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py::test_p1_05_apply_unknown_delta_id_rejected -v`
Expected: PASS. If FAIL, stop and report.

- [ ] **Step 3: Commit**

```bash
git add tests/test_acceptance/test_discord_acceptance_criteria.py
git commit -m "test(discord-host): P1-#5 unknown-delta_id rejection acceptance criterion (#56)"
```

---

## Task 6: host-agnostic — one host serves two characters

**Files:**
- Modify: `tests/test_acceptance/test_discord_acceptance_criteria.py`

- [ ] **Step 1: Append the test**

```python
# --- Host-agnostic: the same host serves a 5e and a non-5e character with no host-side change. ---


async def _run_caster_turn(transport: FakeTransport, bundle: Bundle, store: ExchangeStore) -> None:
    """Caster turn: propose fire -> contest (save) -> roll -> apply 5 (half). Ends at hp 15."""
    host = _make_host(transport, bundle, store=store, rng=random.Random(0))
    host.start()
    await transport.deliver(_inbound(_block(_propose_fire(amount=10)), addressed=True))
    await _until(lambda: len(transport.sent) >= 1)
    await transport.deliver(
        _inbound(_block(RequestRoll(correlation_id=DELTA, kind="dexterity_save", dc=15)),
                 addressed=False)
    )
    await _until(lambda: len(transport.sent) >= 2)
    await transport.deliver(_inbound(_block(_apply(DELTA, amount=5)), addressed=False))
    await _until(lambda: store.get(DELTA) is None)


async def _run_marine_turn(transport: FakeTransport, bundle: Bundle, store: ExchangeStore) -> None:
    """Marine turn: propose psychic -> contest (negate) -> DM applies 0 directly. Ends at hp 20."""
    host = _make_host(transport, bundle, store=store)
    host.start()
    propose = ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"psychic"}),
            payload={"target": "hp", "amount": 8},
        ),
    )
    await transport.deliver(_inbound(_block(propose), addressed=True))
    await _until(lambda: len(transport.sent) >= 1)
    # The DM honors the negation by applying zero damage, directly after the contest (no roll).
    await transport.deliver(
        _inbound(
            _block(
                ApplyDelta(
                    correlation_id=DELTA,
                    delta=Delta(
                        op=EffectOp.REDUCE,
                        tags=frozenset({"psychic"}),
                        payload={"target": "hp", "amount": 0},
                    ),
                )
            ),
            addressed=False,
        )
    )
    await _until(lambda: store.get(DELTA) is None)


async def test_host_agnostic_one_host_two_characters() -> None:
    """The identical host wiring (_make_host) serves a 5e caster and a non-5e marine; each surfaces
    its own distinct claim and reaches its own rule-appropriate state — the host does no rules work."""
    caster_transport = FakeTransport()
    caster = _caster_bundle()
    await _run_caster_turn(caster_transport, caster, ExchangeStore(ttl_seconds=60, mint=lambda: DELTA))

    marine_transport = FakeTransport()
    marine = _marine_bundle()
    await _run_marine_turn(marine_transport, marine, ExchangeStore(ttl_seconds=60, mint=lambda: DELTA))

    # Each character surfaced its OWN claim through the same host code.
    assert "saving throw" in caster_transport.sent[0]
    assert "Adeptus Astartes" in marine_transport.sent[0]
    assert "negates it" in marine_transport.sent[0]

    # Rule-appropriate, distinct outcomes — driven by the bundle, not by host-side rules.
    assert caster.state.hp == 15
    assert marine.state.hp == 20
```

- [ ] **Step 2: Run the test (expect PASS)**

Run: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py::test_host_agnostic_one_host_two_characters -v`
Expected: PASS. If FAIL, stop and report.

- [ ] **Step 3: Commit**

```bash
git add tests/test_acceptance/test_discord_acceptance_criteria.py
git commit -m "test(discord-host): host-agnostic acceptance criterion (#56)"
```

---

## Task 7: explicit-invocation — unaddressed chatter does not trigger the character

**Files:**
- Modify: `tests/test_acceptance/test_discord_acceptance_criteria.py`

- [ ] **Step 1: Append the test**

```python
# --- Explicit invocation: the character acts only when addressed; chatter does not trigger it. ---


async def test_explicit_invocation_ignores_unaddressed_chatter() -> None:
    """Unaddressed plain chatter and an unaddressed structured propose both leave the character
    silent; an addressed propose is the positive control proving the test is not vacuous."""
    transport = FakeTransport()
    bundle = _caster_bundle()
    host = _make_host(transport, bundle, rng=random.Random(0))
    host.start()

    # Unaddressed prose: ignored.
    await transport.deliver(_inbound("just chatting in the channel", addressed=False))
    # Unaddressed structured propose: also ignored (a new exchange requires a mention).
    await transport.deliver(_inbound(_block(_propose_fire(amount=10)), addressed=False))
    assert transport.sent == []

    # Positive control: an addressed propose DOES trigger the character.
    await transport.deliver(_inbound(_block(_propose_fire(amount=10)), addressed=True))
    await _until(lambda: len(transport.sent) >= 1)
    assert "saving throw" in transport.sent[0]
```

- [ ] **Step 2: Run the test (expect PASS)**

Run: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py::test_explicit_invocation_ignores_unaddressed_chatter -v`
Expected: PASS. If FAIL, stop and report.

- [ ] **Step 3: Commit**

```bash
git add tests/test_acceptance/test_discord_acceptance_criteria.py
git commit -m "test(discord-host): explicit-invocation acceptance criterion (#56)"
```

---

## Task 8: Full-suite verification

**Files:** none (verification only)

- [ ] **Step 1: Run the new file in full**

Run: `python -m pytest tests/test_acceptance/test_discord_acceptance_criteria.py -v`
Expected: 7 passed.

- [ ] **Step 2: Run the entire test suite**

Run: `python -m pytest`
Expected: all green (the previous baseline was 333 passed; this adds 7 → expect 340 passed). If the baseline differs, report the number, not a failure.

- [ ] **Step 3: Type-check and lint**

Run: `python -m mypy src tests && python -m ruff check src tests`
Expected: no errors. If `ruff` flags line length, wrap the offending line; if `mypy` flags the `_block`/`_make_host` helpers, keep the `# type: ignore[attr-defined]` already present on `_block` and add narrow, justified ignores only where a real type cannot be expressed — do not loosen assertions.

- [ ] **Step 4: Final commit (if Step 3 required any wrapping/ignore fixes)**

```bash
git add tests/test_acceptance/test_discord_acceptance_criteria.py
git commit -m "style(discord-host): lint/type fixups for the Phase-1 acceptance suite (#56)"
```

---

## Self-review notes (for the reviewer)

- **Spec coverage:** Tasks 1–7 map one-to-one to the seven criteria in the design doc (P1-#1…#5, host-agnostic, explicit-invocation). Task 8 is verification.
- **No production changes:** the suite asserts existing behavior; any failure is a finding, not a license to edit `src/`.
- **Determinism:** `random.Random(0)` (natural 13), `mint=lambda: DELTA`, and `_until` for worker synchronization are used consistently across tasks.
- **No-model proof:** Tasks 2 and 4 wrap the round-trip in `assert_no_model_calls()`; the recorder contextvar propagates into the `asyncio.to_thread` worker because `to_thread` copies the context.
