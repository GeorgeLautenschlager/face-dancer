# Mock Hosts + Turn-Loop Harness + Host-Agnostic Check

**Issue:** [#27](https://github.com/GeorgeLautenschlager/face-dancer/issues/27)
**Date:** 2026-06-14
**Status:** Approved

## Purpose

Brief §4/§8 — the same character must run against a game engine, an LLM DM, and a
human over Discord; **no host may be assumed to know the character's rules.** This
issue builds the character-agnostic proof: **two distinct mock hosts** (a capable,
engine-like one and a dumb, prose-only one) plus a **turn harness** that drives a
full turn (outbound + inbound) against either. The same bundle playing a turn in
each, unchanged, is AC9.

These are **test doubles**, not the DM or the game — a host adjudicates and
originates a *configured* world event; it does not simulate a world.

## Decisions

- **A `Host` is the `Session` seam (#26) plus `world_acts()`.** The resolution loop
  drives the character side and calls the host for every verdict
  (`adjudicate_intent` / `adjudicate_propose` / `adjudicate_roll`). A turn also
  needs the *world* to act, so a `Host` adds `world_acts() -> ProposeDelta | None`,
  returning a **host-configured** event (set at construction by the scenario), not
  an emergent simulation. A `Host` is structurally a `Session`, so the loop accepts
  it directly.

- **`StructuredHost` mechanizes claims; `ProseHost` commits raw — the
  progressive-enhancement contrast.** Both receive the *same* contest the character
  surfaces. The structured host reads each claim's `ClaimEffect` and mechanizes it;
  the prose host reads only the claim **strings** and commits the proposed delta
  unchanged. Same character, different outcome by host capability — that **is** the
  host-agnostic contract, demonstrated.

- **The structured host exercises the full spine, including the roll pair.** A
  `GRANT_SAVE` claim makes it return a `RequestRoll`; the loop rolls (#20); the host
  finishes in `adjudicate_roll` (save vs DC). `SCALE` scales a reduce amount,
  `NEGATE` zeroes it. It validates **affordance** on an intent against a configured
  legal-action set (illegal → `AffordanceError`), encoding "affordance is
  session-owned."

- **The prose host is the dumb fallback.** It ignores structured effects, records
  the claim prose it "read," and commits `propose.delta` unchanged. It never
  requests a roll, so `adjudicate_roll` raises `NotImplementedError` (documenting
  that a prose host does not drive the roll pair). It performs no affordance check.

- **Every host message shares the propose's `correlation_id`.** The loop guards the
  terminal apply's correlation (#26), so each host stamps `propose.correlation_id`
  (or `result.correlation_id`, which equals it) onto every message it returns.

- **The harness wires a bundle into a loop and drives one turn.**
  `build_loop(bundle, *, gateway, rng=None)` composes `bundle.sheet/state/rider`
  into a `ResolutionLoop` (no change to #26). `play_turn(loop, host, *, intent)`
  runs **outbound** (`resolve_outbound`) then **inbound** (`world_acts()` →
  `resolve_inbound`, if any), returning a `TurnRecord` (the two `Applied` results)
  for assertions. The character's mind (`gateway`) is supplied at wiring time; #27's
  tests use a stub (`NullModelGateway` / an affirming mind), since the AC9 bundle
  uses a mechanical rider.

- **AC9 is one bundle, two hosts, no character-side changes.** The host-agnostic
  test serializes one `Bundle`, deserializes it once per host (identical content),
  builds a loop the **same** way for each, and plays a turn against each. Both play
  a full turn; the outcomes differ only by host capability (structured halves the
  fire damage, prose takes it full); the character side (bundle + loop construction)
  is identical.

## Architecture

A new set of leaf modules in the existing (docstring-only) `hosts/` package.

```
src/face_dancer/hosts/
├── __init__.py     # re-exports Host, AffordanceError, StructuredHost, ProseHost,
│                   #   build_loop, play_turn, TurnRecord
├── base.py         # Host (Protocol), AffordanceError
├── structured.py   # StructuredHost
├── prose.py        # ProseHost
└── harness.py      # build_loop(), play_turn(), TurnRecord
```

Dependency direction: hosts import from `protocol`, `resolution` (the loop +
`Session` shape), `bundle`, `membrane`, `rider`, `sheet`, `state`. Hosts sit
*above* the resolution spine (they drive it through the loop); no cycles. Nothing
in the core imports `hosts` (the package docstring already states it is test-only).

## The host interface (`hosts/base.py`)

```python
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

## The prose host (`hosts/prose.py`)

```python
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

## The structured host (`hosts/structured.py`)

```python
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

## The harness (`hosts/harness.py`)

```python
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

`build_loop`, `play_turn`, `TurnRecord`, `Host`, `AffordanceError`,
`StructuredHost`, `ProseHost` are re-exported from `hosts/__init__.py`.

## Testing

`tests/test_hosts/` (new package):

- **`test_prose.py`:** commits a contested propose unchanged (full amount) and
  records the claim prose; `adjudicate_intent` returns its configured propose;
  `adjudicate_roll` raises `NotImplementedError`; `world_acts` returns its event.
- **`test_structured.py`:** `SCALE 0.5` halves a reduce amount; `NEGATE` zeroes it;
  a `GRANT_SAVE` claim returns a `RequestRoll`, and `adjudicate_roll` halves on a
  pass (`total >= dc`) / keeps full on a fail; an unlisted intent action raises
  `AffordanceError`; a permitted one returns the configured propose; an uncontested
  propose commits unchanged.
- **`test_harness.py`:** `build_loop` produces a loop over the bundle's artifacts;
  `play_turn` runs both directions (outbound applies, then the configured
  `world_acts` event applies inbound), returning a `TurnRecord` with both `Applied`;
  a host whose `world_acts` returns `None` yields `inbound is None`.
- **`test_ac9_host_agnostic.py` (the DoD):** one `Bundle` (a character with a
  mechanical fire-resistance clause, `SCALE 0.5`, HP 20) is serialized once;
  deserialized + looped + played against a `StructuredHost` (incoming fire 10 →
  mechanized to 5 → HP 15) and, independently, against a `ProseHost` (same fire 10 →
  raw → HP 10). Assert both played a full turn, the outcomes differ as expected, and
  the loop was built identically for both (no character-side branching).

A stub gateway (`NullModelGateway` or a small affirming mind) is used where the loop
needs one. `tests/test_hosts/__init__.py` is created. All code passes `mypy
--strict` and the existing ruff config.

## Out of scope

- **Real world simulation / a real DM or game engine** — `world_acts` returns a
  configured event; the mocks adjudicate, they do not simulate.
- **The real `ModelGateway` adapter** (the character's actual model) — a brief
  non-goal; tests use a stub.
- **Transport / async / Discord** — the `Host`/`Session` seam abstracts it.
- **A general effect engine** — the structured host mechanizes only the v0 ops it
  needs (SCALE/NEGATE on a reduce amount, GRANT_SAVE → roll); it is a test double,
  not a rules engine.
- Any change to the resolution loop (#26), the roll engine, or the protocol.
