"""The live discord.py client. Requires the [discord] extra; imported only at runtime.

Isolated from run.py and __init__.py so the package imports cleanly without discord.py. The
bot's own id is not reliably on self.user inside setup_hook, so it is fetched via
application_info() (app.id == the bot's user id), which is also the mention key the host gates on.
"""

from __future__ import annotations

import discord

from face_dancer.bundle import Bundle
from face_dancer.hosts.discord.client import DiscordTransport
from face_dancer.hosts.discord.exchange import ExchangeStore
from face_dancer.hosts.discord.host import DiscordHost
from face_dancer.hosts.discord.run import RunnerConfig
from face_dancer.membrane import NullModelGateway


class FaceDancerClient(discord.Client):  # type: ignore[misc]
    """A discord.py client that wires the face-dancer host once its identity is known."""

    def __init__(self, config: RunnerConfig) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self._config = config
        self._bundle = Bundle.load(config.bundle_path)

    async def setup_hook(self) -> None:
        app = await self.application_info()
        bot_id = app.id  # the application id equals the bot's user id
        transport = DiscordTransport(self, self._config.channel_id, bot_id)
        host = DiscordHost(
            transport=transport,
            bundle=self._bundle,
            gateway=NullModelGateway(),
            store=ExchangeStore(ttl_seconds=self._config.timeout),
            character_id=str(bot_id),
            timeout=self._config.timeout,
        )
        host.start()
        self._host = host  # keep a strong reference for the process lifetime
