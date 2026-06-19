"""Mock hosts — test doubles implementing the host side of the protocol contract.

Real hosts (game engines, DM agents, human-run Discord sessions) are external;
these mocks exist for unit and integration testing only.
"""

from face_dancer.hosts.base import AffordanceError, Host
from face_dancer.hosts.harness import TurnRecord, build_loop, play_turn
from face_dancer.hosts.prose import ProseHost
from face_dancer.hosts.structured import StructuredHost

__all__ = [
    "AffordanceError",
    "Host",
    "ProseHost",
    "StructuredHost",
    "TurnRecord",
    "build_loop",
    "play_turn",
]
