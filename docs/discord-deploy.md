# Deploying the face-dancer Discord bot

Phase 1 is **model-free**: the bot only acts when it is @mentioned AND the message contains a
single ` ```facedancer ` block holding a valid protocol message. Natural-language prose is
ignored (the phase-2 parser is unbuilt). The character is **Tumbler**, loaded read-only from
`examples/tumbler.json`; restarting the service resets state to hp 20.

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

> A `bot.env` at the repo root also works (it is git-ignored), but `~/.config/face-dancer/bot.env`
> is what the systemd unit's `EnvironmentFile=` points at.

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

In the target channel, @mention the bot and send a `propose_delta`.

> **The mention must be a real Discord mention of the bot account, not the literal text
> `@Tumbler`.** "Tumbler" is the character bundle; the bot's Discord account has whatever
> username you gave the application, which is usually *not* "Tumbler". Type `@`, pick the bot
> from the autocomplete popup (so it becomes a blue pill), and send. If the raw message text
> still reads `@Tumbler` instead of a `<@id>` mention, `message.mentions` is empty, the gate
> never fires, and the bot stays silent with no error.

The first block needs a `correlation_id` to validate, but the host mints its own and overrides
it, so any UUID (e.g. all-zeros) works:

````
@Tumbler
```facedancer
{"type": "propose_delta", "correlation_id": "00000000-0000-0000-0000-000000000000", "delta": {"op": "reduce", "tags": ["fire"], "payload": {"target": "hp", "amount": 10}}}
```
````

Expected reply (the `<uuid>` is the real, minted delta id):

```
Tumbler contests: fire lets me dive for cover, grant a save (calls for a saving throw).
[delta_id: <uuid>]
```

Copy that `<uuid>` into the next two messages as `correlation_id`. Request the save:

````
@Tumbler
```facedancer
{"type": "request_roll", "correlation_id": "<uuid>", "kind": "dexterity_save", "dc": 15}
```
````

Expected: `Tumbler rolls <total> (natural <n> + 3). [delta_id: <uuid>]`. If the total meets the DC
the save passes; apply the (halved) damage with the same id:

````
@Tumbler
```facedancer
{"type": "apply_delta", "correlation_id": "<uuid>", "delta": {"op": "reduce", "tags": ["fire"], "payload": {"target": "hp", "amount": 5}}}
```
````

Expected: the bot confirms the applied change and the exchange closes; Tumbler's hp is now 15
(20 − 5). A restart resets it to 20.

> Follow-ups (`request_roll`, `apply_delta`) correlate by `correlation_id`, so they do not need
> the @mention — but including it is harmless. If a block is rejected, the bot replies with the
> validation error; fix the JSON to match and resend. Send one block per message (two blocks in
> one message are rejected as ambiguous).

## Operating

- Restart: `systemctl --user restart face-dancer.service`
- Stop: `systemctl --user stop face-dancer.service`
- Logs: `journalctl --user -u face-dancer -f`
