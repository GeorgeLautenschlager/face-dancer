# Discord Live Runner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:local-subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the entrypoint, config, character file, and systemd supervision needed to run the existing Discord host as a real, persistent bot — validated end-to-end with structured protocol blocks.

**Architecture:** A `RunnerConfig` reads connection settings from the environment. A `FaceDancerClient(discord.Client)` (isolated in `app.py`, imported lazily so the package stays importable without discord.py) wires the existing `DiscordTransport` + `DiscordHost` in `setup_hook`, once the bot's own id is known via `application_info()`. The Tumbler test character is committed as a read-only JSON bundle. A systemd `--user` unit supervises the process.

**Tech Stack:** Python 3.12 (pyenv), discord.py 2.x (`[discord]` extra), pydantic, pytest, systemd `--user`.

---

## Context for the implementer

- The Discord host machinery already exists and is **not changed** by this plan: `src/face_dancer/hosts/discord/{client.py,host.py,session.py,exchange.py,router.py,ingest.py,renderer.py,waiters.py,transport.py}`.
- `DiscordHost.__init__` signature (do not change):
  ```python
  DiscordHost(*, transport, bundle, gateway, store, character_id, timeout, rng=None)
  ```
- `ExchangeStore.__init__` **requires** `ttl_seconds` (keyword): `ExchangeStore(ttl_seconds=...)`.
- `NullModelGateway()` takes an optional `response` arg; call it with none.
- `DiscordTransport(client, channel_id, bot_user_id)` — positional; `channel_id` and `bot_user_id` are `int`.
- The host's `character_id` is the **mention key**: in real Discord, mentions are `str(user.id)`, so `character_id = str(bot_id)`. `bot_user_id` (transport) is the same id as an `int`.
- `Bundle.load(path: Path) -> Bundle` and `Bundle.deserialize(raw: str) -> Bundle` already exist.
- **Import discipline:** the package `__init__.py` and `run.py` must import cleanly WITHOUT discord.py installed (CI installs only the `[dev]` extra). Only `app.py` imports `discord`, and it is imported lazily inside `main()`. Never import `app.py` from `__init__.py`.
- Canonical checks for this repo (from project memory):
  - Types: `python -m mypy` (configured to `files = ["src"]` — do NOT pass `tests`).
  - Lint/format: `ruff check src tests` and `ruff format --check src tests`.
  - Tests: `python -m pytest` (use the pyenv 3.12 interpreter).

---

## File Structure

- **Create** `examples/tumbler.json` — the read-only Tumbler character bundle.
- **Create** `src/face_dancer/hosts/discord/run.py` — `RunnerConfig` (+ `from_env`) and `main()`. Discord-free at import time.
- **Create** `src/face_dancer/hosts/discord/app.py` — `FaceDancerClient(discord.Client)`. Imports discord at top; only loaded at runtime.
- **Create** `src/face_dancer/hosts/discord/__main__.py` — `python -m face_dancer.hosts.discord` entrypoint.
- **Create** `tests/test_hosts/test_discord_run.py` — CI-safe unit tests for `RunnerConfig.from_env` and the discord-free package import.
- **Create** `deploy/face-dancer.service` — systemd `--user` unit template.
- **Create** `docs/discord-deploy.md` — operator runbook (bot creation, invite, bring-up, smoke test).
- **Modify** `src/face_dancer/hosts/discord/__init__.py` — export `RunnerConfig` and `main` only.

---

## Task 1: The Tumbler character bundle

**Files:**
- Create: `examples/tumbler.json`
- Test: `tests/test_hosts/test_discord_run.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_hosts/test_discord_run.py` with:

```python
from pathlib import Path

from face_dancer.bundle import Bundle

_EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def test_tumbler_bundle_loads_and_has_expected_state():
    bundle = Bundle.load(_EXAMPLES / "tumbler.json")
    assert bundle.name == "Tumbler"
    assert bundle.state.hp == 20
    assert bundle.state.resources["potion"] == 3
    assert bundle.sheet.modifiers["dexterity_save"] == 3
    assert len(bundle.rider.clauses) == 1
    assert "fire" in bundle.rider.clauses[0].trigger.tags
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_hosts/test_discord_run.py::test_tumbler_bundle_loads_and_has_expected_state -v`
Expected: FAIL — file `examples/tumbler.json` does not exist (`BundleError`/`FileNotFoundError`).

- [ ] **Step 3: Create the bundle file**

Create `examples/tumbler.json` with exactly this content (verified to round-trip through `Bundle.deserialize`):

```json
{
  "character_id": "00000000-0000-0000-0000-0000000000aa",
  "name": "Tumbler",
  "bundle_version": 1,
  "sheet": {
    "stats": {},
    "modifiers": {
      "dexterity_save": 3
    }
  },
  "state": {
    "hp": 20,
    "conditions": [],
    "resources": {
      "potion": 3
    },
    "position": null
  },
  "rider": {
    "clauses": [
      {
        "claim": "fire lets me dive for cover, grant a save",
        "trigger": {
          "tags": [
            "fire"
          ],
          "op": null
        },
        "kind": "mechanical",
        "source": "seed",
        "effect": {
          "op": "grant_save",
          "payload": {
            "kind": "dexterity_save"
          }
        },
        "order": null
      }
    ]
  }
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_hosts/test_discord_run.py::test_tumbler_bundle_loads_and_has_expected_state -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add examples/tumbler.json tests/test_hosts/test_discord_run.py
git commit -m "feat(discord): commit the read-only Tumbler character bundle"
```

---

## Task 2: `RunnerConfig.from_env`

**Files:**
- Create: `src/face_dancer/hosts/discord/run.py`
- Test: `tests/test_hosts/test_discord_run.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_hosts/test_discord_run.py`:

```python
import pytest

from face_dancer.hosts.discord.run import RunnerConfig

_VARS = [
    "FACE_DANCER_DISCORD_TOKEN",
    "FACE_DANCER_DISCORD_CHANNEL_ID",
    "FACE_DANCER_BUNDLE_PATH",
    "FACE_DANCER_DISCORD_TIMEOUT",
]


def _clear(monkeypatch):
    for name in _VARS:
        monkeypatch.delenv(name, raising=False)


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_hosts/test_discord_run.py -v`
Expected: FAIL — `ModuleNotFoundError: face_dancer.hosts.discord.run`.

- [ ] **Step 3: Implement `run.py`**

Create `src/face_dancer/hosts/discord/run.py`:

```python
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
    from face_dancer.hosts.discord.app import FaceDancerClient

    config = RunnerConfig.from_env()
    FaceDancerClient(config).run(config.token)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_hosts/test_discord_run.py -v`
Expected: PASS (all `from_env` tests plus the Task 1 bundle test).

- [ ] **Step 5: Commit**

```bash
git add src/face_dancer/hosts/discord/run.py tests/test_hosts/test_discord_run.py
git commit -m "feat(discord): RunnerConfig.from_env + main entrypoint shell"
```

---

## Task 3: `FaceDancerClient`, `__main__`, and exports

**Files:**
- Create: `src/face_dancer/hosts/discord/app.py`
- Create: `src/face_dancer/hosts/discord/__main__.py`
- Modify: `src/face_dancer/hosts/discord/__init__.py`
- Test: `tests/test_hosts/test_discord_run.py`

- [ ] **Step 1: Write the failing test (CI-safe package export check)**

Append to `tests/test_hosts/test_discord_run.py`:

```python
def test_package_exports_runner_symbols_without_discord():
    # Importing the package must not require discord.py (CI omits the [discord] extra).
    import face_dancer.hosts.discord as discord_pkg

    assert hasattr(discord_pkg, "RunnerConfig")
    assert hasattr(discord_pkg, "main")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_hosts/test_discord_run.py::test_package_exports_runner_symbols_without_discord -v`
Expected: FAIL — `AttributeError` (`RunnerConfig`/`main` not yet exported from the package).

- [ ] **Step 3: Create `app.py`**

Create `src/face_dancer/hosts/discord/app.py`:

```python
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
```

- [ ] **Step 4: Create `__main__.py`**

Create `src/face_dancer/hosts/discord/__main__.py`:

```python
"""Enable `python -m face_dancer.hosts.discord`."""

from face_dancer.hosts.discord.run import main

if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Add exports to `__init__.py`**

In `src/face_dancer/hosts/discord/__init__.py`, add an import for the runner symbols (do NOT import `app`/`FaceDancerClient` — that would pull in discord.py and break the package import in CI):

```python
from face_dancer.hosts.discord.run import RunnerConfig, main
```

Add `"RunnerConfig"` and `"main"` to the `__all__` list (keep it alphabetically sorted to match the existing style).

- [ ] **Step 6: Run the export test to verify it passes**

Run: `python -m pytest tests/test_hosts/test_discord_run.py -v`
Expected: PASS (all tests in the file).

- [ ] **Step 7: Static checks**

Run: `python -m mypy`
Expected: Success, no issues. (The `# type: ignore[misc]` on the class def silences `disallow_subclassing_any` for `discord.Client`, which mypy treats as `Any` via the existing `discord.*` override.)

Run: `ruff check src tests && ruff format --check src tests`
Expected: clean. If `ruff format --check` reports the new files need formatting, run `ruff format src tests` and re-check.

- [ ] **Step 8: Verify the module entrypoint surfaces config errors (no token)**

Run: `env -u FACE_DANCER_DISCORD_TOKEN -u FACE_DANCER_DISCORD_CHANNEL_ID python -m face_dancer.hosts.discord`
Expected: exits with a traceback ending in `RuntimeError: FACE_DANCER_DISCORD_TOKEN is required`. (This proves `python -m` reaches `main()`. It will NOT attempt to connect because config fails first. If discord.py is not yet installed, this still works because `main()` calls `RunnerConfig.from_env()` before importing `app`.)

- [ ] **Step 9: Commit**

```bash
git add src/face_dancer/hosts/discord/app.py src/face_dancer/hosts/discord/__main__.py src/face_dancer/hosts/discord/__init__.py tests/test_hosts/test_discord_run.py
git commit -m "feat(discord): FaceDancerClient runner wired via setup_hook"
```

---

## Task 4: Deployment artifacts (systemd unit + runbook)

**Files:**
- Create: `deploy/face-dancer.service`
- Create: `docs/discord-deploy.md`

These are static assets; no automated test. Verify by reading them back.

- [ ] **Step 1: Create the systemd unit template**

Create `deploy/face-dancer.service`:

```ini
[Unit]
Description=face-dancer Discord bot (Tumbler)
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/home/aldric/face-dancer
EnvironmentFile=%h/.config/face-dancer/bot.env
# Replace with the absolute path printed by `pyenv which python` (the 3.12 interpreter
# that has face-dancer installed with the [discord] extra):
ExecStart=/REPLACE/WITH/pyenv/python -m face_dancer.hosts.discord
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

- [ ] **Step 2: Create the operator runbook**

Create `docs/discord-deploy.md`:

````markdown
# Deploying the face-dancer Discord bot

Phase 1 is **model-free**: the bot only acts when it is @mentioned AND the message contains a
single ```` ```facedancer ```` block holding a valid protocol message. Natural-language prose is
ignored (the phase-2 parser is unbuilt).

## 1. Create the bot (Discord developer portal)

1. Go to https://discord.com/developers/applications → **New Application**.
2. Open **Bot** → **Reset Token** → copy the token (you will paste it in step 3).
3. Under **Bot → Privileged Gateway Intents**, enable **Message Content Intent**. Without it
   `message.content` arrives empty and no block is ever read.
4. Under **OAuth2 → URL Generator**: scope **bot**; bot permissions **View Channels**,
   **Send Messages**, **Read Message History**. Copy the generated invite URL.
5. Send the invite URL to the server owner (Conrad) to add the bot to the server.

## 2. Find the channel id

Enable **User Settings → Advanced → Developer Mode**, then right-click the target channel →
**Copy Channel ID**.

## 3. Write the secret file

Create `~/.config/face-dancer/bot.env` (this file is NOT in the repo):

```
FACE_DANCER_DISCORD_TOKEN=paste-the-bot-token
FACE_DANCER_DISCORD_CHANNEL_ID=paste-the-channel-id
```

Lock it down:

```bash
mkdir -p ~/.config/face-dancer
chmod 600 ~/.config/face-dancer/bot.env
```

## 4. Install the discord extra

Into the pyenv 3.12 interpreter the repo uses:

```bash
cd ~/face-dancer
pip install -e ".[discord]"
python -c "import discord; print(discord.__version__)"
```

## 5. Install and start the service

```bash
# Resolve the interpreter path and patch it into the unit:
pyenv which python    # copy this absolute path

mkdir -p ~/.config/systemd/user
cp deploy/face-dancer.service ~/.config/systemd/user/face-dancer.service
# Edit ExecStart in ~/.config/systemd/user/face-dancer.service to use that python path.

loginctl enable-linger "$USER"          # run without an active login; start at boot
systemctl --user daemon-reload
systemctl --user enable --now face-dancer.service
systemctl --user status face-dancer.service
journalctl --user -u face-dancer -f     # watch logs; expect a discord.py "logged in" line
```

## 6. Live smoke test

In the target channel, send (replace `@Tumbler` with the bot's actual mention):

````
@Tumbler
```facedancer
{"type": "propose_delta", "delta": {"op": "reduce", "tags": ["fire"], "payload": {"target": "hp", "amount": 5}}}
```
````

Expected: the bot replies with the rendered contest and a trailing `[delta_id: <uuid>]`.

Copy that `<uuid>` into the next two messages as `correlation_id`:

````
@Tumbler
```facedancer
{"type": "request_roll", "correlation_id": "<uuid>", "kind": "dexterity_save", "dc": 13}
```
````

Then:

````
@Tumbler
```facedancer
{"type": "apply_delta", "correlation_id": "<uuid>", "delta": {"op": "reduce", "tags": ["fire"], "payload": {"target": "hp", "amount": 5}}}
```
````

Expected: the bot posts the roll result and confirms the applied state change. State is in-memory
and read-only — restarting the service resets Tumbler to hp 20.

> The exact JSON field names above mirror the protocol messages used in the host tests
> (`tests/test_hosts/test_discord_host.py`). If a block is rejected, the bot replies with the
> validation error; adjust the JSON to match and resend.

## Operating

- Restart: `systemctl --user restart face-dancer.service`
- Stop: `systemctl --user stop face-dancer.service`
- Logs: `journalctl --user -u face-dancer -f`
````

- [ ] **Step 3: Commit**

```bash
git add deploy/face-dancer.service docs/discord-deploy.md
git commit -m "docs(discord): systemd unit template and deployment runbook"
```

---

## Task 5: Full verification sweep

**Files:** none (verification only).

- [ ] **Step 1: Run the whole test suite**

Run: `python -m pytest`
Expected: all tests pass (uses the pyenv 3.12 interpreter — confirm with `python -V` → 3.12.x).

- [ ] **Step 2: Type check**

Run: `python -m mypy`
Expected: Success: no issues found.

- [ ] **Step 3: Lint and format check**

Run: `ruff check src tests && ruff format --check src tests`
Expected: clean.

- [ ] **Step 4: Confirm the package imports without discord (import discipline)**

Run: `python -c "import face_dancer.hosts.discord as d; print(d.RunnerConfig, d.main)"`
Expected: prints the class and function without importing discord.py.

- [ ] **Step 5: Commit (only if any fixups were needed)**

```bash
git add -A
git commit -m "chore(discord): verification fixups for the live runner"
```

If no changes were needed, skip this commit.

---

## Live deployment (operator — run by George, not automated)

After the code lands, perform `docs/discord-deploy.md` steps 1–6: create/configure the bot, write
`bot.env`, `pip install -e ".[discord]"`, install + enable the systemd unit, and run the live
smoke test in the channel. This is the acceptance check for the whole milestone.

---

## Self-Review Notes

- **Spec coverage:** §4.1 run.py → Task 2 + Task 3 (main lazily imports app). §4.2 `__main__.py` → Task 3. §4.3 tumbler.json → Task 1. §5.1 bot.env → runbook Task 4. §5.2 systemd unit → Task 4. §5.3 bring-up → runbook Task 4. §6 runbook → Task 4. §7.1 from_env unit tests → Task 2. §7.2 live smoke → runbook Task 4 + Live deployment. §7.3 static checks → Task 3 + Task 5. §8 layout → all tasks. §9/§10 acceptance → Task 5 + Live deployment.
- **Refinement vs spec:** spec exported `FaceDancerClient` from `__init__`; the plan does NOT (it would pull discord.py into the package import and break CI). `app.py` was added to isolate the discord dependency, and `ExchangeStore` is constructed with `ttl_seconds=timeout` (the spec's `ExchangeStore()` omitted the required arg). These are corrections, documented here.
- **Placeholder scan:** none — every code/JSON/ini block is complete; portal placeholders (`paste-...`, `/REPLACE/...`) are operator inputs by design.
- **Type consistency:** `RunnerConfig` fields (`token`, `channel_id`, `bundle_path`, `timeout`) are used identically in `app.py`. `DiscordHost`/`ExchangeStore`/`NullModelGateway`/`DiscordTransport` calls match their real signatures verified against source.
