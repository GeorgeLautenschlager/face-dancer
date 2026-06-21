"""The runner entrypoint: read config from the environment and launch the bot.

Import-safe without discord.py installed — this module imports no discord symbols at module
scope. The discord-dependent client lives in app.py and is imported lazily inside main(), so
`import face_dancer.hosts.discord` (and CI, which omits the [discord] extra) keeps working.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Repo root is parents[4] of this file: discord/ -> hosts/ -> face_dancer/ -> src/ -> repo.
# The package is editable-installed, so __file__ points into the source tree.
_DEFAULT_BUNDLE = Path(__file__).resolve().parents[4] / "examples" / "tumbler.json"


@dataclass(frozen=True)
class RunnerConfig:
    """Connection settings for one bot process, sourced from the environment."""

    token: str
    channel_id: int
    bundle_path: Path
    timeout: float

    @classmethod
    def from_env(cls) -> RunnerConfig:
        token = os.environ.get("FACE_DANCER_DISCORD_TOKEN")
        if not token:
            raise RuntimeError("FACE_DANCER_DISCORD_TOKEN is required")

        raw_channel = os.environ.get("FACE_DANCER_DISCORD_CHANNEL_ID")
        if not raw_channel:
            raise RuntimeError("FACE_DANCER_DISCORD_CHANNEL_ID is required")
        try:
            channel_id = int(raw_channel)
        except ValueError as exc:
            raise RuntimeError("FACE_DANCER_DISCORD_CHANNEL_ID must be an integer") from exc

        bundle_path = Path(os.environ.get("FACE_DANCER_BUNDLE_PATH", str(_DEFAULT_BUNDLE)))
        timeout = float(os.environ.get("FACE_DANCER_DISCORD_TIMEOUT", "300.0"))
        return cls(token=token, channel_id=channel_id, bundle_path=bundle_path, timeout=timeout)


def main() -> None:
    """Build the discord client and run it. Blocks until the process is stopped."""
    config = RunnerConfig.from_env()

    # Imported only after config validates, so a misconfigured deploy reports the missing
    # variable instead of an unrelated ImportError if the [discord] extra is absent.
    from face_dancer.hosts.discord.app import FaceDancerClient

    FaceDancerClient(config).run(config.token)
