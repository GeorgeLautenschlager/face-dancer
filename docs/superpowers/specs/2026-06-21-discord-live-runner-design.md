# Discord live runner — getting the bot connected and persistent

**Date:** 2026-06-21
**Status:** approved (brainstorming)
**Goal:** Prove the live Discord wire end-to-end — a real bot, connected to a real server,
running persistently — validated with structured protocol blocks.

## 1. Purpose

Every building block for a live Discord connection already exists: `DiscordTransport`
(`hosts/discord/client.py`) wraps a real `discord.Client`, wires `on_message`, scopes to one
channel, and ignores the bot's own messages; `DiscordHost` orchestrates the full reactive
round-trip (propose → contest → roll → apply → state-updated). What is missing is the glue to
*run* it: an entrypoint (nothing calls `client.run`), configuration loading, and process
supervision.

This spec adds exactly that glue. No changes to the host, transport, session, store, classifier,
ingest, or renderer.

### Scope reality (phase 1 is model-free)

The bot only reacts when it is **@mentioned** AND the message contains a single fenced
` ```facedancer ` block carrying a valid protocol message (e.g. `propose_delta`). There is no
prose parser yet (#57/#58). A human typing natural language is ignored. The goal of this
milestone is therefore a real deployment proven with hand-written structured blocks — not
natural-language play.

## 2. Decisions (from brainstorming)

- **Session goal:** prove the live wire end-to-end (a real deployment milestone).
- **Wiring strategy:** Approach A — a `discord.Client` subclass whose `setup_hook` wires the
  transport and host once the bot's identity is known.
- **Supervision:** a systemd `--user` service (auto-restart, starts at boot via linger).
- **Character:** the existing "Tumbler" test character, serialized to `examples/tumbler.json`,
  loaded **read-only** (restart resets state; save-back is out of scope).

## 3. Why `setup_hook` + `application_info()`

The bot's own Discord user id is needed twice: as `bot_user_id` (the transport filters out the
bot's own messages) and as `character_id` (the host's "am I addressed?" mention key, which in
real Discord is `str(user.id)`). That id is not known until after login.

`setup_hook` is the correct discord.py lifecycle hook: it runs once, after login, before the
gateway READY — and unlike `on_ready` it does not re-fire on reconnect, so wiring cannot
double-register (`DiscordTransport.subscribe` and `DiscordHost.start` both raise if called
twice). `self.user` is not reliably populated in `setup_hook`, so the bot id is obtained via
`await self.application_info()` (`app.id` equals the bot's user id) — a clean post-login HTTP
fetch.

`transport.send()` reads the channel from the client cache, which is not populated until READY;
this is fine because `send()` only runs during a live exchange (well after READY). Registering
`on_message` and subscribing the handler in `setup_hook` is safe.

`client.run(token)` owns the event loop, signal handling, and default logging — exactly what a
`Type=simple` systemd service expects.

## 4. Modules

### 4.1 `src/face_dancer/hosts/discord/run.py`

```python
@dataclass(frozen=True)
class RunnerConfig:
    token: str
    channel_id: int
    bundle_path: Path
    timeout: float

    @classmethod
    def from_env(cls) -> "RunnerConfig": ...
```

`from_env` reads:

| env var | required | default |
| --- | --- | --- |
| `FACE_DANCER_DISCORD_TOKEN` | yes | — |
| `FACE_DANCER_DISCORD_CHANNEL_ID` | yes (int) | — |
| `FACE_DANCER_BUNDLE_PATH` | no | `<repo>/examples/tumbler.json` |
| `FACE_DANCER_DISCORD_TIMEOUT` | no | `300.0` |

A missing or unparseable required var raises a clear `RuntimeError` naming the variable. The
default bundle path is resolved relative to the repo root (the package can locate it via its own
`__file__`, or the runner resolves against `WorkingDirectory`; the plan picks one and makes it
explicit).

```python
class FaceDancerClient(discord.Client):
    def __init__(self, config: RunnerConfig) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self._config = config
        self._bundle = Bundle.load(config.bundle_path)

    async def setup_hook(self) -> None:
        app = await self.application_info()
        bot_id = app.id
        transport = DiscordTransport(self, self._config.channel_id, bot_id)
        host = DiscordHost(
            transport=transport,
            bundle=self._bundle,
            gateway=NullModelGateway(),
            store=ExchangeStore(),
            character_id=str(bot_id),
            timeout=self._config.timeout,
        )
        host.start()


def main() -> None:
    config = RunnerConfig.from_env()
    FaceDancerClient(config).run(config.token)
```

The host is held on the client only as long as the process lives; nothing else references it.
`NullModelGateway` enforces the model-free write path.

### 4.2 `src/face_dancer/hosts/discord/__main__.py`

```python
from face_dancer.hosts.discord.run import main

main()
```

Enables `python -m face_dancer.hosts.discord`.

### 4.3 `examples/tumbler.json`

The Tumbler test character serialized via `Bundle.serialize()`:

- `name`: `"Tumbler"`
- `sheet.modifiers`: `{"dexterity_save": 3}`
- `state`: `{hp: 20, resources: {"potion": 3}}`
- `rider`: one clause — claim "fire lets me dive for cover, grant a save", trigger tags
  `{"fire"}`, kind `mechanical`, source `seed`, effect `GRANT_SAVE` payload
  `{"kind": "dexterity_save"}`.

Generated by running the `Bundle(...)` constructor and writing `serialize()` output, so the file
is guaranteed schema-valid and round-trips through `Bundle.load`.

## 5. Deployment artifacts

### 5.1 Secret file — `~/.config/face-dancer/bot.env` (mode 0600, NOT in repo)

```
FACE_DANCER_DISCORD_TOKEN=...
FACE_DANCER_DISCORD_CHANNEL_ID=...
```

### 5.2 systemd unit — `~/.config/systemd/user/face-dancer.service`

```ini
[Unit]
Description=face-dancer Discord bot (Tumbler)
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/home/aldric/face-dancer
EnvironmentFile=%h/.config/face-dancer/bot.env
ExecStart=<pyenv-3.12-python> -m face_dancer.hosts.discord
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

The `ExecStart` interpreter is the pyenv-3.12 python that has `face-dancer` installed with the
`[discord]` extra (resolved during implementation via `pyenv which python`). A unit template is
committed to the repo (e.g. `deploy/face-dancer.service`) with the interpreter path as a
placeholder; the operator copies it into `~/.config/systemd/user/` and fills in the path.

### 5.3 Bring-up sequence

1. `pip install -e ".[discord]"` into the pyenv-3.12 interpreter; confirm `import discord`.
2. Resolve the interpreter path; write it into the unit's `ExecStart`.
3. `loginctl enable-linger aldric` (run without an active login; start at boot).
4. `systemctl --user daemon-reload && systemctl --user enable --now face-dancer.service`.
5. `journalctl --user -u face-dancer -f` to watch logs.

## 6. Operator runbook — `docs/discord-deploy.md`

The portal steps only a human can perform:

1. Create an application + Bot at discord.com/developers/applications; copy the **token** into
   `bot.env`.
2. Enable the **Message Content Intent** (Bot → Privileged Gateway Intents). Without it
   `message.content` arrives empty and no block is ever ingested.
3. OAuth2 → URL Generator: scope `bot`; permissions View Channels, Send Messages, Read Message
   History. Generate the invite URL.
4. Send the invite URL to Conrad (server owner) to add the bot to his server.
5. Enable Developer Mode; right-click the target channel → Copy ID → into `bot.env`.
6. Start the service (§5.3), then smoke-test (§7.2).

## 7. Testing & verification

### 7.1 CI-safe unit test — `tests/test_hosts/test_discord_run.py`

`RunnerConfig.from_env` only (pure, no network):

- all vars set → parsed config with correct types.
- defaults applied when optional vars absent.
- missing `FACE_DANCER_DISCORD_TOKEN` → `RuntimeError` naming the var.
- missing / non-integer `FACE_DANCER_DISCORD_CHANNEL_ID` → `RuntimeError` naming the var.

The wiring (`FaceDancerClient`, `main`) is integration-only — it needs a real token and gateway —
and is **not** exercised in CI, consistent with `client.py` already being out of CI.

### 7.2 Live smoke test (manual, after deploy)

In the target channel, @mention the bot with a `propose_delta` block, then drive the round-trip
with the minted `delta_id`:

````
@Tumbler
```facedancer
{ "type": "propose_delta", ... fire damage ... }
```
````

Expect a rendered contest reply carrying `[delta_id: <uuid>]`. Reply with a `request_roll` and
then an `apply_delta`, each echoing that `delta_id` as `correlation_id`. The bot posts the roll
result and confirms the applied state change. A copy-pasteable block sequence is included in
`docs/discord-deploy.md`.

### 7.3 Static checks

`python -m mypy` (src-only) and `ruff check`/`ruff format --check` over `src tests` clean. The
`discord.*` mypy ignore-missing-imports override already exists in `pyproject.toml`.

## 8. Layout

- Create: `src/face_dancer/hosts/discord/run.py`, `src/face_dancer/hosts/discord/__main__.py`,
  `examples/tumbler.json`, `deploy/face-dancer.service`, `docs/discord-deploy.md`,
  `tests/test_hosts/test_discord_run.py`.
- Modify: `src/face_dancer/hosts/discord/__init__.py` — export `RunnerConfig`, `FaceDancerClient`,
  `main`.
- No changes to host/transport/session/store/router/ingest/renderer.

## 9. Out of scope

- Prose parsing and the confidence dial (#57/#58).
- State save-back / persistence of the bundle across restarts (read-only Tumbler).
- Persistence of in-flight exchanges across restarts (#59).
- Multi-channel and multi-character hosting.
- Any change to the resolution spine or the model-free discipline.

## 10. Acceptance

- `python -m face_dancer.hosts.discord` boots, connects to the configured channel, and (with the
  Message Content Intent enabled) the §7.2 smoke test completes a full propose → contest → roll →
  apply → state-updated round-trip driven by structured blocks.
- The service runs under systemd `--user`, restarts on failure, and survives logout/reboot
  (linger enabled).
- `RunnerConfig.from_env` unit tests pass; `mypy` and `ruff` are clean.
