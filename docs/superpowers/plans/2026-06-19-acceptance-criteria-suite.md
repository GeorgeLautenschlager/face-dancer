# Acceptance-Criteria Suite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the v0 acceptance-criteria suite (brief §9): one end-to-end test per criterion (AC1–AC10), proving the model-free guarantees via instrumentation.

**Architecture:** A single new test package `tests/test_acceptance/` with one module holding ten `test_acNN_*` tests over the already-built modules. No `src/` changes — this is the executable contract. Model-free criteria assert "no model call" via a thin `assert_no_model_calls()` wrapper around `recorded_model_calls()`.

**Tech Stack:** Python 3, pytest, ruff (line-length 100, double quotes, `select E/F/I/UP/B/SIM`). Spec: `docs/superpowers/specs/2026-06-19-acceptance-criteria-suite-design.md`.

---

## Conventions (read once)

- **Worktree:** all work happens in this worktree (`.claude/worktrees/issue-28-acceptance`, branch `worktree-issue-28-acceptance`, off `main` which already includes #27). Commit here.
- **PYTHONPATH:** `face_dancer` is editable-installed from a *different* checkout. Run pytest from the worktree root with `PYTHONPATH="$PWD/src"`. (This issue adds no `src/`, so the installed package already has every symbol the tests import — but use the prefix for consistency and safety.)
- **Verification commands** (worktree root):
  - Suite: `PYTHONPATH="$PWD/src" python -m pytest tests/test_acceptance/ -v`
  - Full: `PYTHONPATH="$PWD/src" python -m pytest -q`
  - Lint: `python -m ruff check src tests && python -m ruff format --check src tests`
- **Baseline:** 240 tests pass at the start. After this task expect 250.
- **This is not a fail-first TDD cycle.** Every module the suite drives (`apply`, `auto_contest`, `roll`, `DecisionPolicy`, `PerceptionScopeFilter`, the hosts/harness, `Bundle`) is already built and merged. The tests are the deliverable and PASS the moment the file is created. **Do not change any expected number to force a pass** — the values (seed-0 natural 13, AC9 HP 15/10, AC3 hp 16, AC10 potion 2 / hp 15) are the contract, verified against `main`. If a test fails, investigate `src` and report `NEEDS_CONTEXT`/`BLOCKED` rather than altering an assertion.

---

## Task 1: The acceptance-criteria suite

**Files:**
- Create: `tests/test_acceptance/__init__.py` (empty)
- Create: `tests/test_acceptance/test_acceptance_criteria.py`

- [ ] **Step 1: Create the test package init**

Create `tests/test_acceptance/__init__.py` as an empty file.

- [ ] **Step 2: Create the AC suite module**

Create `tests/test_acceptance/test_acceptance_criteria.py` with exactly this content (verified green + ruff-clean against `main`):

```python
"""The v0 acceptance-criteria suite (brief §9): one end-to-end test per AC.

Each test drives the real production path the criterion describes and asserts the
criterion's observable guarantee. Model-free criteria additionally prove "no model
call" via instrumentation (assert_no_model_calls / recorded_model_calls) — asserted,
not assumed. This file reads top-to-bottom as the executable v0 contract.
"""

import random
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

from face_dancer.bundle import Bundle
from face_dancer.capability import Capability
from face_dancer.decision import Candidate, DecisionPolicy, Goals
from face_dancer.hosts import ProseHost, StructuredHost, build_loop, play_turn
from face_dancer.membrane import (
    Applied,
    NullModelGateway,
    Scope,
    recorded_model_calls,
)
from face_dancer.perception import Entity, PerceptionScopeFilter, Scene
from face_dancer.protocol import (
    ApplyDelta,
    Delta,
    EffectOp,
    Intent,
    ProposeDelta,
    RequestRoll,
)
from face_dancer.resolution.apply import apply
from face_dancer.resolution.roll import roll
from face_dancer.rider import Clause, Rider, RiderEffect, Trigger
from face_dancer.sheet import Sheet
from face_dancer.state import DynamicState


@contextmanager
def assert_no_model_calls() -> Iterator[None]:
    """Run a block and assert the model gateway was never invoked inside it."""
    with recorded_model_calls() as rec:
        yield
    assert rec.calls == [], f"expected no model calls, got {[c.path for c in rec.calls]}"


def _fire_clause(*, effect: RiderEffect | None) -> Clause:
    return Clause(
        claim="I resist fire",
        trigger=Trigger(tags=frozenset({"fire"})),
        kind="mechanical",
        source="test",
        effect=effect,
    )


def _fire_propose(*, amount: int = 10) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset({"fire"}),
            payload={"target": "hp", "amount": amount},
        ),
    )


# --- AC1 ---


def test_ac01_mechanical_clause_contests_without_invoking_the_model() -> None:
    """propose_delta tagged `fire` + a mechanical fire-reduction clause -> the
    character emits a `contest` carrying that claim, without invoking the model."""
    from face_dancer.rider import auto_contest

    rider = Rider(
        clauses=[_fire_clause(effect=RiderEffect(op=EffectOp.SCALE, payload={"factor": 0.5}))]
    )
    propose = _fire_propose()
    with assert_no_model_calls():
        contest = auto_contest(propose, rider)
    assert contest is not None
    assert [c.claim for c in contest.claims] == ["I resist fire"]


# --- AC2 ---


def test_ac02_apply_delta_changes_persisted_state_authored_by_code() -> None:
    """Given an apply_delta, the persisted dynamic state reflects the change and a
    re-read returns the updated values — and the write was authored by code."""
    state = DynamicState(hp=20)
    apply_delta = ApplyDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset(), payload={"target": "hp", "amount": 5}),
    )
    with assert_no_model_calls():
        applied = apply(apply_delta, state)
    assert isinstance(applied, Applied)  # code-authored via dispose, not the model
    assert state.hp == 15
    # a re-read (serialize -> deserialize) returns the updated value
    reread = DynamicState.model_validate_json(state.model_dump_json())
    assert reread.hp == 15


# --- AC3 ---


def test_ac03_state_is_non_volatile_across_sessions(tmp_path: object) -> None:
    """A character's state is non-volatile across sessions: load -> play -> unload ->
    reload yields identical state."""
    path = tmp_path / "char.json"  # type: ignore[operator]
    Bundle(name="Roamer", state=DynamicState(hp=20, resources={"potion": 3})).unload(path)

    bundle = Bundle.load(path)
    # play: apply a delta through the code path
    apply(
        ApplyDelta(
            correlation_id=uuid4(),
            delta=Delta(
                op=EffectOp.REDUCE, tags=frozenset(), payload={"target": "hp", "amount": 4}
            ),
        ),
        bundle.state,
    )
    bundle.unload(path)

    reloaded = Bundle.load(path)
    assert reloaded == bundle
    assert reloaded.state.hp == 16


# --- AC4 ---


def test_ac04_roll_uses_own_modifier_computed_in_code() -> None:
    """Given a request_roll, the character rolls using its own modifier (sheet/rider)
    and reports total == natural + modifier, computed in code."""
    sheet = Sheet(modifiers={"dexterity_save": 3})
    request = RequestRoll(correlation_id=uuid4(), kind="dexterity_save", dc=15)
    with assert_no_model_calls():
        result = roll(request, sheet, Rider(), rng=random.Random(0))
    assert result.natural == 13  # seed 0 is pinned
    assert result.modifier == 3
    assert result.total == result.natural + result.modifier == 16


# --- AC5 ---


def test_ac05_model_never_applies_arithmetic_or_auto_contests() -> None:
    """The model is never invoked to apply a delta, perform arithmetic, or auto-contest
    a mechanical clause (instrumentation shows no model call on those paths)."""
    from face_dancer.rider import auto_contest

    state = DynamicState(hp=20)
    rider = Rider(
        clauses=[_fire_clause(effect=RiderEffect(op=EffectOp.SCALE, payload={"factor": 0.5}))]
    )
    with recorded_model_calls() as rec:
        auto_contest(_fire_propose(), rider)  # auto-contest a mechanical clause
        roll(
            RequestRoll(correlation_id=uuid4(), kind="x"), Sheet(), Rider(), rng=random.Random(0)
        )  # arithmetic
        apply(
            ApplyDelta(
                correlation_id=uuid4(),
                delta=Delta(
                    op=EffectOp.REDUCE, tags=frozenset(), payload={"target": "hp", "amount": 1}
                ),
            ),
            state,
        )  # apply a delta
    assert rec.calls == []


# --- AC6 ---


def test_ac06_scoped_perception_keeps_hidden_entities_out_of_intents() -> None:
    """Given a scoped perception payload that omits a hidden entity, none of the
    character's emitted intents reference that entity."""
    scene = Scene(
        entities=[
            Entity(name="goblin"),  # perceivable_with empty -> always perceived
            Entity(name="lurker", perceivable_with=frozenset({"darkvision"})),  # hidden
        ]
    )
    scope = Scope(subject="me", tags=frozenset())  # no darkvision
    filtered = PerceptionScopeFilter().filter(scene, scope)
    assert [e.name for e in filtered.entities] == ["goblin"]  # lurker dropped

    policy = DecisionPolicy(gateway=NullModelGateway())
    strike = Capability(name="strike", description="hit a foe")
    candidates = [Candidate(capability=strike, target=e.name) for e in filtered.entities]
    intent = policy.choose_tactical(candidates, filtered, Goals())
    emitted_targets = {intent.target}
    assert "lurker" not in emitted_targets
    assert "lurker" not in {c.target for c in candidates}


# --- AC7 ---


def test_ac07_decision_policy_selects_tactically_without_a_model_call() -> None:
    """Given two candidate tactical actions, the decision policy selects one via the
    code heuristic with no model call."""
    policy = DecisionPolicy(gateway=NullModelGateway())
    a = Candidate(capability=Capability(name="strike", description="attack"), target="goblin")
    b = Candidate(capability=Capability(name="dodge", description="evade"))
    with assert_no_model_calls():
        intent = policy.choose_tactical([a, b], Scene(), Goals())
    assert intent.action in {"strike", "dodge"}


# --- AC8 ---


def test_ac08_claim_only_clause_surfaces_as_prose() -> None:
    """A rider clause with only a `claim` and no structured `effect` still surfaces in
    a `contest` as prose (progressive-enhancement fallback works)."""
    from face_dancer.rider import auto_contest

    rider = Rider(clauses=[_fire_clause(effect=None)])
    with assert_no_model_calls():
        contest = auto_contest(_fire_propose(), rider)
    assert contest is not None
    assert contest.claims[0].claim == "I resist fire"
    assert contest.claims[0].effect is None  # prose-only, no structured effect


# --- AC9 ---


def _fire_resistant_bundle() -> Bundle:
    return Bundle(
        name="Salamander",
        state=DynamicState(hp=20, resources={"potion": 3}),
        rider=Rider(
            clauses=[_fire_clause(effect=RiderEffect(op=EffectOp.SCALE, payload={"factor": 0.5}))]
        ),
    )


def _use_potion(cid: object) -> ProposeDelta:
    return ProposeDelta(
        correlation_id=cid,
        delta=Delta(
            op=EffectOp.REDUCE,
            tags=frozenset(),
            payload={"target": "resources", "key": "potion", "amount": 1},
        ),
    )


def _play_fire_turn(host_factory: object) -> int:
    bundle = Bundle.deserialize(_fire_resistant_bundle().serialize())
    cid_out, cid_in = uuid4(), uuid4()
    host = host_factory(cid_out, cid_in)  # type: ignore[operator]
    loop = build_loop(bundle, gateway=NullModelGateway())
    play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="use_item"))
    return bundle.state.hp


def test_ac09_same_bundle_is_host_agnostic() -> None:
    """The same character bundle loads against two different mock hosts and plays a turn
    in each with no character-side changes (host-agnostic contract holds)."""

    def structured(cid_out: object, cid_in: object) -> StructuredHost:
        return StructuredHost(
            legal_actions=frozenset({"use_item"}),
            intent_propose=_use_potion(cid_out),
            world_event=_fire_propose(amount=10),
        )

    def prose(cid_out: object, cid_in: object) -> ProseHost:
        return ProseHost(intent_propose=_use_potion(cid_out), world_event=_fire_propose(amount=10))

    assert _play_fire_turn(structured) == 15  # fire resistance mechanized
    assert _play_fire_turn(prose) == 10  # raw, identical wiring


# --- AC10 ---


def test_ac10_self_and_world_caused_resolve_through_one_apply_path() -> None:
    """A self-caused action (intent to use an item) and a world-caused effect (incoming
    damage) both resolve to a state change through the same apply_delta path."""
    bundle = Bundle(name="Tester", state=DynamicState(hp=20, resources={"potion": 3}))
    cid_out, cid_in = uuid4(), uuid4()
    host = StructuredHost(
        legal_actions=frozenset({"use_item"}),
        intent_propose=_use_potion(cid_out),
        world_event=ProposeDelta(
            correlation_id=cid_in,
            delta=Delta(
                op=EffectOp.REDUCE, tags=frozenset(), payload={"target": "hp", "amount": 5}
            ),
        ),
    )
    loop = build_loop(bundle, gateway=NullModelGateway())
    record = play_turn(loop, host, intent=Intent(correlation_id=cid_out, action="use_item"))
    # self-caused (intent) reached apply: potion spent
    assert isinstance(record.outbound, Applied)
    assert bundle.state.resources["potion"] == 2
    # world-caused (incoming damage) reached apply via the same path: hp reduced
    assert record.inbound is not None
    assert isinstance(record.inbound, Applied)
    assert bundle.state.hp == 15
```

- [ ] **Step 3: Run the AC suite to verify all ten pass**

Run: `PYTHONPATH="$PWD/src" python -m pytest tests/test_acceptance/ -v`
Expected: PASS — 10 tests (`test_ac01_*` … `test_ac10_*`). They pass against the already-built `src`; this is an integration/contract proof, not a fail-first cycle. Do NOT alter any expected number to force a pass — investigate `src` and report `NEEDS_CONTEXT`/`BLOCKED` if anything fails.

- [ ] **Step 4: Full suite + lint**

Run:
```bash
PYTHONPATH="$PWD/src" python -m pytest -q
python -m ruff check src tests && python -m ruff format --check src tests
```
Expected: 250 passed (240 baseline + 10); ruff check + format clean.

- [ ] **Step 5: Commit**

```bash
git add tests/test_acceptance/__init__.py tests/test_acceptance/test_acceptance_criteria.py
git commit -m "test(acceptance): AC1-AC10 executable contract suite (issue #28)"
```

---

## Self-review (spec coverage)

- **AC1–AC10 each have a `test_acNN_*`** → Step 2 contains all ten, docstringed with the brief's §9 wording.
- **No-model-call asserted (AC5 + model-free halves of AC1/AC4/AC7, plus AC2/AC8)** → `assert_no_model_calls()` / `recorded_model_calls()` with `rec.calls == []`.
- **Host-facing AC9 across both mock hosts** → `_play_fire_turn` against `StructuredHost` (HP 15) and `ProseHost` (HP 10).
- **Persistence AC3 across real disk** → `Bundle.unload`/`load` on `tmp_path`.
- **No `src/` changes, no CI changes** → only `tests/test_acceptance/` is touched; CI already runs `pytest` + ruff.
- **Numbers are the contract** → Step 2/Step 3 forbid altering expected values; all were verified green against `main` before this plan.

## Verification (end-to-end)

From the worktree root:
```bash
PYTHONPATH="$PWD/src" python -m pytest tests/test_acceptance/ -v   # 10 green
PYTHONPATH="$PWD/src" python -m pytest -q                          # 250 green
python -m ruff check src tests && python -m ruff format --check src tests  # clean
```
The DoD: all ten acceptance criteria covered by green tests, runnable in the existing CI.
