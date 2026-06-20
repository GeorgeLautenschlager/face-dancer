"""The turn harness: wire a bundle into a loop and drive one full turn."""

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
