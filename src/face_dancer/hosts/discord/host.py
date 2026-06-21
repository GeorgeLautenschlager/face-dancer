"""The Discord host: the async orchestrator wiring transport, classifier, and resolution loop.

Implements Option A (D1). The event loop runs the transport and dispatcher; each inbound
exchange's synchronous ResolutionLoop runs off-loop in a worker thread (asyncio.to_thread). A
_LoopChannel bridges the worker's blocking post/await_reply to the loop via
run_coroutine_threadsafe and a Waiters registry. The host mints the delta_id, surfaces it in
posts, and closes the exchange when the worker finishes or abandons.
"""

from __future__ import annotations

import asyncio
import random
from concurrent.futures import TimeoutError as FutureTimeoutError
from uuid import UUID

from face_dancer.bundle import Bundle
from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.router import (
    DeliverToExchange,
    ReplyError,
    StartExchange,
    classify,
)
from face_dancer.hosts.discord.session import DiscordSession, ExchangeAbandoned, SessionError
from face_dancer.hosts.discord.transport import InboundMessage, Transport
from face_dancer.hosts.discord.waiters import Waiters
from face_dancer.hosts.harness import build_loop
from face_dancer.membrane import ModelGateway
from face_dancer.protocol import Message, ProposeDelta
from face_dancer.resolution import ApplyError, ResolutionError, ResolutionLoop


class _LoopChannel:
    """Bridges a worker thread's blocking post/await_reply to the event loop."""

    def __init__(
        self,
        *,
        delta_id: UUID,
        transport: Transport,
        loop: asyncio.AbstractEventLoop,
        waiters: Waiters,
    ) -> None:
        self._delta_id = delta_id
        self._transport = transport
        self._loop = loop
        self._waiters = waiters

    def post(self, text: str) -> None:
        message = f"{text}\n[delta_id: {self._delta_id}]"
        future = asyncio.run_coroutine_threadsafe(self._transport.send(message), self._loop)
        future.result()

    def await_reply(self, timeout: float) -> Message:
        future = self._waiters.register(self._delta_id)
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError as exc:
            self._waiters.cancel(self._delta_id)
            raise ExchangeAbandoned(f"exchange {self._delta_id} abandoned") from exc


class DiscordHost:
    """Drives reactive exchanges over a transport, model-free, via the resolution spine."""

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
    ) -> None:
        self._transport = transport
        self._bundle = bundle
        self._store = store
        self._character_id = character_id
        self._timeout = timeout
        self._waiters = Waiters()
        self._resolver: ResolutionLoop = build_loop(bundle, gateway=gateway, rng=rng)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self) -> None:
        """Capture the running event loop and subscribe to the transport.

        Must be called from within a running event loop (inside an async function).
        """
        self._loop = asyncio.get_running_loop()
        self._transport.subscribe(self._handle_inbound)

    async def _handle_inbound(self, message: InboundMessage) -> None:
        action = classify(message, store=self._store, character_id=self._character_id)
        if isinstance(action, StartExchange):
            await self._start_exchange(action.propose)
        elif isinstance(action, DeliverToExchange):
            self._store.touch(action.delta_id)
            self._waiters.resolve(action.delta_id, action.message)
        elif isinstance(action, ReplyError):
            await self._transport.send(action.reason)
        # Ignore: do nothing.

    async def _start_exchange(self, propose: ProposeDelta) -> None:
        exchange = self._store.open()
        minted = propose.model_copy(update={"correlation_id": exchange.delta_id})
        task = asyncio.create_task(self._run_exchange(exchange.delta_id, minted))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_exchange(self, delta_id: UUID, propose: ProposeDelta) -> None:
        assert self._loop is not None
        channel = _LoopChannel(
            delta_id=delta_id,
            transport=self._transport,
            loop=self._loop,
            waiters=self._waiters,
        )
        session = DiscordSession(channel=channel, speaker=self._bundle.name, timeout=self._timeout)
        try:
            await asyncio.to_thread(self._resolver.resolve_inbound, propose, session)
        except ExchangeAbandoned:
            await self._transport.send(f"Exchange {delta_id} expired (no response).")
        except SessionError as exc:
            await self._transport.send(f"Exchange {delta_id} could not be resolved: {exc}")
        except (ResolutionError, ApplyError) as exc:
            await self._transport.send(f"Exchange {delta_id} could not be applied: {exc}")
        finally:
            if self._store.get(delta_id) is not None:
                self._store.close(delta_id)
