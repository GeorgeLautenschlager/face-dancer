"""The thin real Discord transport. Requires the [discord] extra; not exercised in CI.

discord.py is referenced only under TYPE_CHECKING and through the caller-supplied client,
so this module imports cleanly without discord.py installed. Constructing a DiscordTransport
requires a real discord.Client, which the caller can only have if discord.py is present.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from face_dancer.hosts.discord.transport import InboundHandler, InboundMessage

if TYPE_CHECKING:
    import discord


class DiscordTransport:
    """A Transport backed by a discord.py client, scoped to one channel.

    Wires the client's on_message event to the subscribed handler, filtering to this
    channel and ignoring the bot's own messages. Integration-only; not run in CI.
    """

    def __init__(self, client: discord.Client, channel_id: int, bot_user_id: int) -> None:
        self._client = client
        self._channel_id = channel_id
        self._bot_user_id = bot_user_id
        self._handler: InboundHandler | None = None

        @client.event  # type: ignore[untyped-decorator]
        async def on_message(message: discord.Message) -> None:
            if self._handler is None:
                return
            if message.author.id == self._bot_user_id:
                return
            if message.channel.id != self._channel_id:
                return
            await self._handler(self._to_inbound(message))

    def subscribe(self, handler: InboundHandler) -> None:
        if self._handler is not None:
            raise RuntimeError("a handler is already subscribed")
        self._handler = handler

    async def send(self, text: str) -> str:
        channel = self._client.get_channel(self._channel_id)
        if channel is None:
            raise RuntimeError(
                f"channel {self._channel_id} not found in cache; "
                "ensure the bot is connected and has access to the channel"
            )
        message = await channel.send(text)
        return str(message.id)

    @staticmethod
    def _to_inbound(message: discord.Message) -> InboundMessage:
        return InboundMessage(
            message_id=str(message.id),
            channel_id=str(message.channel.id),
            author_id=str(message.author.id),
            content=message.content,
            mentions=frozenset(str(user.id) for user in message.mentions),
            created_at=message.created_at.timestamp(),
        )
