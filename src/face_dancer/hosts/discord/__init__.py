"""The Discord host: a concrete instance of the Session/Host seam over a real channel."""

from face_dancer.hosts.discord.client import DiscordTransport
from face_dancer.hosts.discord.exchange import Exchange, ExchangeStore
from face_dancer.hosts.discord.ingest import (
    BLOCK_TAG,
    Admitted,
    IngestOutcome,
    NoStructuredBlock,
    Rejected,
    ingest,
)
from face_dancer.hosts.discord.renderer import render
from face_dancer.hosts.discord.router import (
    Action,
    DeliverToExchange,
    Ignore,
    ReplyError,
    StartExchange,
    classify,
)
from face_dancer.hosts.discord.transport import (
    FakeTransport,
    InboundHandler,
    InboundMessage,
    Transport,
    is_addressed,
)

__all__ = [
    "Action",
    "Admitted",
    "BLOCK_TAG",
    "DeliverToExchange",
    "DiscordTransport",
    "Exchange",
    "ExchangeStore",
    "FakeTransport",
    "Ignore",
    "InboundHandler",
    "InboundMessage",
    "IngestOutcome",
    "NoStructuredBlock",
    "Rejected",
    "ReplyError",
    "StartExchange",
    "Transport",
    "classify",
    "ingest",
    "is_addressed",
    "render",
]
