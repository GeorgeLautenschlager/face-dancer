# Mock Hosts + Turn Harness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build two mock hosts (an engine-like `StructuredHost`, a dumb `ProseHost`) plus a turn harness, proving one character bundle plays a full turn against either host unchanged (AC9).

**Architecture:** A new leaf package `src/face_dancer/hosts/` sitting *above* the resolution spine. A `Host` Protocol is the #26 `Session` seam plus `world_acts()`. `StructuredHost` mechanizes surfaced claim effects (SCALE/NEGATE, GRANT_SAVE→roll) and validates affordance; `ProseHost` reads claim strings and commits proposes raw. A `harness` wires a `Bundle` into a `ResolutionLoop` and drives one outbound+inbound turn. Hosts are test doubles — they adjudicate and originate a *configured* world event; they do not simulate a world.

**Tech Stack:** Python 3, pydantic v2, pytest, `mypy --strict`, ruff (line-length 100, double quotes, `select E/F/I/UP/B/SIM`). The spec is `docs/superpowers/specs/2026-06-14-mock-hosts-harness-design.md`.

---

## Conventions (read once before starting)

- **Worktree:** all work happens in this worktree (`.claude/worktrees/issue-27-hosts`, branch `worktree-issue-27-hosts`). The package is editable-installed from the *main* checkout, so **run every command with `PYTHONPATH="$PWD/src"`** (and `MYPYPATH="$PWD/src"` for mypy) from the worktree root, or the new `hosts` modules won't be importable.
- **Verification commands** (run from worktree root):
  - Tests: `PYTHONPATH="$PWD/src" python -m pytest -q`
  - Types: `MYPYPATH="$PWD/src" python -m mypy src` (config: `strict = true`, `files = ["src"]` — tests are NOT type-checked)
  - Lint: `python -m ruff check src tests && python -m ruff format --check src tests`
- **Baseline:** 212 tests pass at the start. After all tasks, expect ~212 + the new host tests, all green.
- **Re-export discipline:** `hosts/__init__.py` keeps its existing module docstring; each task appends its names to a sorted import block and an explicit `__all__`, mirroring `resolution/__init__.py` and `rider/__init__.py`.

### Relevant existing types (already on `main` — do not modify)

```python
# face_dancer.protocol
class Envelope(BaseModel):            # correlation_id: UUID (required); message_id, schema_version, type
class ProposeDelta(Envelope):  delta: Delta
class ApplyDelta(Envelope):    delta: Delta
class Contest(Envelope):       claims: list[Claim]
class Intent(Envelope):        action: str; target: str | None; narration: str | None
class RequestRoll(Envelope):   kind: str; dc: int | None
class RollResult(Envelope):    natural: int; modifier: int; total: int   # validator: total == natural + modifier
class Delta(BaseModel):        op: EffectOp; tags: frozenset[str]; payload: dict[str, Any]
class Claim(BaseModel):        claim: str; effect: ClaimEffect | None
class ClaimEffect(BaseModel):  op: EffectOp; payload: dict[str, Any]
class EffectOp(StrEnum):       REDUCE, SCALE, NEGATE, GRANT_SAVE, MODIFY_ROLL, REPLACE

# face_dancer.membrane
class NullModelGateway(ModelGateway):  # NullModelGateway() — no-arg construction works

# face_dancer.resolution
class ResolutionLoop:  __init__(self, *, sheet, rider, state, gateway, rng=None)
                       resolve_inbound(self, propose, session) -> Applied[DynamicState]
                       resolve_outbound(self, intent, session) -> Applied[DynamicState]
# Applied[DynamicState] has `.result` (the mutated DynamicState)

# face_dancer.bundle
class Bundle(BaseModel):  sheet: Sheet; state: DynamicState; rider: Rider; serialize()->str; deserialize(raw)->Bundle

# face_dancer.sheet / state / rider
class Sheet(BaseModel):        modifiers: dict[str, int]; modifier(kind)->int
class DynamicState(BaseModel): hp: int; resources: dict[str, int]
class Rider(BaseModel):        clauses: list[Clause]
class Clause(BaseModel):       claim: str; trigger: Trigger; kind: Literal["mechanical","judgment"]; source: str; effect: RiderEffect | None; order
class Trigger(BaseModel):      tags: frozenset[str]
class RiderEffect(BaseModel):  op: EffectOp; payload: dict[str, Any]
```

A mechanical rider clause's `RiderEffect(op, payload)` surfaces (via `auto_contest`) as a `Claim` with `ClaimEffect(op, payload)` carrying the **same payload dict** — that is the seam the structured host reads.

---

## Task 1: Package skeleton — `Host` Protocol + `AffordanceError`

**Files:**
- Create: `src/face_dancer/hosts/base.py`
- Modify: `src/face_dancer/hosts/__init__.py` (add re-exports; keep docstring)
- Create: `tests/test_hosts/__init__.py`
- Test: `tests/test_hosts/test_base.py`

- [ ] **Step 1: Create the test package init**

Create `tests/test_hosts/__init__.py` (empty file).

- [ ] **Step 2: Write the failing test**

Create `tests/test_hosts/test_base.py`:

```python
"""Tests for the host seam: AffordanceError and the Host Protocol surface."""

from face_dancer.hosts import AffordanceError, Host


def test_affordance_error_is_an_exception() -> None:
    assert issubclass(AffordanceError, Exception)
    with __import__("pytest").raises(AffordanceError):
        raise AffordanceError("nope")


def test_host_protocol_is_importable_and_structural() -> None:
    # Host is a typing.Protocol; a class with the four methods conforms.
    class _Fake:
        def adjudicate_intent(self, intent: object) -> object: ...
        def adjudicate_propose(self, propose: object, contest: object) -> object: ...
        def adjudicate_roll(self, result: object) -> object: ...
        def world_acts(self) -> object: ...

    def _takes_host(h: Host) -> Host:
        return h

    # No runtime assertion needed beyond construction; this documents the seam.
    assert _takes_host(_Fake()) is not None  # type: ignore[arg-type]
```

- [ ] **Step 3: Run test to verify it fails**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_base.py -v`
Expected: FAIL with `ImportError` / `ModuleNotFoundError` (no `AffordanceError`/`Host` in `face_dancer.hosts`).

- [ ] **Step 4: Create `base.py`**

Create `src/face_dancer/hosts/base.py`:

```python
"""The host seam: the Session adjudication Protocol plus a configured world event."""

from typing import Protocol

from face_dancer.protocol import (
    ApplyDelta,
    Contest,
    Intent,
    ProposeDelta,
    RequestRoll,
    RollResult,
)


class AffordanceError(Exception):
    """A host rejected an intent whose action it does not permit (affordance is host-owned)."""


class Host(Protocol):
    """A mock host: the Session adjudication seam plus a configured world event.

    Structurally a resolution Session (the three adjudicate_* verdicts), with
    world_acts() so a turn's inbound event has an origin. A real host wires these
    to transport and a real world; these mocks return scenario-configured messages.
    """

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta: ...

    def adjudicate_propose(
        self, propose: ProposeDelta, contest: Contest | None
    ) -> RequestRoll | ApplyDelta: ...

    def adjudicate_roll(self, result: RollResult) -> ApplyDelta: ...

    def world_acts(self) -> ProposeDelta | None: ...
```

- [ ] **Step 5: Wire `__init__.py`**

Edit `src/face_dancer/hosts/__init__.py` — keep the existing docstring, then append:

```python
from face_dancer.hosts.base import AffordanceError, Host

__all__ = [
    "AffordanceError",
    "Host",
]
```

- [ ] **Step 6: Run test to verify it passes**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_base.py -v`
Expected: PASS (2 tests).

- [ ] **Step 7: Types + lint + full suite**

Run:
```bash
MYPYPATH="$PWD/src" python -m mypy src
python -m ruff check src tests && python -m ruff format --check src tests
PYTHONPATH="$PWD/src" python -m pytest -q
```
Expected: mypy clean, ruff clean, all tests pass (214).

- [ ] **Step 8: Commit**

```bash
git add src/face_dancer/hosts/base.py src/face_dancer/hosts/__init__.py tests/test_hosts/
git commit -m "feat(hosts): Host Protocol seam and AffordanceError (issue #27)"
```

---

## Task 2: `ProseHost` — the dumb, prose-only fallback

**Files:**
- Create: `src/face_dancer/hosts/prose.py`
- Modify: `src/face_dancer/hosts/__init__.py`
- Test: `tests/test_hosts/test_prose.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_hosts/test_prose.py`:

```python
"""Tests for ProseHost: reads claim strings, commits proposes unchanged, never rolls."""

from uuid import uuid4

import pytest

from face_dancer.hosts import ProseHost
from face_dancer.protocol import (
    ApplyDelta,
    Claim,
    Contest,
    Delta,
    EffectOp,
    Intent,
    ProposeDelta,
    RollResult,
)


def _propose(cid, *, amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def test_commits_contested_propose_unchanged_and_records_prose() -> None:
    cid = uuid4()
    host = ProseHost()
    contest = Contest(correlation_id=cid, claims=[Claim(claim="I resist fire")])
    out = host.adjudicate_propose(_propose(cid, amount=10), contest)
    assert isinstance(out, ApplyDelta)
    assert out.correlation_id == cid
    assert out.delta.payload["amount"] == 10  # full strength: no mechanization
    assert host.read_claims == ["I resist fire"]


def test_uncontested_propose_commits_unchanged_with_no_prose() -> None:
    cid = uuid4()
    host = ProseHost()
    out = host.adjudicate_propose(_propose(cid, amount=7), None)
    assert out.delta.payload["amount"] == 7
    assert host.read_claims == []


def test_adjudicate_intent_returns_configured_propose() -> None:
    cid = uuid4()
    propose = _propose(cid, amount=3)
    host = ProseHost(intent_propose=propose)
    assert host.adjudicate_intent(Intent(correlation_id=cid, action="cast")) is propose


def test_adjudicate_roll_raises_not_implemented() -> None:
    host = ProseHost()
    with pytest.raises(NotImplementedError):
        host.adjudicate_roll(RollResult(correlation_id=uuid4(), natural=13, modifier=0, total=13))


def test_world_acts_returns_configured_event() -> None:
    cid = uuid4()
    event = _propose(cid, amount=5)
    host = ProseHost(world_event=event)
    assert host.world_acts() is event


def test_world_acts_defaults_to_none() -> None:
    assert ProseHost().world_acts() is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_prose.py -v`
Expected: FAIL with `ImportError` (no `ProseHost`).

- [ ] **Step 3: Create `prose.py`**

Create `src/face_dancer/hosts/prose.py`:

```python
"""The prose host: a dumb, prose-only test double that commits proposes unchanged."""

from face_dancer.protocol import ApplyDelta, Contest, Intent, ProposeDelta, RollResult


class ProseHost:
    """A dumb, prose-only host: reads claim strings, commits proposes unchanged.

    The progressive-enhancement fallback — it cannot mechanize ClaimEffects, so a
    contested propose commits at full strength. Configured with the propose it
    returns for the character's intent and the world event it originates.
    """

    def __init__(
        self,
        *,
        intent_propose: ProposeDelta | None = None,
        world_event: ProposeDelta | None = None,
    ) -> None:
        self._intent_propose = intent_propose
        self._world_event = world_event
        self.read_claims: list[str] = []

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta:
        assert self._intent_propose is not None
        return self._intent_propose

    def adjudicate_propose(
        self, propose: ProposeDelta, contest: Contest | None
    ) -> ApplyDelta:
        if contest is not None:
            self.read_claims.extend(claim.claim for claim in contest.claims)
        return ApplyDelta(correlation_id=propose.correlation_id, delta=propose.delta)

    def adjudicate_roll(self, result: RollResult) -> ApplyDelta:
        raise NotImplementedError("a prose host does not request rolls")

    def world_acts(self) -> ProposeDelta | None:
        return self._world_event
```

- [ ] **Step 4: Wire `__init__.py`**

Edit `src/face_dancer/hosts/__init__.py` so the import block and `__all__` read (sorted):

```python
from face_dancer.hosts.base import AffordanceError, Host
from face_dancer.hosts.prose import ProseHost

__all__ = [
    "AffordanceError",
    "Host",
    "ProseHost",
]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_prose.py -v`
Expected: PASS (6 tests).

- [ ] **Step 6: Types + lint + full suite**

Run:
```bash
MYPYPATH="$PWD/src" python -m mypy src
python -m ruff check src tests && python -m ruff format --check src tests
PYTHONPATH="$PWD/src" python -m pytest -q
```
Expected: all clean/green.

- [ ] **Step 7: Commit**

```bash
git add src/face_dancer/hosts/prose.py src/face_dancer/hosts/__init__.py tests/test_hosts/test_prose.py
git commit -m "feat(hosts): ProseHost — dumb prose-only fallback (issue #27)"
```

---

## Task 3: `StructuredHost` — engine-like mechanization, roll pair, affordance

**Files:**
- Create: `src/face_dancer/hosts/structured.py`
- Modify: `src/face_dancer/hosts/__init__.py`
- Test: `tests/test_hosts/test_structured.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_hosts/test_structured.py`:

```python
"""Tests for StructuredHost: mechanizes claims, drives the roll pair, validates affordance."""

from uuid import uuid4

import pytest

from face_dancer.hosts import AffordanceError, StructuredHost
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


def _propose(cid, *, amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _contest(cid, *effects: ClaimEffect) -> Contest:
    return Contest(
        correlation_id=cid,
        claims=[Claim(claim="surfaced", effect=e) for e in effects],
    )


def test_scale_halves_a_reduce_amount() -> None:
    cid = uuid4()
    host = StructuredHost()
    contest = _contest(cid, ClaimEffect(op=EffectOp.SCALE, payload={"factor": 0.5}))
    out = host.adjudicate_propose(_propose(cid, amount=10), contest)
    assert isinstance(out, ApplyDelta)
    assert out.correlation_id == cid
    assert out.delta.payload["amount"] == 5


def test_negate_zeroes_a_reduce_amount() -> None:
    cid = uuid4()
    host = StructuredHost()
    contest = _contest(cid, ClaimEffect(op=EffectOp.NEGATE))
    out = host.adjudicate_propose(_propose(cid, amount=10), contest)
    assert out.delta.payload["amount"] == 0


def test_uncontested_propose_commits_unchanged() -> None:
    cid = uuid4()
    host = StructuredHost()
    out = host.adjudicate_propose(_propose(cid, amount=8), None)
    assert isinstance(out, ApplyDelta)
    assert out.delta.payload["amount"] == 8


def test_grant_save_returns_a_request_roll() -> None:
    cid = uuid4()
    host = StructuredHost(save_dc=15)
    contest = _contest(
        cid, ClaimEffect(op=EffectOp.GRANT_SAVE, payload={"kind": "dexterity_save"})
    )
    out = host.adjudicate_propose(_propose(cid, amount=10), contest)
    assert isinstance(out, RequestRoll)
    assert out.correlation_id == cid
    assert out.kind == "dexterity_save"
    assert out.dc == 15


def test_adjudicate_roll_halves_on_save_pass() -> None:
    cid = uuid4()
    host = StructuredHost(save_dc=15)
    host.adjudicate_propose(
        _propose(cid, amount=10),
        _contest(cid, ClaimEffect(op=EffectOp.GRANT_SAVE)),
    )
    out = host.adjudicate_roll(RollResult(correlation_id=cid, natural=13, modifier=3, total=16))
    assert isinstance(out, ApplyDelta)
    assert out.correlation_id == cid
    assert out.delta.payload["amount"] == 5  # 16 >= 15 -> halved


def test_adjudicate_roll_keeps_full_on_save_fail() -> None:
    cid = uuid4()
    host = StructuredHost(save_dc=15)
    host.adjudicate_propose(
        _propose(cid, amount=10),
        _contest(cid, ClaimEffect(op=EffectOp.GRANT_SAVE)),
    )
    out = host.adjudicate_roll(RollResult(correlation_id=cid, natural=5, modifier=3, total=8))
    assert out.delta.payload["amount"] == 10  # 8 < 15 -> full


def test_illegal_intent_action_raises_affordance_error() -> None:
    cid = uuid4()
    host = StructuredHost(legal_actions=frozenset({"attack"}))
    with pytest.raises(AffordanceError):
        host.adjudicate_intent(Intent(correlation_id=cid, action="fly"))


def test_permitted_intent_returns_configured_propose() -> None:
    cid = uuid4()
    propose = _propose(cid, amount=2)
    host = StructuredHost(legal_actions=frozenset({"attack"}), intent_propose=propose)
    assert host.adjudicate_intent(Intent(correlation_id=cid, action="attack")) is propose


def test_world_acts_returns_configured_event() -> None:
    cid = uuid4()
    event = _propose(cid, amount=4)
    host = StructuredHost(world_event=event)
    assert host.world_acts() is event
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_structured.py -v`
Expected: FAIL with `ImportError` (no `StructuredHost`).

- [ ] **Step 3: Create `structured.py`**

Create `src/face_dancer/hosts/structured.py`:

```python
"""The structured host: an engine-like test double that mechanizes claim effects."""

from face_dancer.hosts.base import AffordanceError
from face_dancer.protocol import (
    ApplyDelta,
    Claim,
    Contest,
    Delta,
    EffectOp,
    Intent,
    ProposeDelta,
    RequestRoll,
    RollResult,
)


class StructuredHost:
    """An engine-like host: mechanizes claim effects, validates affordance, rolls.

    Reads each surfaced ClaimEffect and applies it to a reduce amount (SCALE/NEGATE);
    a GRANT_SAVE claim gates the change behind a roll. Validates an intent's action
    against a configured legal-action set. Configured with the intent-propose and
    the world event it originates, and the save DC.
    """

    def __init__(
        self,
        *,
        legal_actions: frozenset[str] = frozenset(),
        intent_propose: ProposeDelta | None = None,
        world_event: ProposeDelta | None = None,
        save_dc: int = 10,
    ) -> None:
        self._legal_actions = legal_actions
        self._intent_propose = intent_propose
        self._world_event = world_event
        self._save_dc = save_dc
        self._pending: ProposeDelta | None = None

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta:
        if intent.action not in self._legal_actions:
            raise AffordanceError(f"action {intent.action!r} is not permitted")
        assert self._intent_propose is not None
        return self._intent_propose

    def adjudicate_propose(
        self, propose: ProposeDelta, contest: Contest | None
    ) -> RequestRoll | ApplyDelta:
        claims = contest.claims if contest is not None else []
        for claim in claims:
            if claim.effect is not None and claim.effect.op is EffectOp.GRANT_SAVE:
                self._pending = propose
                kind = str(claim.effect.payload.get("kind", "saving_throw"))
                return RequestRoll(
                    correlation_id=propose.correlation_id, kind=kind, dc=self._save_dc
                )
        delta = self._mechanize(propose.delta, claims)
        return ApplyDelta(correlation_id=propose.correlation_id, delta=delta)

    def adjudicate_roll(self, result: RollResult) -> ApplyDelta:
        assert self._pending is not None
        propose = self._pending
        self._pending = None
        amount = int(propose.delta.payload.get("amount", 0))
        final = amount // 2 if result.total >= self._save_dc else amount
        delta = Delta(
            op=propose.delta.op,
            tags=propose.delta.tags,
            payload={**propose.delta.payload, "amount": final},
        )
        return ApplyDelta(correlation_id=result.correlation_id, delta=delta)

    def world_acts(self) -> ProposeDelta | None:
        return self._world_event

    @staticmethod
    def _mechanize(delta: Delta, claims: list[Claim]) -> Delta:
        payload = dict(delta.payload)
        amount = int(payload.get("amount", 0))
        for claim in claims:
            effect = claim.effect
            if effect is None:
                continue
            if effect.op is EffectOp.SCALE:
                amount = int(amount * float(effect.payload.get("factor", 1)))
            elif effect.op is EffectOp.NEGATE:
                amount = 0
        payload["amount"] = amount
        return Delta(op=delta.op, tags=delta.tags, payload=payload)
```

- [ ] **Step 4: Wire `__init__.py`**

Edit `src/face_dancer/hosts/__init__.py` so it reads (sorted):

```python
from face_dancer.hosts.base import AffordanceError, Host
from face_dancer.hosts.prose import ProseHost
from face_dancer.hosts.structured import StructuredHost

__all__ = [
    "AffordanceError",
    "Host",
    "ProseHost",
    "StructuredHost",
]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_structured.py -v`
Expected: PASS (9 tests).

- [ ] **Step 6: Types + lint + full suite**

Run:
```bash
MYPYPATH="$PWD/src" python -m mypy src
python -m ruff check src tests && python -m ruff format --check src tests
PYTHONPATH="$PWD/src" python -m pytest -q
```
Expected: all clean/green.

- [ ] **Step 7: Commit**

```bash
git add src/face_dancer/hosts/structured.py src/face_dancer/hosts/__init__.py tests/test_hosts/test_structured.py
git commit -m "feat(hosts): StructuredHost — mechanize claims, roll pair, affordance (issue #27)"
```

---

## Task 4: The harness — `build_loop`, `play_turn`, `TurnRecord`

**Files:**
- Create: `src/face_dancer/hosts/harness.py`
- Modify: `src/face_dancer/hosts/__init__.py`
- Test: `tests/test_hosts/test_harness.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_hosts/test_harness.py`:

```python
"""Tests for the turn harness: build_loop wires a bundle; play_turn drives one turn."""

import random
from uuid import uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts import StructuredHost, TurnRecord, build_loop, play_turn
from face_dancer.membrane import NullModelGateway
from face_dancer.protocol import Delta, EffectOp, Intent, ProposeDelta
from face_dancer.state import DynamicState


def _bundle(hp: int = 20) -> Bundle:
    return Bundle(name="Tester", state=DynamicState(hp=hp))


def _reduce_hp(cid, amount: int) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE, tags=frozenset(), payload={"target": "hp", "amount": amount}
        ),
    )


def test_build_loop_wires_the_bundle_artifacts() -> None:
    bundle = _bundle()
    gateway = NullModelGateway()
    rng = random.Random(0)
    loop = build_loop(bundle, gateway=gateway, rng=rng)
    assert loop.sheet is bundle.sheet
    assert loop.state is bundle.state
    assert loop.rider is bundle.rider
    assert loop.gateway is gateway
    assert loop.rng is rng


def test_play_turn_runs_both_directions() -> None:
    cid_out, cid_in = uuid4(), uuid4()
    bundle = _bundle(hp=20)
    host = StructuredHost(
        legal_actions=frozenset({"strike"}),
        intent_propose=_reduce_hp(cid_out, 3),
        world_event=_reduce_hp(cid_in, 5),
    )
    loop = build_loop(bundle, gateway=NullModelGateway())
    record = play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="strike"))
    assert isinstance(record, TurnRecord)
    assert record.outbound.result.hp == 17  # 20 - 3 (self-caused)
    assert record.inbound is not None
    assert record.inbound.result.hp == 12  # 17 - 5 (world-caused)


def test_play_turn_with_no_world_event_yields_none_inbound() -> None:
    cid = uuid4()
    bundle = _bundle(hp=20)
    host = StructuredHost(
        legal_actions=frozenset({"wait"}),
        intent_propose=_reduce_hp(cid, 1),
        world_event=None,
    )
    loop = build_loop(bundle, gateway=NullModelGateway())
    record = play_turn(loop, host, intent=Intent(correlation_id=cid, action="wait"))
    assert record.outbound.result.hp == 19
    assert record.inbound is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_harness.py -v`
Expected: FAIL with `ImportError` (no `build_loop`/`play_turn`/`TurnRecord`).

- [ ] **Step 3: Create `harness.py`**

Create `src/face_dancer/hosts/harness.py`:

```python
"""The turn harness: wire a bundle into a loop and drive one full turn."""

import random
from dataclasses import dataclass

from face_dancer.bundle import Bundle
from face_dancer.hosts.base import Host
from face_dancer.membrane import Applied, ModelGateway
from face_dancer.protocol import Intent
from face_dancer.resolution import ResolutionLoop
from face_dancer.state import DynamicState


@dataclass
class TurnRecord:
    """The two committed results of a full turn: the character's action, then the world's."""

    outbound: Applied[DynamicState]
    inbound: Applied[DynamicState] | None


def build_loop(
    bundle: Bundle, *, gateway: ModelGateway, rng: random.Random | None = None
) -> ResolutionLoop:
    """Wire a bundle's sheet/state/rider into a ResolutionLoop with the given mind."""
    return ResolutionLoop(
        sheet=bundle.sheet,
        rider=bundle.rider,
        state=bundle.state,
        gateway=gateway,
        rng=rng,
    )


def play_turn(loop: ResolutionLoop, host: Host, *, intent: Intent) -> TurnRecord:
    """Run a full turn: the character acts (outbound), then the world acts (inbound)."""
    outbound = loop.resolve_outbound(intent, host)
    event = host.world_acts()
    inbound = loop.resolve_inbound(event, host) if event is not None else None
    return TurnRecord(outbound=outbound, inbound=inbound)
```

- [ ] **Step 4: Wire `__init__.py`**

Edit `src/face_dancer/hosts/__init__.py` so it reads (sorted):

```python
from face_dancer.hosts.base import AffordanceError, Host
from face_dancer.hosts.harness import TurnRecord, build_loop, play_turn
from face_dancer.hosts.prose import ProseHost
from face_dancer.hosts.structured import StructuredHost

__all__ = [
    "AffordanceError",
    "Host",
    "ProseHost",
    "StructuredHost",
    "TurnRecord",
    "build_loop",
    "play_turn",
]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_harness.py -v`
Expected: PASS (3 tests).

- [ ] **Step 6: Types + lint + full suite**

Run:
```bash
MYPYPATH="$PWD/src" python -m mypy src
python -m ruff check src tests && python -m ruff format --check src tests
PYTHONPATH="$PWD/src" python -m pytest -q
```
Expected: all clean/green.

- [ ] **Step 7: Commit**

```bash
git add src/face_dancer/hosts/harness.py src/face_dancer/hosts/__init__.py tests/test_hosts/test_harness.py
git commit -m "feat(hosts): turn harness — build_loop, play_turn, TurnRecord (issue #27)"
```

---

## Task 5: AC9 host-agnostic DoD + public-API check

**Files:**
- Test: `tests/test_hosts/test_ac9_host_agnostic.py`
- Test: `tests/test_hosts/test_api.py`

No new source — this task proves the whole package on one bundle and locks the re-export surface.

- [ ] **Step 1: Write the AC9 DoD test**

Create `tests/test_hosts/test_ac9_host_agnostic.py`:

```python
"""AC9: one bundle plays a full turn against two hosts unchanged; only outcomes differ."""

from uuid import uuid4

from face_dancer.bundle import Bundle
from face_dancer.hosts import ProseHost, StructuredHost, build_loop, play_turn
from face_dancer.membrane import NullModelGateway
from face_dancer.protocol import Delta, EffectOp, Intent, ProposeDelta
from face_dancer.rider import Clause, Rider, RiderEffect, Trigger
from face_dancer.state import DynamicState


def _fire_resistant_bundle() -> Bundle:
    """A character with HP 20 and a mechanical fire-resistance clause (SCALE 0.5)."""
    clause = Clause(
        claim="I resist fire",
        trigger=Trigger(tags=frozenset({"fire"})),
        kind="mechanical",
        source="test",
        effect=RiderEffect(op=EffectOp.SCALE, payload={"factor": 0.5}),
    )
    return Bundle(
        name="Salamander",
        state=DynamicState(hp=20, resources={"potion": 3}),
        rider=Rider(clauses=[clause]),
    )


def _use_potion(cid) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset(),
            payload={"target": "resources", "key": "potion", "amount": 1},
        ),
    )


def _incoming_fire(cid, amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


def _play_against(host_factory) -> tuple[int, int]:
    """Deserialize the shared bundle, build a loop identically, play one turn.

    Returns (final_hp, final_potion). The world deals 10 fire; the character first
    spends a potion. host_factory(cid_out, cid_in) supplies the configured host.
    """
    serialized = _fire_resistant_bundle().serialize()
    bundle = Bundle.deserialize(serialized)
    cid_out, cid_in = uuid4(), uuid4()
    host = host_factory(cid_out, cid_in)
    loop = build_loop(bundle, gateway=NullModelGateway())  # identical wiring for both
    play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="use_item"))
    return bundle.state.hp, bundle.state.resources["potion"]


def test_structured_host_mechanizes_fire_resistance() -> None:
    def factory(cid_out, cid_in):
        return StructuredHost(
            legal_actions=frozenset({"use_item"}),
            intent_propose=_use_potion(cid_out),
            world_event=_incoming_fire(cid_in, 10),
        )

    hp, potion = _play_against(factory)
    assert hp == 15  # 20 - (10 * 0.5): resistance mechanized
    assert potion == 2  # the outbound action committed too


def test_prose_host_takes_fire_at_full_strength() -> None:
    def factory(cid_out, cid_in):
        return ProseHost(
            intent_propose=_use_potion(cid_out),
            world_event=_incoming_fire(cid_in, 10),
        )

    hp, potion = _play_against(factory)
    assert hp == 10  # 20 - 10: prose reads the claim but cannot mechanize it
    assert potion == 2


def test_same_bundle_diverges_only_by_host_capability() -> None:
    def structured(cid_out, cid_in):
        return StructuredHost(
            legal_actions=frozenset({"use_item"}),
            intent_propose=_use_potion(cid_out),
            world_event=_incoming_fire(cid_in, 10),
        )

    def prose(cid_out, cid_in):
        return ProseHost(
            intent_propose=_use_potion(cid_out),
            world_event=_incoming_fire(cid_in, 10),
        )

    structured_hp, _ = _play_against(structured)
    prose_hp, _ = _play_against(prose)
    # Same character, same wiring, same world event — outcome differs only by host.
    assert structured_hp == 15
    assert prose_hp == 10
    assert structured_hp != prose_hp


def test_prose_host_read_the_resistance_claim_prose() -> None:
    cid_out, cid_in = uuid4(), uuid4()
    bundle = Bundle.deserialize(_fire_resistant_bundle().serialize())
    host = ProseHost(
        intent_propose=_use_potion(cid_out),
        world_event=_incoming_fire(cid_in, 10),
    )
    loop = build_loop(bundle, gateway=NullModelGateway())
    play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="use_item"))
    # It surfaced and "read" the claim prose — it just couldn't act on it mechanically.
    assert "I resist fire" in host.read_claims
```

- [ ] **Step 2: Run the AC9 test to verify it passes**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_ac9_host_agnostic.py -v`
Expected: PASS (4 tests). (All source already exists; this is an integration proof.)

If any assertion fails, do NOT change the test's expected numbers — investigate the source. The expected values (structured HP 15, prose HP 10, potion 2) are the contract.

- [ ] **Step 3: Write the public-API test**

Create `tests/test_hosts/test_api.py`:

```python
"""The hosts package re-exports its full public surface."""

import face_dancer.hosts as hosts


def test_public_api_is_reexported() -> None:
    for name in (
        "AffordanceError",
        "Host",
        "ProseHost",
        "StructuredHost",
        "TurnRecord",
        "build_loop",
        "play_turn",
    ):
        assert hasattr(hosts, name), name


def test_all_matches_exports() -> None:
    assert set(hosts.__all__) == {
        "AffordanceError",
        "Host",
        "ProseHost",
        "StructuredHost",
        "TurnRecord",
        "build_loop",
        "play_turn",
    }
```

- [ ] **Step 4: Run the API test to verify it passes**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_hosts/test_api.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Full verification**

Run:
```bash
MYPYPATH="$PWD/src" python -m mypy src
python -m ruff check src tests && python -m ruff format --check src tests
PYTHONPATH="$PWD/src" python -m pytest -q
```
Expected: mypy clean, ruff clean, all tests green (baseline 212 + ~26 new host tests).

- [ ] **Step 6: Commit**

```bash
git add tests/test_hosts/test_ac9_host_agnostic.py tests/test_hosts/test_api.py
git commit -m "test(hosts): AC9 host-agnostic proof and public-API check (issue #27)"
```

---

## Self-review notes (spec coverage)

- **Host = Session + world_acts** → Task 1 (`base.py`).
- **StructuredHost mechanizes (SCALE/NEGATE), GRANT_SAVE→roll pair, affordance** → Task 3 + tests.
- **ProseHost commits raw, reads prose, no roll (NotImplementedError), no affordance** → Task 2 + tests.
- **Every host message shares correlation_id** → asserted in Tasks 2/3 (`out.correlation_id == cid`) and structurally in `adjudicate_roll` (`result.correlation_id`).
- **Harness build_loop / play_turn / TurnRecord, both directions, None inbound** → Task 4 + tests.
- **AC9: one bundle, two hosts, identical wiring, divergent outcomes (15 vs 10)** → Task 5.
- **Re-export surface** → Task 5 `test_api.py`.
- **Out of scope** (no world sim, no real gateway, no transport, no loop/protocol changes) → honored; no source outside `hosts/` is touched.

## Verification (end-to-end)

From the worktree root:

```bash
MYPYPATH="$PWD/src" python -m mypy src                         # strict, clean
python -m ruff check src tests && python -m ruff format --check src tests   # clean
PYTHONPATH="$PWD/src" python -m pytest -q                      # all green
```

The DoD is `tests/test_hosts/test_ac9_host_agnostic.py`: the same serialized bundle, deserialized and wired into a loop the identical way, yields HP 15 against the `StructuredHost` and HP 10 against the `ProseHost` — host-agnostic character proven.
