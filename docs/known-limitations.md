# Known limitations

## Host IP address change

The viewer is opened at the host's LAN address. If the host's IP changes (for
example DHCP hands out a new address after the laptop reconnects), a viewer that
is already open cannot recover, because it keeps asking the old address.

This is a deployment requirement, not a bug: the classroom machine needs a
**DHCP reservation** so it always gets the same address. IT sets this up once.
It goes into the deployment plan of the Written Proposal.

## Code expiry and tokens

The session code is an entry pass: it is accepted only at `/check`, only until it
expires, and it returns a per-display token. The token (not the code) opens the
stream and is used for every automatic reconnect, so code expiry never cuts a
running lecture and never stops a display from healing itself. Tokens live in
memory and last until the agent stops; there is no code rotation. If the
agent is restarted, all tokens die and displays show the code prompt again.
See the README for the reasoning.

Refreshing the viewer page (or the TV restarting its browser) loses the token,
which is kept only in a JavaScript variable. Within the code's hour the display
just enters the code again; after it, a new code is needed, so the instructor
presses Stop, then Start.

## Code and token are in the URL

The code (at `/check`) and the token (at `/stream`) are sent as query-string
parameters because cookies are a risk on old TV firmware. URLs can end up in
logs, so no log ever contains a full code or token:

- The console request log is scrubbed and `redact_code()` in `host/session.py`
  reduces a value to at most its first 2 characters. The full code appears only
  in the startup banner, on purpose, so it can be read aloud.
- The log file (`%LOCALAPPDATA%\LinkCast\logs\linkcast.log`) records only
  events, never request URLs, and every line passes through the same scrubber.
  Tokens appear as `token=Kv***`, codes as `code=43***`.

## Guessing the code: attempt limit and code lifetime

The code has 6 digits, 1,000,000 combinations. Without a limit, `/check` was
measured at about 1,900 wrong codes per second over loopback, which covers the
whole space in about 9 minutes, well inside the code's one-hour lifetime.

Milestone 2 limits attempts per client address: 5 wrong codes within 60 seconds
lock the address out for 60 seconds (HTTP 429, even for the correct code). The
check, the lockout test and the counting are done under one lock, so a burst of
parallel requests cannot slip past it: in a test, 50 simultaneous wrong codes
from one address resulted in exactly 5 codes checked and 45 answered with 429.

The code is also only usable for an hour (`CODE_LIFETIME_SECONDS = 3600`),
and each agent run has exactly one code. So the question is how many of the
1,000,000 codes an attacker can try in that hour:

| Attacker | Tries per hour | Share of the code space in one code lifetime |
|---|---|---|
| One address | 5 per minute = **300** | 300 / 1,000,000 = **0.03 %** |
| Every free address of the /24 (253 addresses) | 253 × 300 = **75,900** | 75,900 / 1,000,000 = **about 7.6 %** |

Notes on the second row:

- It assumes an attacker who sets 253 different addresses on the classroom
  subnet and keeps all of them busy for the full hour. On a DHCP network that
  means taking addresses already used by real devices, which breaks their
  connections and is noticed.
- Every lockout writes a line with the address to the log file, so an attack
  like this leaves 253 or more lockout lines per minute that IT can see.
- If the risk is judged too high, the three values in `host/config.py` are the
  lever. For example `ATTEMPT_LOCKOUT_SECONDS = 600` lowers the rate to 30 tries
  per hour per address: 0.003 % from one address, about 0.76 % from the whole
  /24. A longer lockout also makes a teacher who mistypes five times wait
  longer, so this is a trade-off for IT to decide.
- A restart gives a new code, so every agent run starts these numbers over.
  The chance applies per code lifetime and does not build up from earlier runs.

## Subnet allowlist: considered and not implemented

Restricting `/check` and `/stream` to the host's own subnet was considered and
deliberately left out. The attempt limit together with the one-hour code
lifetime already handles guessing (see above), so a subnet restriction adds
little. At the same time a fixed address range breaks portability: an
instructor's laptop moves between classrooms and buildings, and a display on a
neighbouring range (for example when the campus uses /22 rather than /24) would
be refused. Such a refusal is hard to see. The TV only shows a failure, and the
instructor has no idea why. Network separation, if needed, belongs in the
campus network (VLANs, firewall), not in the agent.

## No HTTPS

All traffic is plain HTTP, including the code at `/check` and the token in
`/stream?token=...`. Anyone on the same subnet who can capture traffic (for
example on shared Wi-Fi) can read a token and open the same stream.

This is accepted because:

- the traffic never leaves the campus LAN;
- the stream shows what is already on the classroom screen, so there is little
  of value to steal;
- TLS would need a trusted certificate on every classroom display, and the TV
  browsers do not allow installing one. A self-signed certificate would show a
  warning that nobody can click through with a remote.

If the risk assessment changes, the options are a campus-issued certificate for
the host (if the displays trust the campus CA) or a wired, isolated VLAN for
classroom displays.

## Video only, no audio

MJPEG cannot carry sound. Audio is outside the project scope.

## MJPEG latency and bandwidth

Every frame is a separate JPEG, so the stream uses more bandwidth and has more
delay than WebRTC (expect a few hundred milliseconds, more on slow Wi-Fi). This
is an accepted trade for working on very old browsers. Tune `FPS`,
`SCALE_TARGET_HEIGHT` and `JPEG_QUALITY` in `host/config.py` by testing on the
real network.

## Capture limits

Only the primary monitor is captured.

- **Lock screen (Win+L): tested, capture continues.** The viewer shows the lock
  screen while the host is locked (see `docs/test-results.md`).
- **UAC secure desktop: capture is expected to fail. Not yet tested.** The UAC
  prompt runs on a separate secure desktop that normal programs cannot capture.
  The agent is written to log the failure once, keep retrying, and leave the
  viewer on the last frame until capture works again.

## Viewer stall detection thresholds are preliminary

`VIEWER_STALL_MIN_LOADS = 10` and `VIEWER_STALL_TIMEOUT_MS = 6000` in
`host/config.py` are guesses, served to the page as `/viewer-config.js`. How
often an `<img>` showing MJPEG fires `onload` differs per browser engine (some
fire per frame, some only once). The viewer only trusts frame-timeout detection
once a connection has produced `VIEWER_STALL_MIN_LOADS` load events. Too low a
value can cause a reconnect loop on a browser that fires a few events and then
stops; too high disables stall detection (the host-reachability check still
works). The November 3 session confirmed that the stream plays on the display,
but the thresholds were not tuned there. On November 30 the stream ran on a
classroom display for five minutes with no false reconnects. That is an
observation, not tuning, so the values are still preliminary.

## Not done yet

- **Pause capture with zero viewers.** The capture thread works continuously
  and wastes CPU on the instructor's laptop when nobody is watching. It should
  pause while no stream is connected.
- Out of scope: multiple sessions or hosts, WebRTC.
