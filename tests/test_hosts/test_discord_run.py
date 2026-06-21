from pathlib import Path

import pytest

from face_dancer.bundle import Bundle
from face_dancer.hosts.discord.run import RunnerConfig

_EXAMPLES = Path(__file__).resolve().parents[2] / "examples"

_VARS = [
    "FACE_DANCER_DISCORD_TOKEN",
    "FACE_DANCER_DISCORD_CHANNEL_ID",
    "FACE_DANCER_BUNDLE_PATH",
    "FACE_DANCER_DISCORD_TIMEOUT",
]


def _clear(monkeypatch):
    for name in _VARS:
        monkeypatch.delenv(name, raising=False)


def test_tumbler_bundle_loads_and_has_expected_state():
    bundle = Bundle.load(_EXAMPLES / "tumbler.json")
    assert bundle.name == "Tumbler"
    assert bundle.state.hp == 20
    assert bundle.state.resources["potion"] == 3
    assert bundle.sheet.modifiers["dexterity_save"] == 3
    assert len(bundle.rider.clauses) == 1
    assert "fire" in bundle.rider.clauses[0].trigger.tags


def test_from_env_parses_all_fields(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("FACE_DANCER_DISCORD_TOKEN", "tok")
    monkeypatch.setenv("FACE_DANCER_DISCORD_CHANNEL_ID", "42")
    monkeypatch.setenv("FACE_DANCER_BUNDLE_PATH", "/tmp/custom.json")
    monkeypatch.setenv("FACE_DANCER_DISCORD_TIMEOUT", "12.5")
    cfg = RunnerConfig.from_env()
    assert cfg.token == "tok"
    assert cfg.channel_id == 42
    assert cfg.bundle_path == Path("/tmp/custom.json")
    assert cfg.timeout == 12.5


def test_from_env_applies_defaults(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("FACE_DANCER_DISCORD_TOKEN", "tok")
    monkeypatch.setenv("FACE_DANCER_DISCORD_CHANNEL_ID", "42")
    cfg = RunnerConfig.from_env()
    assert cfg.timeout == 300.0
    assert cfg.bundle_path.name == "tumbler.json"
    assert cfg.bundle_path.exists()


def test_from_env_missing_token(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("FACE_DANCER_DISCORD_CHANNEL_ID", "42")
    with pytest.raises(RuntimeError, match="FACE_DANCER_DISCORD_TOKEN"):
        RunnerConfig.from_env()


def test_from_env_missing_channel_id(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("FACE_DANCER_DISCORD_TOKEN", "tok")
    with pytest.raises(RuntimeError, match="FACE_DANCER_DISCORD_CHANNEL_ID"):
        RunnerConfig.from_env()


def test_from_env_non_integer_channel_id(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("FACE_DANCER_DISCORD_TOKEN", "tok")
    monkeypatch.setenv("FACE_DANCER_DISCORD_CHANNEL_ID", "notanint")
    with pytest.raises(RuntimeError, match="FACE_DANCER_DISCORD_CHANNEL_ID"):
        RunnerConfig.from_env()


def test_package_exports_runner_symbols_without_discord():
    # Importing the package must not require discord.py (CI omits the [discord] extra).
    import face_dancer.hosts.discord as discord_pkg

    assert hasattr(discord_pkg, "RunnerConfig")
    assert hasattr(discord_pkg, "main")
