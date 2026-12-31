# agent-tallybar

<p align="center">
  <img src="docs/tallybar.gif" alt="A BUSY Bar showing BUSY, then INPUT, then READY" width="768">
</p>

A tally light for Claude Code on a [BUSY Bar](https://busy.app): see from across the room whether
Claude is working, finished, or waiting for an answer. It can also show a
[second account](#two-accounts) beside the first, such as the Claude Code on your work machine.

It was built for Claude Code, which is the only agent it supports today. It can be adapted for others
([how](#other-agents)), and pull requests are welcome.

| Block | Meaning | Motion |
|---|---|---|
| Blue `INPUT` | A permission prompt, question, plan approval or MCP form is open | Rings run out from the middle; the top light blinks blue |
| Orange `BUSY` | Working | A glint crosses the block |
| Green `READY` | Finished | A 3 s burst, then a slow pulse; the top light blinks green |
| Gray `IDLE` | No session | Still |

When one account has several sessions, `READY` outranks `INPUT`, which outranks `BUSY`, and the burst
plays each time one of them finishes. The top light still blinks blue for a new prompt. With two or more
sessions, a row of dashes at the bottom of the block shows each one's state.
It is display only: nothing on the Bar can approve or answer anything.

## How it works

```
Claude Code hooks (hook.py)  -->  service (server.py)  <--  app on the Bar (app/)
```

The hooks report events to a small service. The app on the Bar asks the service once a second what to
draw, sending your display settings with the question. The service never connects to the Bar, so when the app is not running nothing happens.

## Requirements

- A BUSY Bar on your Wi-Fi (developed on firmware 1.6.2).
- A machine that stays on, reachable by the Bar and by every machine running Claude Code, with Docker
  Compose or Python 3.
- On each machine running Claude Code: Python 3.
- To install the app: a machine with `python3`, `curl` and `tar` that can reach the Bar.

## Installation

Clone the repository to `~/src/agent-tallybar` on each machine that needs it (or change the paths below).

### 1. The service

On the machine that stays on:

```sh
cp .env.example .env && chmod 600 .env    # set TOKEN
docker compose up -d
```

Without Docker: `TOKEN=... python3 server.py`.

### 2. Each machine running Claude Code

```sh
mkdir -p ~/.config/agent-tallybar
cp client.example.json ~/.config/agent-tallybar/config.json
chmod 600 ~/.config/agent-tallybar/config.json    # set url and token
```

Then merge the `hooks` in [`hooks.example.json`](hooks.example.json) into `~/.claude/settings.json`,
keeping any hooks you already have. Restart open Claude Code sessions.

### 3. The Bar app

With the Bar connected by USB:

```sh
./build.sh
```

To install over Wi-Fi, run `./build.sh <bar-address>`; the script does not send a Bar API password.

Then open the Bar's web interface, go to **Apps**, and set the service URL and token
for **Tallybar**. Choose Tallybar on the Bar and press **Start**. Press Back to leave it.

## Two accounts

Optional. To show two Claude Code setups side by side:

1. In the app's settings, give the main block an account name, and the second block another.
2. On each machine, set `account` to its block's name in `~/.config/agent-tallybar/config.json`.

Without a second account there is one full-width block that shows every session, and names do not matter.

## Configuration

### The display: Tallybar's settings on the Bar

Edit them in the Bar's web interface (some can also be changed on the device, under **Setup**). The app
reads them when it starts, so restart it after a change.

| Setting | Default | Meaning |
|---|---|---|
| Server: Service URL, Token | empty | Where the service is, as the Bar reaches it, and its `TOKEN` |
| Main block: Icon | house | The icon on the block |
| Second block: Account | empty | A second account; leave empty for one full-width block ([two accounts](#two-accounts)) |
| Main block: Account | `home` | Only used with two blocks |
| Second block: Icon | briefcase | Only used with two blocks |
| Custom icon | empty | With icon set to Custom: 8 rows of up to 9 `.` and `#`, separated by `/` |
| Words | `INPUT` `BUSY` `READY` `IDLE` | Up to 5 characters each |
| Finished burst, Blink top light | on | Turn either alert off |
| Input light, Finished light | blue, green | Color of the top light (not of the blocks) |
| Forget BUSY after (hours) | `8` | Drop a working session that has been silent this long |
| Forget READY, INPUT (hours) | `168` | The same for one waiting on you, if its machine can confirm it is running |
| No server after (s) | `10` | How long to show the last screen before `no server` |

### Service: environment (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `TOKEN` | required | Shared secret |
| `BIND_ADDRESS`, `PORT` | `0.0.0.0`, `8100` | Where Docker Compose publishes the service |
| `LISTEN_PORT` | `8100` | Used when running `server.py` directly |

The service keeps sessions in memory, so after a restart each block reads `IDLE` until its next event.

### Hooks: `~/.config/agent-tallybar/config.json`

| Key | Meaning |
|---|---|
| `url` | The service |
| `token` | Same as `TOKEN` |
| `account` | Optional, for [two accounts](#two-accounts): this machine's block. An argument to `hook.py` overrides it |
| `bar` | Optional: the Bar's address for `build.sh` (default `10.0.4.20`, USB) |

## Security and privacy

- A hook sends only the account name, event name, session ID, notification type, a hash of the tool
  call, a hash identifying the machine, and the IDs of the sessions running there. Prompts, commands, file contents and output stay on the machine.
- The service speaks plain HTTP. Run it on a network you trust, and do not expose it to the internet.
- The token is stored in the app's settings on the Bar. Anyone who can use the Bar's API can likely read
  it, so set a password for the Bar's Wi-Fi API.

## Troubleshooting

- **A block stays `IDLE`:** check that the hooks' `account` matches a block's Account in the
  app settings, and restart sessions opened before the hooks were added.
- **The Bar says `needs setup`:** the service URL or token is empty.
- **The Bar says `no server`:** the app has not reached the service URL for 10 seconds. It shows `connecting...` until then.
- **Hooks seem to do nothing:** they never report errors, so that Claude Code is not disturbed. Test with
  `echo '{"hook_event_name":"Stop","session_id":"test"}' | python3 hook.py`, and watch that account's block turn green.
- **Nothing on the screen during a BUSY session:** the Bar's own timer covers apps.

## Known limits

- A session that crashes is dropped at the next event from the same machine. This relies on Claude
  Code's internal `~/.claude/sessions/` files, and works on Linux and macOS. Otherwise sessions just
  expire by age.
- After you approve something, the block stays blue until that tool finishes. After you deny it, it can
  stay blue until the turn ends.
- A question written as ordinary text at the end of a reply shows as `READY`.

## Other agents

Only Claude Code is supported for now. The app on the Bar and the drawing code do not care which agent
is running. These parts do:

- `hook.py` reads Claude Code's hook input and finds which sessions are still running. Its comments
  list the cases an adapter has to handle.
- `Board.event` in `server.py` turns Claude Code's event names into the states.
- `hooks.example.json` and the install steps configure Claude Code.

An adapter for another agent that can run a command on similar events would be a welcome contribution.

## Development

```sh
python3 test_server.py
```

`anims.py` draws the animations; `build.sh` runs it.

## License

[MIT](LICENSE). Not affiliated with Anthropic or the makers of the BUSY Bar.

The device picture in `docs/tallybar.gif` is BUSY Bar artwork from the device's web interface. It belongs
to its makers and is not covered by the MIT license.
