# Async session + dispatcher shell (issue #60)

**Date:** 2026-06-20
**Issue:** #60 (Phase 1, issue C2b — the async half of the original C2)
**Parent:** Brief B decomposition — `docs/superpowers/specs/2026-06-20-discord-host-decomposition-design.md`
**Executor:** local Pi subagent (Blueberry) via local-subagent-driven-development; the controller
(frontier) may step in on the async tasks per the skill's escalation path.

## 1. Purpose

Realize Option A (decision D1): keep `ResolutionLoop` synchronous and run it **off the event
loop** in a worker thread, while a `DiscordSession` satisfies each `adjudicate_*` call by posting
to the channel and blocking on the DM's correlated reply. The inbound dispatcher (on the loop)
executes the verdicts of the routing classifier (#55). This is the integration core that ties
A (#51), B (#52), D (#53), C1 (#54), and C2a (#55) into a working reactive round-trip.

It proves AC P1-#3 (the host mints a `delta_id`; later messages correlate to it; the exchange is
reassembled from interleaved channel messages) and AC P1-#4 (a full reactive round-trip — propose
→ contest → roll request → roll result → apply → state updated — driven by structured human
messages, model-free).

## 2. Why a worker thread (the bridge)

`ResolutionLoop.resolve_inbound(propose, session)` is synchronous: it calls
`session.adjudicate_propose(...)` and `session.adjudicate_roll(...)` and expects immediate
returns. A Discord reply arrives asynchronously, minutes later. If `resolve_inbound` ran on the
event loop, blocking for that reply would freeze the loop and the dispatcher could never deliver
it — deadlock. So each exchange's `resolve_inbound` runs in a worker thread (`asyncio.to_thread`);
its `adjudicate_*` (worker thread) post via `run_coroutine_threadsafe` and block on a
`concurrent.futures.Future` the dispatcher (loop thread) resolves. The synchronous spine is reused
untouched, exactly as D1 requires.

## 3. The testability seam

`DiscordSession` never touches threads. It depends on an `ExchangeChannel` interface
(`post`, `await_reply`). The real channel bridges to the loop; a fake channel in tests returns
canned replies. This isolates the session's logic (what to render/post, type-checking the reply)
from the async machinery, and confines the genuinely-async code to one module with one
integration test.

## 4. Modules

### 4.1 `waiters.py` — `Waiters`

A `delta_id → Future` registry. A `threading.Lock` guards the dict; `concurrent.futures.Future`
is threadsafe on its own.

```python
from concurrent.futures import Future
from uuid import UUID

from face_dancer.protocol import Message


class Waiters:
    def register(self, delta_id: UUID) -> Future[Message]: ...
        # create a Future, store under delta_id, return it. Raise RuntimeError if one already
        # registered for that delta_id (an exchange awaits one reply at a time).
    def resolve(self, delta_id: UUID, message: Message) -> bool: ...
        # pop the waiter and set_result(message); return True. Return False if none registered.
    def cancel(self, delta_id: UUID) -> None: ...
        # pop and discard the waiter if present (timeout cleanup); no error if absent.
```

### 4.2 `session.py` — `ExchangeChannel`, `DiscordSession`, `SessionError`, `ExchangeAbandoned`

```python
class ExchangeChannel(Protocol):
    def post(self, text: str) -> None: ...                    # blocking post (worker thread)
    def await_reply(self, timeout: float) -> Message: ...     # blocks; ExchangeAbandoned on timeout


class SessionError(Exception):
    """The DM's reply was the wrong message type for this await-point."""


class ExchangeAbandoned(Exception):
    """No DM reply arrived within the timeout."""


class DiscordSession:
    """A Session (the host-side seam) backed by an ExchangeChannel. Runs in the worker thread."""

    def __init__(self, *, channel: ExchangeChannel, speaker: str, timeout: float) -> None: ...

    def adjudicate_intent(self, intent: Intent) -> ProposeDelta:
        raise NotImplementedError("the Discord host is reactive-only in phase 1")

    def adjudicate_propose(self, propose, contest) -> RequestRoll | ApplyDelta: ...
        # post: render(contest, speaker) if contest is not None, else "{speaker} raises no
        # objection." Then await_reply(timeout). The reply must be a RequestRoll or ApplyDelta;
        # any other type raises SessionError.
    def adjudicate_roll(self, result) -> ApplyDelta: ...
        # post render(result, speaker); await_reply(timeout); reply must be ApplyDelta else
        # SessionError.
```

`DiscordSession` structurally satisfies the `Session` protocol from
`face_dancer.resolution.loop`. `render` is #53. `ExchangeAbandoned` raised by `await_reply`
propagates out of `resolve_inbound` to the dispatcher.

### 4.3 `host.py` — `DiscordHost` + `_LoopChannel`

```python
class DiscordHost:
    def __init__(
        self,
        *,
        transport: Transport,
        bundle: Bundle,
        gateway: ModelGateway,
        store: ExchangeStore,
        character_id: str,
        timeout: float,
        rng: random.Random | None = None,
    ) -> None: ...

    def start(self) -> None: ...
        # capture asyncio.get_running_loop(); transport.subscribe(self._handle_inbound).

    async def _handle_inbound(self, message: InboundMessage) -> None: ...
        # action = classify(message, store=self._store, character_id=self._character_id)
        #   StartExchange      -> await self._start_exchange(action.propose)
        #   DeliverToExchange  -> self._store.touch(delta_id); self._waiters.resolve(delta_id, msg)
        #   ReplyError         -> await self._transport.send(action.reason)
        #   Ignore             -> pass
```

- `_start_exchange(propose)`: `ex = store.open()`; `propose = propose.model_copy(update=
  {"correlation_id": ex.delta_id})`; `asyncio.create_task(self._run_exchange(ex.delta_id,
  propose))`. The host **mints and overrides** the inbound propose's `correlation_id` — the DM
  never invents it.
- `_run_exchange(delta_id, propose)`: build a `_LoopChannel(delta_id, transport, loop, waiters)`
  and a `DiscordSession(channel, speaker=bundle.name, timeout)`; `await
  asyncio.to_thread(self._resolver.resolve_inbound, propose, session)`. On `ExchangeAbandoned`
  post "Exchange {delta_id} expired (no response)."; on `SessionError` post the failure; `finally`
  `store.close(delta_id)` if still open.
- `_LoopChannel` (implements `ExchangeChannel`):
  - `post(text)`: `run_coroutine_threadsafe(transport.send(f"{text}\n[delta_id: {delta_id}]"),
    loop).result()` — surfaces the `delta_id` so the DM echoes it into their block's
    `correlation_id`.
  - `await_reply(timeout)`: `fut = waiters.register(delta_id)`; `return fut.result(timeout)`;
    on `concurrent.futures.TimeoutError`, `waiters.cancel(delta_id)` and raise `ExchangeAbandoned`.

The host builds its `ResolutionLoop` from the bundle via `build_loop(bundle, gateway=gateway,
rng=rng)` (the existing `face_dancer.hosts.harness.build_loop`). Phase 1 is model-free:
the gateway is a `NullModelGateway`.

## 5. Data flow (one full exchange)

1. DM posts a `propose_delta` (addressed). Dispatcher: `classify` → `StartExchange`; `store.open()`
   mints `delta_id`; rewrite the propose's `correlation_id`; spawn the worker.
2. Worker: `resolve_inbound` computes the contest (pure), calls `adjudicate_propose`, which posts
   the rendered contest (+ `delta_id`) and blocks.
3. DM posts a `request_roll` carrying the `delta_id` as `correlation_id`. Dispatcher: `classify` →
   `DeliverToExchange`; `store.touch`; `waiters.resolve` unblocks the worker; `adjudicate_propose`
   returns the `RequestRoll`.
4. Worker: `roll(...)` (pure), then `adjudicate_roll` posts the rendered roll result and blocks.
5. DM posts an `apply_delta` (same `delta_id`). Dispatcher delivers it; `adjudicate_roll` returns
   it; `apply(...)` updates the bundle's state.
6. Worker returns; `finally` `store.close(delta_id)`.

## 6. Testing

### 6.1 `Waiters` (synchronous)
- `register` returns a `Future`; `resolve` sets its result; `future.result()` returns the message.
- `resolve` on an unknown `delta_id` returns `False`.
- a second `register` for a live `delta_id` raises `RuntimeError`.
- `cancel` removes a waiter; a subsequent `resolve` returns `False`; `cancel` of an absent id is a
  no-op.

### 6.2 `DiscordSession` against a fake channel (no real threads)
A `_FakeChannel` records `post` calls and returns canned `await_reply` values (or raises
`ExchangeAbandoned`).
- `adjudicate_propose` with a contest posts the rendered contest and returns a canned
  `RequestRoll`; with `contest=None` posts "{speaker} raises no objection." and returns a canned
  `ApplyDelta`.
- `adjudicate_propose` whose reply is neither `RequestRoll` nor `ApplyDelta` (e.g. a `RollResult`)
  raises `SessionError`.
- `adjudicate_roll` posts the rendered roll result and returns a canned `ApplyDelta`; a non-apply
  reply raises `SessionError`.
- `adjudicate_intent` raises `NotImplementedError`.
- a fake channel whose `await_reply` raises `ExchangeAbandoned` propagates it.

### 6.3 Full round-trip integration test (real loop + `FakeTransport` + a real bundle)
Using a bundle with a `GRANT_SAVE` rider clause and a deterministic `rng`, the test plays the DM:
- deliver an addressed `propose_delta` (e.g. fire damage); wait until the contest is posted.
- deliver a `request_roll` carrying the minted `delta_id`; wait until the roll result is posted.
- deliver an `apply_delta` carrying the `delta_id`; wait until the bundle's state reflects the
  applied change.
- assert the posted messages are readable prose, no model was called (a `NullModelGateway` /
  `model_calls_forbidden` discipline already governs the write path), the `delta_id` correlated
  all three follow-ups, and the final state is correct.

A `_until(predicate, timeout)` helper polls (`await asyncio.sleep`) until the off-loop worker has
posted / updated state, giving the test deterministic synchronization without real wall-clock
waits. The minter is injected so the `delta_id` is known up front.

This single test is the hardest artifact in the issue; it is written in full in the plan.

## 7. Layout

- Create: `src/face_dancer/hosts/discord/waiters.py`, `session.py`, `host.py`.
- Modify: `src/face_dancer/hosts/discord/__init__.py` — export `Waiters`, `ExchangeChannel`,
  `DiscordSession`, `SessionError`, `ExchangeAbandoned`, `DiscordHost`.
- Test: `tests/test_hosts/test_discord_waiters.py`, `test_discord_session.py`,
  `test_discord_host.py`.

## 8. Out of scope

- Real `discord.py` round-trip wiring — the host is transport-agnostic; the round-trip runs on
  `FakeTransport`. The real `DiscordTransport` (#51) already implements the boundary.
- Proactive / outbound play — `adjudicate_intent` raises; `resolve_outbound` is not driven.
- Persistence of in-flight exchanges across restarts — #59.
- A separate `store.expire()` janitor — per-await `timeout` is the phase-1 abandonment mechanism.
- The phase-2 prose parser and confidence dial — #57 / #58.

## 9. Acceptance

- `Waiters`, `DiscordSession` (+ `ExchangeChannel`, `SessionError`, `ExchangeAbandoned`), and
  `DiscordHost` implemented and exported from `face_dancer.hosts.discord`.
- The §6.3 round-trip test passes: a `delta_id` is minted, three interleaved follow-ups correlate
  to it, and the full propose → contest → roll → apply → state-updated cycle completes model-free
  (AC P1-#3, P1-#4).
- `Waiters` and `DiscordSession` unit tests pass.
- `mypy --strict` and `ruff` clean.
