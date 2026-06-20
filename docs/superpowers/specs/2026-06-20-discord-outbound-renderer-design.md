# Outbound prose renderer (issue #53)

**Date:** 2026-06-20
**Issue:** #53 (Phase 1, issue D)
**Parent:** Brief B decomposition — `docs/superpowers/specs/2026-06-20-discord-host-decomposition-design.md`
**Executor:** local Pi subagent (Blueberry, qwen3.6-35b-a3b) via local-subagent-driven-development.

## 1. Purpose

Render the character's structured outbound replies into readable channel prose. Because the
phase-1 round-trip is multi-message, the character's contests and roll results must be legible
to the DM from day one. Contest-surfacing is the centerpiece: this is where `contest` finally
does the job it was invented for, in front of a real human.

The renderer is pure, deterministic, and **model-free** (AC P1-#2): no I/O, no model call.

## 2. Scope

Render exactly the character's two phase-1 outbound message types:

- `Contest` — the claims the character surfaces.
- `RollResult` — the roll the character reports.

Any other message type raises a clear error (it belongs to a later issue). Posting the rendered
string to the channel is transport's job (#51), driven by C2 (#55).

## 3. Interface

```python
from face_dancer.protocol import Message


def render(message: Message, *, speaker: str) -> str: ...
```

- `speaker` is the character's name; `Contest` and `RollResult` do not carry it, so the host
  supplies it.
- Dispatch on the concrete type: `Contest` and `RollResult` are handled; anything else raises
  `ValueError(f"no phase-1 renderer for {message.type!r}")`.

## 4. Message shapes (from the protocol layer)

- `Contest{correlation_id, claims: list[Claim]}`
- `Claim{claim: str, effect: ClaimEffect | None}`
- `ClaimEffect{op: EffectOp, payload: dict[str, Any]}`
- `RollResult{natural: int, modifier: int, total: int}` (total == natural + modifier, enforced
  by the model)
- `EffectOp` closed set: `REDUCE, SCALE, NEGATE, GRANT_SAVE, MODIFY_ROLL, REPLACE`.

## 5. Contest rendering

Lead with the speaker, then each claim joined by `"; "`, ending with a period:

`{speaker} contests: {claim_1}; {claim_2}; ….`

Each claim renders as its `claim` prose, and — if it carries an `effect` — a parenthetical
phrase for the op:

| op | phrase |
|----|--------|
| `SCALE`, payload `factor == 0.5` | `halves the amount` |
| `SCALE`, payload `factor == 2` (or `2.0`) | `doubles the amount` |
| `SCALE`, any other factor `f` | `scales the amount by ×{f}` |
| `NEGATE` | `negates it` |
| `GRANT_SAVE` | `calls for a saving throw` |
| `REDUCE` | `reduces the amount` |
| `MODIFY_ROLL` | `modifies the roll` |
| `REPLACE` | `replaces the effect` |

A claim with an effect renders as `{claim} ({phrase})`; a claim-only claim renders as just
`{claim}`. The `SCALE` factor is read from `effect.payload.get("factor")`; if `SCALE` carries
no `factor`, fall back to `scales the amount`.

Examples (speaker `"Markus"`):
- `[Claim("I'm fire-resistant", ClaimEffect(SCALE, {"factor": 0.5})), Claim("and I get a save",
  ClaimEffect(GRANT_SAVE))]` →
  `Markus contests: I'm fire-resistant (halves the amount); and I get a save (calls for a
  saving throw).`
- `[Claim("I simply refuse")]` (no effect) → `Markus contests: I simply refuse.`

Defensive case: a `Contest` with an empty `claims` list renders `{speaker} raises no objection.`
(The resolution loop only emits a `Contest` when claims exist, so this is a guard, not a normal
path.)

## 6. RollResult rendering

`{speaker} rolls {total} (natural {natural}{modifier}).`

where the modifier segment is:
- `modifier > 0` → ` + {modifier}` (e.g. `natural 12 + 5`)
- `modifier < 0` → ` - {abs(modifier)}` (e.g. `natural 12 - 3`)
- `modifier == 0` → `` (just `natural 12`)

Example: `RollResult(natural=12, modifier=5, total=17)`, speaker `"Markus"` →
`Markus rolls 17 (natural 12 + 5).`

## 7. Layout

- Create: `src/face_dancer/hosts/discord/renderer.py` — the `render` dispatcher, the
  per-type render helpers, and the `EffectOp → phrase` table.
- Modify: `src/face_dancer/hosts/discord/__init__.py` — export `render`.
- Test: `tests/test_hosts/test_discord_renderer.py`.

## 8. Tests

1. Contest with a single `SCALE 0.5` claim → contains the claim prose and `(halves the amount)`.
2. Contest with a `GRANT_SAVE` claim → `(calls for a saving throw)`.
3. Contest with multiple claims → both claims present, joined by `; `, single trailing period.
4. Contest with a claim-only claim (no effect) → the prose, no parenthetical.
5. Each remaining op (`NEGATE`, `REDUCE`, `MODIFY_ROLL`, `REPLACE`, `SCALE 2`, `SCALE` other) →
   its phrase appears.
6. Empty-claims contest → `{speaker} raises no objection.`
7. RollResult with positive modifier → `natural 12 + 5` and the total.
8. RollResult with negative modifier → `natural 12 - 3`.
9. RollResult with zero modifier → `natural 12` (no sign).
10. An unsupported message type (e.g. a `ProposeDelta`) raises `ValueError`.

All tests are synchronous and pure (no transport, no async, no model).

## 9. Out of scope (named to prevent scope creep)

- Rendering `propose_delta` / `apply_delta` / `request_roll` / `intent` — deferred.
- The verbosity / anti-spam "table-lawyer" dial — lives in C2 (#55), tuned against Conrad's
  game later.
- Pairing a contest with the `propose_delta` it answers (for "would deal 12 damage" context) —
  deferred; `render` stays a pure function of one message.
- Posting to the channel — transport (#51), driven by C2 (#55).
- In-character voice/persona — Brief A; this is functional prose.

## 10. Acceptance

- `render` exported from `face_dancer.hosts.discord`.
- All §8 tests pass; a `Contest` with a mechanical claim renders readable prose with no model
  call (AC P1-#2).
- `mypy --strict` and `ruff` clean.
