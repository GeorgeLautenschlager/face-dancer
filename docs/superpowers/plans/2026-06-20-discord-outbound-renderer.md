# Discord Outbound Prose Renderer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pure, model-free `render(message, *, speaker)` that turns the character's outbound `Contest` and `RollResult` messages into readable channel prose, for issue #53.

**Architecture:** A small dispatcher in `src/face_dancer/hosts/discord/renderer.py`. It branches on the message type, formats a `RollResult` as a one-line roll report, and formats a `Contest` by joining each claim's prose with a parenthetical phrase looked up from an `EffectOp → phrase` table. Pure functions only — no I/O, no async, no model call.

**Tech Stack:** Python 3.11+, the existing `face_dancer.protocol` types, pytest, mypy --strict, ruff.

**Spec:** `docs/superpowers/specs/2026-06-20-discord-outbound-renderer-design.md`

**Environment note:** always run tooling via the module form — `python -m pytest`, `python -m mypy`, `python -m ruff`. The repo uses pyenv Python 3.12. A `StrEnum` error during collection means the wrong system python is being used (not a real failure); switch to `python -m pytest`.

---

### Task 1: Dispatcher and RollResult rendering

**Files:**
- Create: `src/face_dancer/hosts/discord/renderer.py`
- Create: `tests/test_hosts/test_discord_renderer.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_hosts/test_discord_renderer.py`:

```python
"""Outbound prose renderer for the Discord host (issue #53)."""

from uuid import uuid4

import pytest

from face_dancer.hosts.discord.renderer import render
from face_dancer.protocol import Delta, EffectOp, ProposeDelta, RollResult


def test_render_roll_result_positive_modifier():
    result = RollResult(correlation_id=uuid4(), natural=12, modifier=5, total=17)
    assert render(result, speaker="Markus") == "Markus rolls 17 (natural 12 + 5)."


def test_render_roll_result_negative_modifier():
    result = RollResult(correlation_id=uuid4(), natural=12, modifier=-3, total=9)
    assert render(result, speaker="Markus") == "Markus rolls 9 (natural 12 - 3)."


def test_render_roll_result_zero_modifier():
    result = RollResult(correlation_id=uuid4(), natural=15, modifier=0, total=15)
    assert render(result, speaker="Markus") == "Markus rolls 15 (natural 15)."


def test_render_unsupported_type_raises():
    propose = ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 5}),
    )
    with pytest.raises(ValueError):
        render(propose, speaker="Markus")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_hosts/test_discord_renderer.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'face_dancer.hosts.discord.renderer'`

- [ ] **Step 3: Implement the dispatcher and roll rendering**

Create `src/face_dancer/hosts/discord/renderer.py`:

```python
"""Render the character's outbound replies into readable channel prose.

Pure and model-free (AC P1-#2): no I/O, no model call. Phase 1 renders the two messages the
character emits outward — Contest (the claims it surfaces) and RollResult (the roll it reports).
Other message types are out of scope and raise. Posting the string is transport's job (#51).
"""

from __future__ import annotations

from face_dancer.protocol import Claim, ClaimEffect, Contest, EffectOp, Message, RollResult

_EFFECT_PHRASES: dict[EffectOp, str] = {
    EffectOp.NEGATE: "negates it",
    EffectOp.GRANT_SAVE: "calls for a saving throw",
    EffectOp.REDUCE: "reduces the amount",
    EffectOp.MODIFY_ROLL: "modifies the roll",
    EffectOp.REPLACE: "replaces the effect",
}


def render(message: Message, *, speaker: str) -> str:
    """Render an outbound character message into channel prose. speaker is the character name."""
    if isinstance(message, Contest):
        return _render_contest(message, speaker)
    if isinstance(message, RollResult):
        return _render_roll_result(message, speaker)
    raise ValueError(f"no phase-1 renderer for {message.type!r}")


def _render_roll_result(result: RollResult, speaker: str) -> str:
    if result.modifier > 0:
        modifier = f" + {result.modifier}"
    elif result.modifier < 0:
        modifier = f" - {abs(result.modifier)}"
    else:
        modifier = ""
    return f"{speaker} rolls {result.total} (natural {result.natural}{modifier})."
```

Then add the contest helpers to the **same file now** (their tests come in Task 2, but the
functions live here so the module is complete). Append these to `renderer.py`:

```python
def _render_contest(contest: Contest, speaker: str) -> str:
    if not contest.claims:
        return f"{speaker} raises no objection."
    rendered = "; ".join(_render_claim(claim) for claim in contest.claims)
    return f"{speaker} contests: {rendered}."


def _render_claim(claim: Claim) -> str:
    if claim.effect is None:
        return claim.claim
    return f"{claim.claim} ({_effect_phrase(claim.effect)})"


def _effect_phrase(effect: ClaimEffect) -> str:
    if effect.op is EffectOp.SCALE:
        factor = effect.payload.get("factor")
        if factor == 0.5:
            return "halves the amount"
        if factor == 2:
            return "doubles the amount"
        if factor is None:
            return "scales the amount"
        return f"scales the amount by ×{factor}"
    return _EFFECT_PHRASES[effect.op]
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_hosts/test_discord_renderer.py -q`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/renderer.py tests/test_hosts/test_discord_renderer.py
git commit -m "feat(discord-host): render dispatcher + RollResult prose (#53)"
```

---

### Task 2: Contest rendering tests

**Files:**
- Modify: `tests/test_hosts/test_discord_renderer.py`

The contest helpers were added in Task 1 Step 3, so this task proves them with tests. If a test
fails, fix `renderer.py` — but no change is expected.

- [ ] **Step 1: Write the contest tests**

Append to `tests/test_hosts/test_discord_renderer.py`:

```python
from face_dancer.protocol import Claim, ClaimEffect, Contest


def _contest(claims):
    return Contest(correlation_id=uuid4(), claims=claims)


def test_render_contest_scale_half():
    contest = _contest(
        [Claim(claim="I'm fire-resistant", effect=ClaimEffect(op=EffectOp.SCALE, payload={"factor": 0.5}))]
    )
    assert render(contest, speaker="Markus") == "Markus contests: I'm fire-resistant (halves the amount)."


def test_render_contest_grant_save():
    contest = _contest([Claim(claim="and I get a save", effect=ClaimEffect(op=EffectOp.GRANT_SAVE))])
    assert render(contest, speaker="Markus") == "Markus contests: and I get a save (calls for a saving throw)."


def test_render_contest_multiple_claims_joined_with_one_period():
    contest = _contest(
        [
            Claim(claim="I'm fire-resistant", effect=ClaimEffect(op=EffectOp.SCALE, payload={"factor": 0.5})),
            Claim(claim="and I get a save", effect=ClaimEffect(op=EffectOp.GRANT_SAVE)),
        ]
    )
    out = render(contest, speaker="Markus")
    assert out == (
        "Markus contests: I'm fire-resistant (halves the amount); "
        "and I get a save (calls for a saving throw)."
    )
    assert out.count(".") == 1


def test_render_contest_claim_only_has_no_parenthetical():
    contest = _contest([Claim(claim="I simply refuse")])
    assert render(contest, speaker="Markus") == "Markus contests: I simply refuse."


def test_render_contest_empty_claims_guard():
    assert render(_contest([]), speaker="Markus") == "Markus raises no objection."


def test_render_contest_negate():
    contest = _contest([Claim(claim="I'm immune", effect=ClaimEffect(op=EffectOp.NEGATE))])
    assert "(negates it)" in render(contest, speaker="Markus")


def test_render_contest_reduce():
    contest = _contest([Claim(claim="armor soaks some", effect=ClaimEffect(op=EffectOp.REDUCE))])
    assert "(reduces the amount)" in render(contest, speaker="Markus")


def test_render_contest_modify_roll():
    contest = _contest([Claim(claim="bless me", effect=ClaimEffect(op=EffectOp.MODIFY_ROLL))])
    assert "(modifies the roll)" in render(contest, speaker="Markus")


def test_render_contest_replace():
    contest = _contest([Claim(claim="counterspell", effect=ClaimEffect(op=EffectOp.REPLACE))])
    assert "(replaces the effect)" in render(contest, speaker="Markus")


def test_render_contest_scale_double():
    contest = _contest(
        [Claim(claim="I'm vulnerable", effect=ClaimEffect(op=EffectOp.SCALE, payload={"factor": 2}))]
    )
    assert "(doubles the amount)" in render(contest, speaker="Markus")


def test_render_contest_scale_other_factor():
    contest = _contest(
        [Claim(claim="weird scaling", effect=ClaimEffect(op=EffectOp.SCALE, payload={"factor": 3}))]
    )
    assert "(scales the amount by ×3)" in render(contest, speaker="Markus")
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest tests/test_hosts/test_discord_renderer.py -q`
Expected: PASS (15 passed)

- [ ] **Step 3: Commit**

```bash
git add tests/test_hosts/test_discord_renderer.py
git commit -m "test(discord-host): contest rendering across all effect ops (#53)"
```

---

### Task 3: Export and verification

**Files:**
- Modify: `src/face_dancer/hosts/discord/__init__.py`
- Modify: `tests/test_hosts/test_discord_renderer.py`

- [ ] **Step 1: Write the failing export test**

Append to `tests/test_hosts/test_discord_renderer.py`:

```python
def test_render_exported_from_package():
    from face_dancer.hosts import discord as discord_host

    assert hasattr(discord_host, "render")
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_hosts/test_discord_renderer.py::test_render_exported_from_package -q`
Expected: FAIL (`render` not found on the package)

- [ ] **Step 3: Add the export**

Edit `src/face_dancer/hosts/discord/__init__.py`. Add this import alongside the existing imports:

```python
from face_dancer.hosts.discord.renderer import render
```

And add `"render"` to the `__all__` list (keep the list alphabetically ordered, so `"render"`
goes between `"ingest"`/`"is_addressed"` region — place it after `"is_addressed"` is fine; the
exact position does not matter functionally).

- [ ] **Step 4: Run the export test to verify it passes**

Run: `python -m pytest tests/test_hosts/test_discord_renderer.py::test_render_exported_from_package -q`
Expected: PASS

- [ ] **Step 5: Full verification**

Run: `python -m pytest -q`
Expected: PASS (all prior tests + the 16 new renderer tests)

Run: `python -m mypy`
Expected: `Success: no issues found`

Run: `python -m ruff check src tests && python -m ruff format --check src tests`
Expected: clean

- [ ] **Step 6: Commit**

```bash
git add src/face_dancer/hosts/discord/__init__.py tests/test_hosts/test_discord_renderer.py
git commit -m "feat(discord-host): export render from the discord package (#53)"
```

---

## Self-Review notes (for the executor)

- **Spec coverage:** dispatcher + unsupported-raises (Task 1), RollResult positive/negative/zero
  (Task 1), Contest with SCALE/GRANT_SAVE/multiple/claim-only/empty-guard and every op phrase
  (Task 2), export (Task 3), mypy/ruff (Task 3). All spec §8 tests and §10 acceptance items map
  to a task.
- **Pure & model-free:** `render` and its helpers do no I/O and call no model.
- **Type names consistent:** `render`, `_render_contest`, `_render_claim`, `_effect_phrase`,
  `_render_roll_result`, `_EFFECT_PHRASES`.
- **Out of scope (do not add):** other message types, the verbosity dial, propose-pairing
  context, channel posting.
- **Note on Task 1 Step 3:** the contest helpers are added in Task 1 so the module imports
  cleanly; Task 2 only adds their tests. This is intentional — do not remove them from Task 1.
