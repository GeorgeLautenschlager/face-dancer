# Discord Host — brief decomposition into issues

**Date:** 2026-06-20
**Source brief:** "Discord Host — bridging a human-run prose game to the character protocol" (Brief B)
**Status:** approved decomposition; per-issue specs/plans follow individually
**Executor note:** implementation issues are handled by Blueberry (local Qwen 3.6 35b a3b
via `pi -p`). Issue sizing favors small, pure, test-driven units; async/stateful glue is
isolated into the thinnest possible task.

## 1. What this document is

This is not an implementation spec. It is the agreed decomposition of Brief B into a set of
GitHub issues sized for the repo's one-build-unit-per-issue convention, plus the two
architectural decisions that shaped the slicing. Each issue gets its own design → plan →
implementation cycle.

## 2. Architectural decisions (made during decomposition)

### D1 — The sync `Session` interface meets the async Discord round-trip via blocking futures (Option A)

`ResolutionLoop` (`resolution/loop.py`) drives the spine by calling
`session.adjudicate_propose(...)` / `adjudicate_roll(...)` **synchronously**. A Discord host
cannot return synchronously — `adjudicate_propose` means "post a contest to the channel and
wait, possibly minutes, possibly across a restart, for the DM's reply."

**Decision:** keep `ResolutionLoop` untouched. The Discord `Session` satisfies each
`adjudicate_*` call by posting to the channel and `await`-ing a future that an inbound-message
dispatcher resolves by `correlation_id`. Each exchange runs as its own async task. This
maximally honors the brief's "reuse, don't reimplement" — the resolution spine is routed
*through*, not rebuilt.

Rejected: reimplementing the spine as a host-side state machine (re-implements what the brief
says to reuse); making `Session` async across shared core (changes code the sync mock hosts
in #27 and the harness also depend on).

### D2 — In-flight exchange lifecycle: in-memory + timeout; persistence deferred

An in-flight exchange is an awaiting future + its async task, held in memory keyed by
`delta_id`. Phase 1's real user is the developer and the test suite, so durability across
restarts is not on the critical path to proving the bridge.

**Decision:** the first build holds exchanges in memory, a timeout cancels an abandoned future
(rendering an "exchange expired" notice), and a bot restart drops in-flight exchanges.
Restart persistence becomes a later deferred issue (H).

## 3. Key facts confirmed in the existing code

- **The trust boundary already exists.** `protocol/validation.py:validate()` is the single
  entrypoint; it dispatches on `type`, enforces `schema_version`, and raises typed
  `ProtocolError` subclasses (`UnknownMessageType`, `SchemaVersionError`, `ProtocolError`).
  The structured branch routes *through* this; it does not rebuild validation.
- **`correlation_id` is the brief's `delta_id`.** It is an `Envelope` field
  (`protocol/envelope.py`); the spine already enforces it (`resolve_inbound` raises
  `ResolutionError` on a mismatched `apply_delta`). The host *mints* it on inbound and uses it
  to reassemble interleaved channel messages.
- **The host implements the `Session`/`Host` Protocol** (`hosts/base.py`,
  `resolution/loop.py`): `adjudicate_intent`, `adjudicate_propose`, `adjudicate_roll`
  (+ `world_acts` to originate inbound events).
- **The membrane/gateway pattern** (`membrane/seam.py`, `ModelGateway`) is the precedent for
  placing the Phase 2+ parser model behind a recorded, swappable boundary.

## 4. The issues

GitHub issue numbers: **A #51 · B #52 · D #53 · C1 #54 · C2a #55 · C2b #60 · E #56 · F #57 · G #58 · H #59.**

(Update: during planning, C2 was split again for local-model tractability — **C2a #55** is the
pure routing classifier, **C2b #60** the async session + dispatcher shell. See §"C2" below.)

### Phase 1 — structured pass-through

**A. Discord transport adapter + mention addressing**
Connect / listen / post behind a swappable transport boundary; a fake transport for tests plus
a thin `discord.py` implementation. Mention-based addressing is the phase-1 answer to the turn
model; multi-character disambiguation deferred. *AC: explicit-invocation.*

**B. Structured-branch ingest (the trust boundary)**
Extract the tagged block from a channel message, route it through `validate()`, and admit or
reject with a human-readable error. Routes through existing validation; does not rebuild it.
Pure and table-driven. *AC: P1-#1 (malformed/invalid/unknown-op rejected), P1-#5 (unknown/
never-proposed `delta_id` apply rejected).*

**D. Outbound prose renderer**
Render structured replies (contest, roll request, roll result, apply) into readable channel
prose. Contest-surfacing is the centerpiece feature. Includes a terse/verbosity threshold
hook; tuning against Conrad's game deferred. Pure, table-driven. *AC: P1-#2 (auto-contest
rendered as prose, no model call).*

**C1. Exchange store + `delta_id` minting**
Pure, synchronous data structure: mint `delta_id`s, track in-flight exchanges keyed by
`delta_id`, correlate inbound messages to the right exchange, expire on timeout. No async.
Fully TDD-able in isolation. *(Split out of the original C for local-model sizing.)*

**C2 — split into C2a (#55) and C2b (#60) for local-model tractability.** The original C2's
routing decision is pure and exhaustively testable; its async mechanism is not. Splitting lets
the brain ship and be reviewed on its own.

**C2a. Routing classifier (#55)** — pure, synchronous `classify(message, *, store, character_id)
-> StartExchange | DeliverToExchange | ReplyError | Ignore`, routing through B (ingest), A
(is_addressed), and C1 (store.get). Encodes the addressing asymmetry (new exchange needs a
mention; correlated follow-up does not) and the never-proposed-`delta_id` rejection (AC P1-#5).
No async, no I/O, no mutation.

**C2b. Async session + dispatcher shell (#60)** — the future-based Discord `Session` whose
`adjudicate_*` render (D) + post (A) and block on a `concurrent.futures.Future`, plus the inbound
dispatcher that executes C2a's verdicts: mint+spawn (off-loop `ResolutionLoop` via
`asyncio.to_thread`), resolve waiters, post errors. Implements D1. *AC: P1-#3 (delta_id minted,
exchange reassembled from interleaved messages), P1-#4 (full reactive round-trip, model-free).*

**E. Phase-1 acceptance suite**
The P1 acceptance criteria as executable tests over the Discord host (mirrors the #28 AC
suite). Includes the host-agnostic AC (same host serves a 5e and non-5e character with no
host-side change) as an assertion, since the host carries no rules knowledge by construction.

### Phases 2 & 3 — parser + confidence dial (one build)

**F. Parser behind a recorded gateway boundary**
Prose → structured candidate + confidence signal, behind a recorded, swappable boundary (the
gateway pattern is the precedent). The model may be unconstrained / frontier — it is the host's
parser, not the embedded character brain. The confidence-signal source (parser self-report vs
validator-detected ambiguity vs both) is decided in F's design.

**G. Confidence dial + human review loop**
Parses above the threshold flow straight through B's validation path; parses below it surface
to the human for review, edit, and resubmit. Phase 2 is the dial at "review everything";
phase 3 is the same dial turned down. The P2↔P3 difference is *only* the threshold —
demonstrably the same code path. *AC: P2 (prose → candidate → review → edit → submit through
the identical P1 path), P2/P3 (threshold controls auto vs surface).*

### Deferred

**H. Persistence of in-flight exchanges across restarts** — survive and resume, or safely drop.
Out of the first build per D2.

**Multi-character orchestration** — non-goal; deferred until >1 character exists.

## 5. Sequencing

Phase 1: **A → (B, D in parallel) → C1 → C2a → C2b → E.**
C2b is the integration core — it uses A to post/receive, B to validate inbound, D to render
outbound, C1 to track exchanges, and C2a to decide routing — so it lands after them and before
the suite. C2a (pure classifier) lands after C1 and before C2b.

Phase 2/3: **F → G**, after Phase 1 lands.

## 6. Open questions, placed

| Brief open question | Placement |
|---|---|
| Addressing / turn model | Folded into **A** (mention-based; multi-char deferred) |
| Outbound verbosity / terse mode | Hook in **D**; tuning deferred to Conrad's game |
| Confidence-signal source | Decided in **F**'s design |
| Async timeout / abandonment | In **C1/C2** (D2) |
| Restart persistence | Deferred issue **H** (D2) |
| Multi-character per channel | Deferred (non-goal) |

## 7. Constraints carried into every issue

- The host carries **no rules knowledge** (ruleset-agnostic; 40K needs no host-side work).
- **Explicit invocation** only — the character acts when addressed, never barges in.
- **Phase 1 is model-free.** The parser model arrives only in F, host-side, behind a boundary.
- The structured-branch validation is **authoritative from phase 1**, because in phase 3 it is
  the only thing between a hallucinated delta and authoritative state.
- **Reuse, don't reimplement** — validation, vocabulary, errors, and the resolution loop exist;
  the host routes through them.
