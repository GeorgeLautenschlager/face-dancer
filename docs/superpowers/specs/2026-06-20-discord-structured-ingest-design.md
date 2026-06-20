# Structured-branch ingest — the trust boundary (issue #52)

**Date:** 2026-06-20
**Issue:** #52 (Phase 1, issue B)
**Parent:** Brief B decomposition — `docs/superpowers/specs/2026-06-20-discord-host-decomposition-design.md`
**Executor:** Sonnet subagent (budget approved for these Phase-1 issues).

## 1. Purpose

Turn a raw Discord message into either a validated protocol message or a human-readable
rejection. This is the host's trust boundary: humans and (later) LLMs both emit malformed,
invalid, and hallucinated payloads, and in phase 3 this guardrail is the only thing between a
bad payload and the character's authoritative state. It is built rigorously now, while a human
still watches it work.

The module is small, pure, and routes **through** the existing protocol validation — it does
not reimplement any of it.

## 2. What it routes through (do not rebuild)

`face_dancer.protocol.validate(raw: dict | str) -> Message` already:
- parses JSON (raising `ProtocolError` "malformed JSON: …" on bad JSON),
- dispatches on the `type` discriminator (raising `UnknownMessageType` on an unknown tag),
- validates the body against the pydantic model (raising `ProtocolError` "invalid <type>
  message: …"),
- enforces `schema_version` (raising `SchemaVersionError`).

All four error classes derive from `ProtocolError`. `validate()` already produces readable
messages, so ingest surfaces them as-is.

## 3. Block format

The DM pastes a Markdown fenced code block tagged with our info string:

````
```facedancer
{"type": "propose_delta", "correlation_id": "…", "delta": {…}}
```
````

A module constant `BLOCK_TAG = "facedancer"` names the tag. Detection is a regex over the
message content matching ` ```facedancer … ``` ` fences (DOTALL, non-greedy). Prose before or
after the block is ignored.

## 4. Interface

```python
from dataclasses import dataclass

from face_dancer.protocol import Message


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


def ingest(content: str) -> IngestOutcome: ...
```

`ingest` is pure: no I/O, no posting, no state.

## 5. Flow

1. Find all `facedancer` fenced blocks in `content`.
2. **Zero blocks** → `NoStructuredBlock()`. (Distinct from a rejection: this is "not a
   structured message", which the C2 router later forwards to the prose/parser path. It is not
   an error.)
3. **More than one block** → `Rejected("multiple structured blocks; send one at a time")`.
   Ambiguity is rejected at a trust boundary, never silently resolved by guessing.
4. **Exactly one block** → extract its body (stripped) and call `validate(body)`:
   - returns a `Message` → `Admitted(message)`. Any of the six message types is admissible;
     semantic routing (propose vs apply vs roll_result, and whether it belongs to a known
     exchange) is **C2's** job, not ingest's.
   - raises a `ProtocolError` (any subclass) → `Rejected(reason=str(exc))`.

## 6. Layout

- Create: `src/face_dancer/hosts/discord/ingest.py` — `BLOCK_TAG`, the three outcome
  dataclasses, `IngestOutcome`, `ingest`.
- Modify: `src/face_dancer/hosts/discord/__init__.py` — export the new public names.
- Test: `tests/test_hosts/test_discord_ingest.py`.

## 7. Tests

1. **Admit a valid propose_delta** — a one-block message yields `Admitted` whose `message` is a
   `ProposeDelta` with the expected fields.
2. **Admit a valid apply_delta** — proves ingest is message-type-agnostic, not propose-only.
3. **Reject malformed JSON** — a block with broken JSON yields `Rejected` with a non-empty,
   readable reason.
4. **Reject unknown message type** — `{"type": "nonsense", …}` yields `Rejected` mentioning the
   unknown type.
5. **Reject a structurally-invalid body** — e.g. a `propose_delta` missing `delta` /
   `correlation_id` yields `Rejected`.
6. **NoStructuredBlock for plain prose** — a message with no facedancer fence yields
   `NoStructuredBlock`.
7. **Reject on two blocks** — two facedancer fences yield `Rejected` about multiple blocks.
8. **Tolerate surrounding prose** — a single block with text before and after it is still
   admitted.

All tests are synchronous and pure (no transport, no async).

## 8. Out of scope (named to prevent scope creep)

- Posting a rejection or any message to the channel — transport (#51), driven by C2 (#55).
- The structured-vs-prose **router** that decides which branch a message takes — C2 (#55).
- The never-proposed-`delta_id` correlation check (AC P1-#5's second half) — needs the exchange
  store, so it lives in C2 (#55). Ingest validates only that an `apply_delta` is *structurally*
  valid with a well-formed id.
- Outbound rendering of contests / roll results — #53.
- The phase-2 prose parser — #57.

## 9. Acceptance

- `ingest`, `Admitted`, `Rejected`, `NoStructuredBlock`, `IngestOutcome`, `BLOCK_TAG` exported
  from `face_dancer.hosts.discord`.
- All §7 tests pass; malformed / invalid / unknown-type payloads yield `Rejected` with readable
  reasons rather than raising or admitting (AC P1-#1, structural half of P1-#5).
- `mypy --strict` and `ruff` clean.
