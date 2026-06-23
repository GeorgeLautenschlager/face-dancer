# Discord Host Phases 2 & 3 — prose parser + risk-weighted dial: decomposition into issues

**Date:** 2026-06-23
**Source brief:** "Discord Host Phases 2 & 3 — prose parsing behind a risk-weighted confidence dial"
(`docs/...prose-parser-brief`, slug `discord-host-prose-parser`)
**Status:** approved decomposition; per-issue specs/plans follow individually
**Supersedes:** the placeholder issues **#57** (parser) and **#58** (dial + review loop) from the
Phase-1 decomposition (`2026-06-20-discord-host-decomposition-design.md`). Those were filed when
P2/P3 were a sketch; this brief *decides* what they deferred (see §2 DD5). They are closed in
favor of the set below. **#59** (deferred exchange persistence) is unrelated and stays open.

## 1. What this document is

Not an implementation spec. It is the agreed decomposition of the prose-parser brief into a set
of GitHub issues sized for the repo's one-build-unit-per-issue convention, plus the decisions
that shaped the slicing. Each issue gets its own design → plan → implementation cycle.

The brief's load-bearing thesis is that **Phases 2 and 3 are one build separated by a threshold**,
not two implementations: review-everything is the dial turned all the way up; auto-submit is the
same dial turned down. The decomposition honors this — there is no "Phase 2 issue" and "Phase 3
issue." There is one machine, sliced by *component*, and the phase is a value on the dial.

## 2. Architectural decisions (made during decomposition)

### DD1 — Slice by component of one machine, not by phase
The build units are: parser boundary, ambiguity signals, the dial, the review loop, the host
wiring, the model, the tuning, the corpus, the acceptance suite. "Phase 2 vs Phase 3" is the
threshold the dial is set to, not a code boundary. This is the brief's central decision rendered
as an issue graph.

### DD2 — Evaluation-first: the corpus + harness lands before the dial is tuned
Per the house rule, a small corpus of `prose → expected structured` pairs and a precision
measurement harness are built **before** the threshold means anything (P1). They are built
**model-free** — the harness runs against the scripted fake as a smoke test — so the measurement
apparatus is proven and waiting when the real model drops in. The cutoff is *measured*, not
guessed.

### DD3 — Risk-isolation: the model is integrated last, the threshold tuned after it
The entire machine — parser boundary, signals, dial, review loop, re-validation — is built and
tested against the scripted fake with zero model calls. The real (frontier, host-side) model is
the **last** thing added (P7), and the threshold is tuned against the corpus only once the model
exists (P8). The architecture is proven against the bad case before the good case is observed.

### DD4 — Reuse the waiter mechanism; keep the parse-review identity separate
The review round-trip reuses Phase 1's suspend/resume *mechanism* (`Waiters` + the
activity-TTL/`expire()` pattern) but **not** the exchange's identity. A parse-review happens
*before* a protocol exchange exists — the host is still deciding what the message even is — so it
is modelled as a lightweight pending-parse state with its own id, distinct from the protocol
exchange's `delta_id` (P5). Conflating the two collapses two boundaries the system has kept clean.

### DD5 — This brief supersedes #57 and #58
- **#57** asked the design to "decide the confidence-signal source (self-report vs
  validator-detected ambiguity vs both)." The brief **decides it**: confidence is *structural
  ambiguity, never model self-report* — small models are miscalibrated, and tuning against a
  self-reported number is tuning against a number that lies. That decision splits #57 into a
  parser boundary that emits a *candidate* (P2) and a separate *ambiguity-signal* extractor (P3).
- **#58** framed a *single* global threshold. The brief **replaces** that with a dial
  **risk-weighted by message type, governed by downstream recourse**: a `propose_delta` has
  recourse and may ride a threshold; an `apply_delta` is terminal and is **pinned to
  always-confirm**. That is a safety decision, not a tuning one, and it reshapes the dial (P4),
  the review loop (P5), and the wiring (P6).

Both are closed with a pointer here rather than edited, because the slicing changed.

## 3. Key facts confirmed in the existing code

- **The insertion point is one branch.** `hosts/discord/router.py:classify()` returns `Ignore()`
  for a `NoStructuredBlock` outcome (lines 55–56) — today an addressed prose message is dropped.
  This work fills *that* branch (for addressed prose); everything else in `classify` is untouched.
  The branch's docstring (`ingest.py:NoStructuredBlock`) already names "the prose path (phase 2)."
- **The trust boundary to re-enter is `ingest.ingest()` → `protocol.validate()`.** The parsed
  candidate is re-serialized into the same `` ```facedancer `` fenced form and run back through
  the identical `ingest`/`validate` boundary a hand-typed block goes through. The fence regex is
  anchored to line-start specifically so a model's hallucinated fence cannot forge a block
  (`ingest.py:_BLOCK_RE`). The parser feeds this boundary; it never bypasses it.
- **The fake-able-boundary precedent is `Transport`/`FakeTransport`** (`hosts/discord/transport.py`)
  and `ModelGateway`/`NullModelGateway` (`membrane/instrumentation.py`): a `Protocol`, an in-memory
  fake the tests drive, and a thin real implementation behind the same interface (`client.py`).
  The parser boundary copies this exactly — which is what keeps the build model-free.
- **The waiter + expiry mechanism is `Waiters`** (`hosts/discord/waiters.py`, a `delta_id →
  Future` registry the worker blocks on and the dispatcher resolves) plus `ExchangeStore`
  (`exchange.py`) with its injected-clock `expire()` (activity-TTL). The review loop reuses both.
- **The model is kept off the write path by construction** (`membrane/seam.py`: `Applied` is
  mintable only by `dispose()` inside a `model_calls_forbidden` region). The dial's
  `apply`-always-confirm pin is this same "host proposes, code disposes" principle expressed at
  the parse boundary.
- **Naming collision (brief §10).** `hosts/prose.py:ProseHost` is a *resolution-loop adjudicator
  test double* ("a dumb, prose-only host: reads claim strings, commits proposes unchanged"),
  paired with `StructuredHost`. It is unrelated to this Phase-2 *prose-parse path*. It is
  referenced in 6 files (`hosts/__init__.py`, `test_prose.py`, `test_acceptance_criteria.py`,
  `test_ac9_host_agnostic.py`, `test_api.py`, plans/specs). Rename it before "prose" overloads.

## 4. The issues

Internal labels **P0–P9**; GitHub numbers filled in after filing (see the table at the end).

### Precursor

**P0. Rename the `ProseHost` adjudicator double.**
Clear the §10 naming collision before "prose" means two things in the Discord host. Rename
`ProseHost` to a name that does not collide with the prose-parser path (suggest `RawHost` — it
"commits raw" — keeping `StructuredHost` unchanged), updating its ~6 references. Pure, mechanical,
no behavior change; the AC9 host-agnostic test must stay green.

### Evaluation-first

**P1. Eval corpus + precision measurement harness.**
A small **hand-authored** corpus of `prose → expected structured` pairs (George's call: hand-
authored, including deliberate ambiguity cases that exercise each signal type), plus a harness
that reports parser **precision at each ambiguity level**. Built **model-free**: it runs against
the scripted fake (P2) as a smoke test that the apparatus works (the fake is right by
construction, so it reports ~100% — proving the harness, not the parser). This is the evidence the
threshold is later set from. *AC §9-8.*

### The parser machine (model-free)

**P2. Parser boundary: `ProseParser` Protocol + scripted fake.**
Prose → a *candidate* (a `` ```facedancer `` fenced-block-shaped string), behind a swappable
boundary mirroring `Transport`. The parser earns **zero trust**: its output is not a protocol
message, it is a candidate that re-enters the existing validation boundary. It emits **no**
self-reported confidence (DD5). A `ProseParser` `Protocol`, a `ScriptedFakeParser` the tests
drive, and the seam the real model later sits behind. *Supersedes #57. AC §9-3.*

**P3. Structural ambiguity signals.**
Extract the structural signals the host can trust: salient tokens the parse left **unconsumed**,
required fields the prose did not supply and the parser had to **invent**, and the presence of
**more than one valid parse**. Pure. The exact signal set and how they combine into one routing
input is resolved by a **spike against the corpus** (open Q1; multi-effect prose, open Q6, is in
scope for that spike — emit multiple candidates vs treat multiplicity as itself a signal). Note
the load-bearing distinction: **validity ≠ confidence** — "12 fire" mis-read as "12 cold"
validates perfectly and is wrong; only these signals catch the valid-but-wrong case. *AC §9-4.*

**P4. Risk-weighted routing dial.**
A pure function `(candidate, signals, message_type, threshold) → AUTO_SUBMIT | REVIEW`. Auto-
submittability tracks **downstream recourse**: a `propose_delta` has recourse (the character can
contest, the loop adjudicates) and may auto-submit at or above threshold; an `apply_delta` is
terminal and is **pinned to always-confirm — no threshold, no model quality, no later
optimization moves it onto the auto path** (brief §4, §6). Table-driven, safety-critical. *AC
§9-5, §9-7.*

### The async glue (isolated thin)

**P5. Pending-parse review loop.**
Post the host's reading, wait for the DM's confirm-or-edit, and on confirm proceed / on edit
resubmit through validation / on timeout **expire without committing any state**. Reuses `Waiters`
+ the `ExchangeStore` TTL/`expire()` pattern, but with a **pending-parse identity distinct from
the protocol exchange's `delta_id`** (DD4). Confirm/edit UX over Discord (reaction vs reply vs
edited resubmission, open Q3) and whether an edited resubmission re-parses or takes the structured
path (open Q4) are decided in this issue's design. *AC §9-6.*

### The host wiring (integration core)

**P6. Wire the no-structured-block branch → parser path.**
Fill `router.py`'s `NoStructuredBlock → Ignore()` branch: an **addressed** prose message now
parses (P2) → re-serializes → re-enters `ingest()`/`validate()` (the *identical* boundary, no
privileged path — an invalid candidate is rejected exactly as a hand-typed invalid block, same
human-readable error) → the dial (P4) decides auto-submit vs the review loop (P5). Unaddressed
prose still ignores. This is the seam the whole machine bolts onto, *in front of* the trust
boundary, never around it. *AC §9-1, §9-2, §9-9.*

### Tuning + model (last)

**P7. Model-backed parser, integrated last.**
The real parser implementation behind the P2 boundary: a host-side, **unconstrained** (may be
frontier) model — it is the host's parser, **not** the embedded character brain — measured
against the corpus (P1). Explicitly the final build step per DD3. The only issue in this set that
touches a model. *AC §9-3 is satisfied for the fake before this lands.*

**P8. Tune the threshold against the corpus.**
Run P1's harness against P7 to get real precision-at-ambiguity-level numbers, then set the
cutoff(s) — turning "the 2026 models are better than you think" into a precision number at a
threshold. Decide the threshold representation: per-message-type cutoffs vs a risk-tier mapping
with `apply` hard-pinned (open Q7). Depends on P1 + P4 + P7. *AC §9-7, §9-8.*

### Acceptance

**P9. Phase 2/3 acceptance suite.**
The brief §9 acceptance criteria as executable tests over the **scripted fake** (model-free,
verifiable by the `ModelGateway`/instrumentation), mirroring the Phase-1 suite (#56). Asserts: a
low-ambiguity `propose` at/above threshold auto-submits while the *same* parse with an injected
signal routes to review (same code path, signal-controlled); the `apply`-always-confirm pin
holds; the review round-trip confirms/edits/expires-without-commit; moving the threshold changes
the auto-vs-surface split; Phase-1 structured behavior is unchanged (regression green); and no
path commits a misread to authoritative state without confirmation or downstream recourse. *AC
§9-3,4,5,6,9,10.*

## 5. Sequencing

```
P0  (rename, anytime — do first to avoid churn)
P1  ─┐  (corpus + harness, model-free)
P2  ─┴─ P3 ─ P4 ─ P5 ─ P6 ─ P9     (the machine, proven against the scripted fake)
                                    then, last:
P7 (model) ─ P8 (tune the threshold against the corpus, via P1's harness)
```
P6 is the integration core (parser + signals + dial + review wired into the host). P9 proves the
whole machine model-free. P7 and P8 come **after** P9 is green — the architecture is proven
against the bad case before the good case is observed (DD3).

## 6. Open questions, placed

| Brief open question | Placement |
|---|---|
| Exact structural ambiguity signals + how they combine | Spike in **P3** (against the corpus) |
| Eval corpus source & size | **Resolved (George): hand-authored pairs** → scoped in **P1** |
| Confirm/edit UX over Discord | Decided in **P5**'s design; tuned against Conrad's game |
| Edited resubmission: re-parse vs structured path | Decided in **P5** (likely: structured edit → structured path; re-prosed edit → re-parse) |
| Pending-parse expiry when the DM never answers | **P5**, reusing the `ExchangeStore` TTL/expire pattern |
| Multi-effect prose: multiple candidates vs a signal | Folded into **P3**'s spike |
| Threshold representation (per-type cutoffs vs risk-tier map) | **P8**, after the corpus exists |

## 7. Constraints carried into every issue

- **No bypass of the trust boundary.** Every parsed candidate flows through the same `ingest`/
  `validate` as a hand-typed block. There is no path by which a parse reaches state without it.
- **Model-agnostic, model-free-testable.** The full machine is exercised by tests with the
  scripted fake and no model call (assertable via the `ModelGateway` instrumentation). The real
  model is the last thing added (P7).
- **Phase 1 is unchanged.** Structured blocks still route straight through; this work is purely
  additive on the no-structured-block branch. Phase-1 regression stays green.
- **`apply` is always-confirm.** No threshold, no model quality, no later optimization moves an
  `apply_delta` onto the auto-submit path.
- **The host stays rules-blind.** The parser maps prose to protocol *shape*, not to game rules.
- **Light dependencies, model behind the boundary.**

## 8. Issue-number map

GitHub numbers: **P0 #61 · P2 #62 · P1 #63 · P3 #64 · P4 #65 · P5 #66 · P6 #67 · P7 #68 ·
P8 #69 · P9 #70.** (Created in dependency order, so each issue's "Depends on" references an
already-filed number.) Placeholders **#57** and **#58** were closed as not-planned, superseded by
this set (§2 DD5). **#59** stays open.

| Internal | Title | GitHub |
|---|---|---|
| P0 | Rename the `ProseHost` adjudicator double | #61 |
| P1 | Eval corpus + precision measurement harness | #63 |
| P2 | Parser boundary — `ProseParser` Protocol + scripted fake | #62 |
| P3 | Structural ambiguity signals | #64 |
| P4 | Risk-weighted routing dial | #65 |
| P5 | Pending-parse review loop | #66 |
| P6 | Wire the no-structured-block branch → parser path | #67 |
| P7 | Model-backed parser, integrated last | #68 |
| P8 | Tune the threshold against the corpus | #69 |
| P9 | Phase 2/3 acceptance suite | #70 |
