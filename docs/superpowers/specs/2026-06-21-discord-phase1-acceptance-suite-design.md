# Discord host — Phase-1 acceptance suite (issue #56 / decomposition issue E)

**Date:** 2026-06-21
**Source brief:** "Discord Host" (Brief B), §9 acceptance criteria
**Decomposition:** `2026-06-20-discord-host-decomposition-design.md` (issue **E**)
**Status:** approved design; plan + implementation follow
**Executor:** Blueberry (local Qwen 3.6 35b a3b via `pi -p`); review stays on the frontier.

## 1. What this is

A single test file that expresses the brief's **Phase-1 acceptance criteria** as executable
tests over the real `DiscordHost`, mirroring the v0 acceptance suite
(`tests/test_acceptance/test_acceptance_criteria.py`, issue #28). It is the executable P1
contract: it reads top-to-bottom, one test per criterion, each driving the production path the
criterion describes and asserting the criterion's observable guarantee.

This is a **test-only** issue. Every behavior it asserts already exists (built across #51–#60).
The suite's value is not new coverage of edge cases — the unit/integration tests
(`tests/test_hosts/test_discord_*.py`) own that — but a standalone, criterion-level contract a
reader can use to confirm Phase 1 is met. Overlap with the unit tests is intentional and
mirrors how #28 overlaps the core unit tests.

## 2. Source criteria (brief §9)

Phase-1 criteria covered:

- **P1-#1** — an addressed, tagged structured `propose_delta` that is malformed / invalid /
  unknown-op is rejected with a human-readable error rather than mutating state.
- **P1-#2** — a valid inbound `propose_delta` whose tags match a mechanical rider causes the
  character to auto-contest, rendered as readable channel prose, with **no model call**.
- **P1-#3** — the host mints a `delta_id`; the exchange's later messages (roll request, roll
  result, apply) correlate to it, and the host reassembles the exchange correctly from
  interleaved channel messages.
- **P1-#4** — a full reactive round-trip completes over Discord (propose → contest → roll
  request → roll result → apply → state updated), driven entirely by structured human messages,
  **model-free**.
- **P1-#5** — an inbound `apply_delta` bearing an unknown or never-proposed `delta_id` is
  rejected, not applied.
- **host-agnostic** — the same host serves a 5e character and a non-5e character with no
  host-side change (ruleset-agnostic).
- **explicit-invocation** — the character is invoked only when explicitly addressed; unaddressed
  channel chatter does not trigger it.

The P2/P3 criteria (parser, confidence dial) are out of scope; they land with issues F and G.

## 3. Location and shape

**File:** `tests/test_acceptance/test_discord_acceptance_criteria.py` — a new, self-contained
file in the acceptance package, parallel to the v0 suite. It repeats a helper or two rather than
sharing a module, matching #28's self-contained style; the contract file's worth is being
readable in isolation.

The tests are `async def` and run under the project's existing `asyncio_mode = auto` pytest
configuration (the same mechanism `tests/test_hosts/test_discord_host.py` relies on); no
per-test decorator is needed.

## 4. The tests

One test per criterion, named for the criterion so the file reads as the contract.

### P1-#1 — `test_p1_01_malformed_structured_payload_rejected`
Deliver an **addressed** inbound carrying a tagged `facedancer` block for each of three
rejection flavors, and assert the host posts a human-readable error and leaves `bundle.state`
unchanged:
- **malformed** — the tagged block contains text that is not valid JSON;
- **invalid** — well-formed JSON that fails protocol validation (e.g. bad/missing
  `schema_version` or a required field absent);
- **unknown-op** — a structurally valid delta carrying an `op` outside the closed `EffectOp`
  vocabulary.

The host routes these through the classifier, which returns `ReplyError`; `_handle_inbound`
posts `action.reason`. The assertion is that an error string surfaces in `transport.sent` and
that `bundle.state` (hp and resources) is byte-for-byte unchanged.

### P1-#2 — `test_p1_02_valid_propose_auto_contests_as_prose_no_model`
Deliver an addressed valid `propose_delta` whose tags match the caster bundle's mechanical
rider. Assert the host posts the auto-contest as readable prose (an exact substring such as
`"saving throw"` from the renderer), wrapped in `assert_no_model_calls()`. The no-model
guarantee is asserted, not assumed: the recorder contextvar set by `recorded_model_calls()`
propagates into the `asyncio.to_thread` worker (`to_thread` copies the context), so a model call
anywhere in the round-trip would be recorded.

### P1-#3 — `test_p1_03_minted_delta_id_reassembles_interleaved_exchange`
Pin the minted id with `mint=lambda: DELTA`. Deliver the addressed propose; assert the host's
post surfaces `str(DELTA)` (the id the DM echoes back). Then deliver an **unrelated chatter
message** (unaddressed, non-structured) to interleave, followed by the correlated follow-ups
carrying `DELTA`. Assert the exchange completes (the store closes the exchange) — proving the
host reassembles the correct exchange despite the interleaved message.

### P1-#4 — `test_p1_04_full_reactive_round_trip_model_free`
The full reactive round-trip, model-free, asserted end to end:
1. addressed `propose_delta` (10 fire damage) → host mints `DELTA`, character auto-contests;
2. DM posts `request_roll` (dexterity_save, dc 15) carrying `DELTA` → character rolls
   `natural 13 + 3 = 16` and reports the roll result as prose;
3. DM posts `apply_delta` (halved 5 damage) carrying `DELTA` → state updates.

Assert the final `bundle.state.hp == 15` (20 − 5) and wrap the whole interaction in
`assert_no_model_calls()`. Uses `random.Random(0)` (natural 13 is pinned).

### P1-#5 — `test_p1_05_apply_unknown_delta_id_rejected`
Deliver an `apply_delta` bearing a freshly-minted, never-proposed `delta_id`. Assert the host
posts an "unknown or expired exchange" error and `bundle.state` is unchanged (nothing applied).

### host-agnostic — `test_host_agnostic_one_host_two_characters`
A shared `_make_host(transport, bundle, *, store, rng)` factory constructs the host identically
for two different characters; **only the bundle argument differs**, demonstrating the host
carries no rules knowledge:
- a **caster** (`_caster_bundle()`): fire/dexterity-save flavor, driven through a full round-trip
  with a roll (propose `fire` → contest → request_roll → roll_result → apply), ending at a
  rule-appropriate hp;
- a **marine** (`_marine_bundle()`): a different tag vocabulary (trigger tag e.g. `psychic`,
  claim e.g. `"Adeptus Astartes — I have a save against that"`, effect `NEGATE` or `SCALE`),
  driven through a shorter round-trip where the DM applies directly after the contest with no
  roll (propose → contest → apply), ending at its own rule-appropriate state.

Assert both resolve through the identical host wiring, that their contest proses carry **distinct
claims**, and that their final states differ per their own rules — the host did no rules work.
This mirrors #28's `test_ac09_same_bundle_is_host_agnostic`, transposed from "one bundle, two
hosts" to the brief's "one host, two characters."

### explicit-invocation — `test_explicit_invocation_ignores_unaddressed_chatter`
Deliver unaddressed plain chatter and an **unaddressed structured `propose_delta`**; assert
`transport.sent == []` (neither triggers the character). Then a positive control: an **addressed**
propose does produce output, so the test cannot pass vacuously (e.g. by a wiring bug that
silences all output).

## 5. Helpers (self-contained)

Mirroring `tests/test_hosts/test_discord_host.py`:

- `_caster_bundle()` / `_marine_bundle()` — the two characters.
- `_inbound(content, *, addressed)` — builds an `InboundMessage`; `addressed=True` puts the
  character id in `mentions`.
- `_block(message)` — wraps a protocol message's JSON in a ```` ```facedancer ```` block.
- `_make_host(transport, bundle, *, store=None, rng=None)` — the single host-construction site,
  used unchanged across characters to make host-agnosticism structural.
- `_until(predicate, *, timeout)` — polls by yielding to the event loop (`await asyncio.sleep`)
  until the off-loop worker has made progress; the synchronization primitive every async
  assertion uses.
- `assert_no_model_calls()` — imported/adapted from the #28 suite (`recorded_model_calls()` from
  `face_dancer.membrane`); wraps the model-free criteria.

Determinism: `random.Random(0)` (pinned natural 13), a module-level `DELTA = UUID(int=...)`, and
`mint=lambda: DELTA` on the `ExchangeStore` where a pinned id is asserted. A safe per-await
`timeout` (e.g. 5.0) so a hung worker fails fast rather than hanging the suite.

## 6. Non-goals

- No new production code. If a criterion cannot be expressed against the current host, that is a
  finding to raise, not a reason to change `src/` inside this issue.
- No P2/P3 criteria (parser, confidence dial) — issues F (#57) and G (#58).
- No performance, restart-persistence (#59), or multi-character orchestration assertions.

## 7. Done when

- `tests/test_acceptance/test_discord_acceptance_criteria.py` exists with the seven tests above,
  all passing.
- The model-free criteria (#2, #4) assert no model call via instrumentation.
- The host-agnostic test constructs both characters through one unchanged factory.
- Full suite green under `python -m pytest`; `mypy` and `ruff` clean.
