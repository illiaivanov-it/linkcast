# LinkCast

LinkCast replaces hardware screen-sharing dongles in classrooms with a network
service. The instructor runs a small agent on their own Windows machine. The
classroom display opens a web page served by that agent, types a short code,
and shows the instructor's screen as a motion JPEG (MJPEG) stream. Everything
stays on the campus LAN: no cloud, no accounts, no extra hardware.

**Status:** in development, Fall 2026

**Client:** Seward County Community College, IT department

**Context:** senior capstone project, INF490, Fort Hays State University

See `docs/known-limitations.md` for what it does not do.

## Requirements

- Host: Windows 10/11, Python 3.13 or newer
- Python packages: `mss` (screen capture) and `Pillow` (JPEG encoding). The web
  server is the Python standard library. Nothing else.
- Display: any browser that can show an `<img>` tag. The viewer is plain HTML,
  CSS and ES5 JavaScript with no build step.

## Setup

From this folder (`linkcast`):

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

For development (tests, linting, exe build) also run
`python -m pip install -r requirements-dev.txt`.

`py -3.13` picks Python 3.13 even when another version is the default
`python`. Create the environment once. Running `venv` again over an existing
`.venv` with a different Python version breaks the installed packages (for
example `cannot import name '_imaging' from 'PIL'`). To start over, use
`py -3.13 -m venv --clear .venv` and install the requirements again. If the
`.venv` folder is moved, recreate it the same way: the `pip.exe` and similar
launchers inside it keep the old path.

## Run

```powershell
python -m host
```

This opens the LinkCast window and starts sharing at once. The window shows,
in large type, the address to open on the display and the session code (with
spaces, to be read aloud), how long the code still works for new displays, and
how many displays are connected. To open the window without a console behind
it, run `.venv\Scripts\pythonw LinkCast.pyw` instead.

- **Stop / Start.** Stop asks for confirmation, then stops sharing: connected
  displays go back to the code screen. Start begins a new run with a **new
  code**; old displays need the new code.
- **Minimise.** The window goes to the taskbar and sharing continues.
- **Close (X).** Stops the agent completely and frees the port. No process is
  left running.

### Packaged exe (no Python needed)

`LinkCast.exe` is a single file that contains Python, the agent and the viewer
page. Copy it anywhere, for example to a USB stick, and double-click it. The
same window opens; there is no console window. It writes nothing next to
itself: the log goes to `%LOCALAPPDATA%\LinkCast\logs\` on the machine it runs
on. Settings are built in, so changing `host/config.py` means building the exe
again. `--console` is ignored by the exe (it has no console); use the source
run for console mode.

The first start takes a few seconds longer than later ones, because the exe
unpacks itself to a temporary folder.

To build it (development machine, virtual environment with
`requirements-dev.txt` installed):

```powershell
powershell -ExecutionPolicy Bypass -File build-exe.ps1
```

The result is `dist\LinkCast.exe` (about 17 MB). The build is described in
`LinkCast.spec`. `build\` and `dist\` are not committed.

### Console mode

```powershell
python -m host --console
```

The same agent without a window, as in Milestone 1. It prints the address to
open on the display and the session code, written to be read aloud:

```
  1. On the classroom display, open this address in the browser:
         http://192.168.0.2:8080
  2. When asked, enter this code:
         5 3 8 1 1 1
```

Press Ctrl+C to stop. The port is released.

Optional, in both modes: `python -m host --code-ttl 60` sets how many seconds the code can be
used to connect (a positive whole number). Without it the default from
`host/config.py` is used (3600). Handy for testing expiry quickly.

**Firewall:** the host needs an allowed inbound port (8080 by default). In
classrooms IT sets this with a single rule; on first run Windows shows a dialog
that someone has to allow manually. LinkCast never changes firewall rules and
never asks for administrator rights. Allow the **port** (TCP 8080), not the
program file: a rule tied to the program's path stops matching when the path
changes, for example when LinkCast runs from a USB stick that gets a different
drive letter in another port.

If the machine has several network adapters (VPN, virtual switches) and the
printed address is not the classroom one, use the right address by hand. If no
LAN is found the banner says so and prints 127.0.0.1.

## Tuning

Everything adjustable is in one file: `host/config.py`.

| Setting | Default | Meaning |
|---|---|---|
| `PORT` | 8080 | TCP port |
| `FPS` | 12 | PRELIMINARY: frames per second (about 16 Mbit/s per viewer at 1080p, see `docs/test-results.md`) |
| `SCALE_TARGET_HEIGHT` | 1080 | Screen is scaled down to this height (0 = full size) |
| `JPEG_QUALITY` | 80 | 1 to 95. Lower if the stream stutters |
| `CODE_LENGTH` | 6 | Digits in the session code |
| `CODE_LIFETIME_SECONDS` | 3600 | How long the code works as an entry pass (override at launch with `--code-ttl SECONDS`) |
| `VIEWER_STALL_MIN_LOADS` | 10 | PRELIMINARY: load events needed before the viewer trusts frame-stall detection |
| `VIEWER_STALL_TIMEOUT_MS` | 6000 | PRELIMINARY: silence (ms) after which a stalled stream is reconnected |
| `ATTEMPT_LIMIT` | 5 | Wrong codes from one address within `ATTEMPT_WINDOW_SECONDS` before that address is locked out |
| `ATTEMPT_WINDOW_SECONDS` | 60 | Window for counting wrong codes |
| `ATTEMPT_LOCKOUT_SECONDS` | 60 | How long a locked-out address gets HTTP 429 |
| `SESSION_END_GRACE_SECONDS` | 60 | A display that reconnects within this time continues the same session in the log |
| `LOG_MAX_BYTES`, `LOG_BACKUP_COUNT` | 1,000,000, 3 | Log file size before rotation, and how many old files are kept |

The two `VIEWER_STALL_*` values are guesses to be confirmed in the classroom test
on the real TV browser (see `docs/known-limitations.md`).

Edit, save, restart the agent.

## Design decision: two credentials, two jobs

LinkCast deliberately uses two credentials.

- **The code is the entry pass.** It is short (6 digits) so it can be read aloud
  and typed on a TV remote, and it has a lifetime (default one hour). It is
  accepted in exactly one place: `GET /check?code=...`. If the code is valid and
  not expired, the host replies with a random **token**. A missing, wrong or
  expired code gets a 403 and no token.
- **The token is the continuation credential.** Each display gets its own. The
  viewer keeps it only in a JavaScript variable (no cookie, no localStorage, not
  in the address bar) and uses it for `/stream?token=...` and for reconnects
  (`/token-check?token=...` before each retry). The token never expires on its
  own and is not affected by the code expiring. It lives in the agent's memory
  and dies when the agent stops.

Why: a lecture must not be cut off mid-way because a timer ran out, and a
display with no keyboard must heal itself after a network blip even if that blip
happens after the code expired. The code expiry still does its job: a code that
someone saw an hour ago cannot be used to join later.

Consequences:

- A running stream is never cut when the code expires, and automatic
  reconnects keep working after expiry.
- There is no automatic code rotation: one code per agent run.
  Restarting the agent gives a new code and invalidates all tokens; displays
  then show the code prompt with "The host was restarted or stopped. Enter the
  new code."
- Refreshing the viewer page forgets the token, so the code is needed again.
  After expiry that code is rejected as expired.
- `/stream` does not accept a code, only a token.

The request log never prints a full code or token (only the first 2 characters,
see `redact_code` in `host/session.py`).

## Attempt limit

Five wrong codes from one address within 60 seconds lock that address out of
`/check` for 60 seconds. During the lockout every attempt, even the correct
code, gets HTTP 429 and the display shows "Too many wrong codes. Wait N seconds
and try again." A correct code clears the count, so a single typo goes
unnoticed. Missing and expired codes are not counted. The numbers are in
`host/config.py`; what they mean for guessing the code is in
`docs/known-limitations.md`.

## Log file

The agent writes an event log to

```
%LOCALAPPDATA%\LinkCast\logs\linkcast.log
```

which is `C:\Users\<user name>\AppData\Local\LinkCast\logs\linkcast.log`.
The banner prints the exact path. The file stays after the agent is closed and
is meant for working out what happened when an instructor reports "it does not
work". It is rotated at about 1 MB, keeping three old files
(`linkcast.log.1` to `.3`).

What is written, one line each:

- agent started (port, redacted code, code lifetime) and agent stopped;
- a wrong code, an expired code, an unknown token at `/stream`, with the
  viewer's IP address;
- a lockout, once when it starts (not every 429 after it, so a flood of
  attempts cannot push older lines out of the file);
- one line per display session when it ends: redacted token, viewer IP, start,
  end and duration. A display that reconnects within 60 seconds (Wi-Fi drop)
  stays in the same session.

Codes and tokens are redacted the same way as on the console (`code=43***`,
`token=Kv***`). The file is kept on the instructor's machine, not next to the
program, so it does not travel on a USB stick with viewers' IP addresses in it.

## Manual acceptance test

Use the host machine plus a second device on the same network (a phone or
laptop is fine for a first run; the real classroom display later).

1. **Start.** Run `python -m host`. Expect the LinkCast window with a LAN URL
   (your real IP, not `localhost` or `0.0.0.0`), a code with spaces between the
   digits and "Displays connected: 0". (`--console` prints the same as a
   banner.)
2. **Code prompt.** On the second device open the printed URL. Expect a black
   page with a large code field and a Connect button.
3. **Wrong code.** Type a wrong code and press Connect (or Enter). Expect a
   readable error message and no video.
4. **Correct code.** Type the code from the banner. Expect the host's screen,
   moving, filling the window edge to edge with no scrollbars. Move a window on
   the host and check that it follows in about a second or less.
5. **Concurrency.** Open the URL in a second tab (or a third device), enter the
   code and confirm that both viewers stream at the same time. While both are
   streaming, open the URL in a third tab: the code page must still load at
   once. A viewer must never block the others.
6. **Network drop.** On the host, unplug the network cable (or turn off Wi-Fi)
   for about 20 seconds, then plug it back in. Expect a "Reconnecting..." bar
   across the top of the viewer and then the stream returning by itself, without
   touching the viewer. (The code must still be inside its lifetime.)
7. **Code expiry.** Start the agent with `python -m host --code-ttl 60` (the
   banner shows "60 seconds"/"1 minute"). Connect a viewer with the code, then
   wait more than 60 seconds. Check that:
   a. the streaming viewer keeps streaming;
   b. a network drop on that viewer (as in step 6) still recovers by itself,
      even though the code has expired (it reconnects with its token);
   c. refreshing the viewer page asks for the code again, and the old code is
      rejected with "expired".
8. **Clean stop.** Close the LinkCast window with X (in console mode: Ctrl+C).
   Expect it to stop within a second or two, with no LinkCast or python
   process left in Task Manager. Start it again at once: it must start without
   a "port in use" error. Also check Stop then Start inside the window: the
   code changes and a connected display returns to the code screen.
9. **Attempt limit.** On a new viewer enter a wrong code five times. The sixth
   attempt, even with the correct code, shows "Too many wrong codes. Wait N
   seconds and try again." After a minute the correct code works.
10. **Return to the code screen on 403.** Each of these must end on the code
    screen with "The host was restarted or stopped. Enter the new code." in
    large letters, readable from the back of the room. No endless
    "Reconnecting..." and no frozen picture:
    a. network drop of 30 seconds on the host: the stream comes back by itself
       (token still valid, so no code screen here);
    b. agent restarted while a viewer is streaming: code screen;
    c. agent stopped for a full minute during a stream, then started:
       "Reconnecting..." while it is down, code screen within a few seconds
       of the restart.
    Repeat b at least three times in a row with the same viewer, entering the
    new code each time. It must return to the code screen **every** time.
11. **Log file.** Open the log file printed in the banner. Expect the
    "agent started" line, the wrong codes and the lockout from step 9, a
    session line per display, and no full code or token anywhere.

## Tests and code checks

With the virtual environment active:

```powershell
python -m pytest
ruff check .
ruff format --check .
python -m bandit -r host -c pyproject.toml
```

The unit tests cover code generation, expiry, rejection of missing, wrong and
expired codes, the code-for-token exchange, the attempt limit, session tracking,
log redaction (console and log file) and the launch flag.
Manual test results are in `docs/test-results.md`. Capture, the browser and the network are
checked by hand using the steps above.

## Layout

```
host/      capture, session code handling, HTTP server, attempt limit,
           event log, launch window (gui.py)
LinkCast.pyw  launcher: opens the window without a console (also the exe entry)
LinkCast.spec, build-exe.ps1  build of the single-file LinkCast.exe
viewer/    static viewer page (index.html, viewer.css, viewer.js)
docs/      known limitations and manual test results
tests/     unit tests
```

## Development note
An AI coding assistant was used during implementation. The architecture, technical decisions, and verifications are my own.