# Acceptance-Criteria Suite + No-Model-Call Instrumentation

**Issue:** [#28](https://github.com/GeorgeLautenschlager/face-dancer/issues/28)
**Date:** 2026-06-19
**Status:** Approved

## Purpose

Brief §9 — the acceptance criteria are the contract for v0. This issue ties AC1–AC10
to executable tests: **one end-to-end test per criterion**, each driving the real
production path it describes and asserting the criterion's observable guarantee. The
model-free criteria additionally **prove** the model was not called (the #8
instrumentation), so AC5 and the model-free halves of AC1/AC4/AC7 are *asserted, not
assumed*. The whole suite runs green in the existing CI (`pytest`).

This is the keystone test issue: it adds **no `src/` code** — it is the executable
contract over the already-built modules (#19 apply, #23 rider matcher, #20 roll, #24
decision policy, #27 mock hosts, #8 instrumentation, plus #21 perception).

## Decisions

- **A dedicated contract suite, not a traceability matrix.** A single new module,
  `tests/test_acceptance/test_acceptance_criteria.py`, holds exactly ten tests
  (`test_ac01_*` … `test_ac10_*`), each docstringed with the brief's §9 wording so the
  file reads top-to-bottom as the v0 contract. Each test's docstring **is** the
  traceability — no separate matrix doc. Intentional overlap with existing unit tests
  is accepted; the value is a single readable contract that exercises the real paths.

- **No-model-call proof uses the established recorder idiom.** A thin local
  `assert_no_model_calls()` context manager wraps `recorded_model_calls()` and asserts
  `rec.calls == []` on exit. The model-free criteria (AC1, AC2, AC4, AC5, AC7, AC8)
  drive their path inside it. AC5 is the umbrella: it runs auto-contest, roll, and
  apply together under one `recorded_model_calls()` and asserts zero calls across all
  three code-only paths. No exploding/boom gateway — `model_calls_forbidden()` already
  guards those code regions internally; the recorder proves it externally.

- **Each test drives the real production code for its criterion**, with real objects
  (never a mock of the unit under test). Host-facing and persistence criteria (AC3,
  AC6, AC9, AC10) use a `NullModelGateway` where a gateway is structurally required;
  AC9/AC10 drive the actual `build_loop` + `play_turn` harness and the `StructuredHost`
  / `ProseHost` from #27. AC3 uses real disk round-trips via `Bundle.unload`/`load`
  against `tmp_path`.

- **No production changes, no CI changes.** The existing `.github/workflows/ci.yml`
  already runs `ruff check`, `ruff format --check`, and `pytest` on every push/PR, so
  green-in-CI is automatic once the file lands. The suite touches only
  `tests/test_acceptance/`.

## Architecture

One new test package, no `src/` changes.

```
tests/test_acceptance/
├── __init__.py                      # new empty package
└── test_acceptance_criteria.py      # the 10 AC tests + local builder helpers
```

The module imports only public surfaces already shipped: `auto_contest`/`Rider`/
`Clause`/`Trigger`/`RiderEffect` from `face_dancer.rider`; `apply` from
`face_dancer.resolution.apply`; `roll` from `face_dancer.resolution.roll`;
`build_loop`/`play_turn`/`StructuredHost`/`ProseHost` from `face_dancer.hosts`;
`Bundle` from `face_dancer.bundle`; `Sheet`/`DynamicState` from their packages;
`recorded_model_calls`/`NullModelGateway`/`Applied`/`Scope` from `face_dancer.membrane`;
`Scene`/`Entity`/`PerceptionScopeFilter` from `face_dancer.perception`; `Capability`
from `face_dancer.capability`; `Candidate`/`DecisionPolicy`/`Goals` from
`face_dancer.decision`; and the message types from `face_dancer.protocol`.

## The AC → test map

| AC | Real path driven | Observable assertion | No-model proof |
|----|------------------|----------------------|----------------|
| 1 | `auto_contest(fire propose, rider)` w/ a mechanical fire clause | contest carries the claim | `assert_no_model_calls` |
| 2 | `apply(apply_delta, state)` | `state.hp` changed; result is `Applied` (code-authored via `dispose`); serialize→deserialize re-read shows the new value | `assert_no_model_calls` |
| 3 | `Bundle.unload`→`load`→ apply → `unload`→`load` (real disk) | reloaded bundle `==` the played bundle (identical state) | — |
| 4 | `roll(request, sheet, rider, rng=Random(0))` | `total == natural + modifier`; `modifier == sheet+rider` | `assert_no_model_calls` |
| 5 | `auto_contest` + `roll` + `apply` together | `rec.calls == []` across all three | `recorded_model_calls` |
| 6 | `PerceptionScopeFilter.filter` then `choose_tactical` over the filtered entities | hidden entity absent from filtered scene **and** from every emitted intent's target/candidate set | — |
| 7 | `DecisionPolicy.choose_tactical([a, b], …)` | returns one candidate's intent via the heuristic | `assert_no_model_calls` |
| 8 | `auto_contest` w/ a claim-only mechanical clause (`effect=None`) | claim surfaces; `claim.effect is None` | `assert_no_model_calls` |
| 9 | one bundle → `build_loop` + `play_turn` vs `StructuredHost` and `ProseHost` | HP 15 vs HP 10 under identical wiring (host-agnostic) | — |
| 10 | `play_turn` (use-item intent **and** incoming damage) | both reach `apply` (`Applied`) and change state via the one path | — |

## The suite (`tests/test_acceptance/test_acceptance_criteria.py`)

This is the full, pre-validated module (all 10 tests pass against current `main`;
`ruff check` + `ruff format --check` clean). The implementation should reproduce it
verbatim.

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
    assert [e.name for e in filtered.entities] == ["goblin"]  # the filter drops lurker

    policy = DecisionPolicy(gateway=NullModelGateway())
    strike = Capability(name="strike", description="hit a foe")

    # Without scope filtering the hidden entity is a perfectly valid target...
    unfiltered = [Candidate(capability=strike, target=e.name) for e in scene.entities]
    assert "lurker" in {c.target for c in unfiltered}

    # ...but the character only forms intents over what it perceives (the filtered
    # scene), so no emitted intent can reference the hidden entity.
    candidates = [Candidate(capability=strike, target=e.name) for e in filtered.entities]
    intents = [policy.choose_tactical([c], filtered, Goals()) for c in candidates]
    assert "lurker" not in {i.target for i in intents}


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

## Testing & verification

The suite *is* the test. Verification (from the worktree root, `PYTHONPATH="$PWD/src"`
since `face_dancer` is editable-installed from the main checkout):

- `PYTHONPATH="$PWD/src" python -m pytest tests/test_acceptance/ -v` — all 10 green.
- `python -m ruff check src tests && python -m ruff format --check src tests` — clean.
- `PYTHONPATH="$PWD/src" python -m pytest -q` — full suite green (240 baseline + 10 = 250).
- `mypy` is unaffected (config is `files = ["src"]`; tests are not type-checked), but the
  suite carries the `# type: ignore` pragmas it needs (`tmp_path`, the `host_factory`
  callable) so it stays lint-clean.

## Out of scope

- **No new `src/` modules or changes to the criteria's underlying code.** This is the
  executable contract over already-built behavior.
- **No separate traceability matrix doc** — each test's docstring carries its AC's
  wording.
- **No CI changes** — the existing workflow already runs the suite.
- **No exploding/boom gateway** — the recorder idiom plus the in-code
  `model_calls_forbidden()` regions already prove the model-free guarantee.
- **No new acceptance criteria** — exactly AC1–AC10 from brief §9, no more.
