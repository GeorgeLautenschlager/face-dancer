"""The Discord host: a concrete instance of the Session/Host seam over a real channel."""

from face_dancer.hosts.discord.client import DiscordTransport
from face_dancer.hosts.discord.transport import (
    FakeTransport,
    InboundHandler,
    InboundMessage,
    Transport,
    is_addressed,
)

__all__ = [
    "DiscordTransport",
    "FakeTransport",
    "InboundHandler",
    "InboundMessage",
    "Transport",
    "is_addressed",
]
