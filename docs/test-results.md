# Manual test results

Manual acceptance runs against the checklist in `README.md` (section "Manual
acceptance test"): Run 1 covers steps 1 to 8, Run 2 covers steps 9 to 11, and
Run 3 repeats the key checks in both classrooms. Each run also lists additional
checks that are not in that checklist. Output from
the unit tests, `ruff` and `bandit` is included for Run 2 only.

## Run 1 - home network, 2026-10-18

### Setup

| | |
|---|---|
| Host | Windows 11 desktop, primary screen 2560x1440, Python 3.13 |
| Network | Home Wi-Fi, 192.168.0.0/24, host at 192.168.0.2 |
| Viewers | Windows laptop and a phone, both on the same Wi-Fi |
| Settings during the run | `FPS = 20`, `SCALE_TARGET_HEIGHT = 1080`, `JPEG_QUALITY = 80` |

The default `FPS` was lowered to 12 after this run, based on the bandwidth
numbers below.

### Results: README checklist

| README step | Check | Result |
|---|---|---|
| 1 | Agent starts with one command, prints LAN URL and code | Pass |
| 2 | Second device on the same network reaches the code prompt | Pass, after the firewall fix below |
| 3 | Wrong code shows a readable error and no video | Pass |
| 4 | Correct code shows the moving screen, filling the window | Pass |
| 5 | Concurrency: two viewers at once (laptop + phone) | Pass |
| 6 | Network drop on the host (Wi-Fi off ~15 s, then on) recovers without touching the viewer; "Reconnecting..." shown meanwhile | Pass |
| 7a | `--code-ttl 60`: a running stream continues after the code expires | Pass |
| 7b | Network drop **after** code expiry recovers on its own (session token) | Pass |
| 7c | Refresh after expiry: old code rejected as expired, no video | Pass |
| 8 | Ctrl+C stops cleanly, port 8080 free for an immediate restart | Pass |

The acceptance criterion says "pull the network cable". The host was on Wi-Fi,
so the drop was done by turning Wi-Fi off and on, which breaks the connection
the same way.

### Results: additional checks

| Check | Result |
|---|---|
| Agent restart while a viewer is streaming: viewer returns to the prompt with "The host was restarted. Enter the new code." | Pass |
| Lock screen (Win+L) during streaming: stream keeps running and shows the lock screen | Pass |
| UAC secure desktop during streaming | Not tested yet |
| Classroom TV browser | Not tested yet (no access) |

### Finding: Windows firewall and the network profile

At first the viewer worked on the host itself but not from other devices. The
host's Wi-Fi was marked as a **Public** network, where Windows blocks inbound
connections by default, and there was no allow rule for the agent. Fixed by:

1. Setting the Wi-Fi profile to **Private**.
2. Adding one inbound rule, Private profile only:
   `New-NetFirewallRule -DisplayName "LinkCast 8080" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow -Profile Private`

Both need administrator rights, which is why LinkCast does not do this itself.
For deployment this confirms the README note: IT must allow the inbound port on
the network profile the classroom machine actually uses. On campus that is
usually the Domain profile, not Private. Also note that `ping` from another
device is not a valid reachability test: Windows does not answer inbound ICMP by
default even when TCP 8080 is allowed.

### Finding: resolution, quality and bandwidth

At 720p the picture was blurry on this host, because a 2560x1440 screen was
scaled down by half on each side. Measured JPEG frame size on this host's
desktop, with the agent's own encoder:

| Height | Quality | KB / frame | Mbit/s per viewer at 12 fps | at 15 fps | at 20 fps |
|---|---|---|---|---|---|
| 720 | 70 | 67 | 6.6 | 8.3 | 11.0 |
| 720 | 95 | 148 | 14.5 | 18.1 | 24.2 |
| 1080 | 70 | 139 | 13.7 | 17.1 | 22.8 |
| **1080** | **80** | **166** | **16.3** | **20.3** | **27.1** |
| 1080 | 95 | 299 | 29.4 | 36.8 | 49.0 |

Encoding took about 2 to 4 ms per frame in every case, so CPU is not the limit.
Bandwidth is. 1080p at quality 80 was chosen: visibly sharp, and cheaper than
the previous 720p at quality 95.

The frame rate was the remaining lever. At 20 fps, 1080p/80 is about 27 Mbit/s
per viewer. The classrooms show mostly static slides and the displays are on
Wi-Fi, so 20 fps buys almost nothing visible while costing the most bandwidth.
The default is now **12 fps, about 16 Mbit/s per viewer**, roughly 40% less.
This value is still preliminary. The November 3 session confirmed that the
stream plays on the display, but the frame rate was not tuned there; see
Still open.

The numbers are for a mostly static desktop; slides with photos or video
produce larger frames. Bandwidth per viewer multiplied by the number of
displays is the figure to check against classroom Wi-Fi.

## Classroom network session, November 3, 2026

Location: the first of the two amphitheater classrooms
Display: Samsung TV with its built-in browser
Host: laptop on Wi-Fi, port 8080
Build: Milestone 1 (c83b66f)

Host addresses are masked to the subnet throughout this section.

### Finding 1: the Windows firewall blocked all inbound traffic

Windows had classified the Wi-Fi network as "Public", and the built-in
firewall was blocking every incoming connection. The host's own browser
reached the agent on its LAN address, but no other device could. Note that
ping is not a valid check here, because Windows does not answer inbound
ICMP by default. Test-NetConnection -Port was used instead.

Fixed with an inbound rule:

    New-NetFirewallRule -DisplayName "LinkCast 8080" -Direction Inbound `
      -Protocol TCP -LocalPort 8080 -Action Allow -Profile Any

After the rule was added, connections from the same subnet went through.
The rule is now part of the deployment instructions.

### Finding 2: reachability across campus segments

    10.11.5.x     classroom display      reachable
    10.11.8.x     second computer        reachable
    10.11.9.x     host                   n/a
    172.20.1.x    wired segment          not reachable
    10.70.33.x    staff Wi-Fi segment    not reachable

Three of the five addresses tested reached the agent. The wired and staff
wireless segments could not open a TCP connection to port 8080.

### Finding 3: end to end on the classroom display

The display's built-in browser opened the viewer, accepted the code and
showed the host desktop. Compatibility with the display's older firmware
was the main technical risk of the project, and it is resolved for this
classroom. The same path was verified on a second computer. On both
devices the code was verified and exchanged for a token, and the stream
played without interruption.

### Finding 4: redaction works in a live run, not only in tests

The request log contained truncated values rather than real ones:

    12:49:50 10.11.5.x - "GET /check?code=98***&t=1793731766481 HTTP/1.1" 200 -
    12:49:51 10.11.5.x - "GET /stream?token=D6***&t=1793731766599 HTTP/1.1" 200 -

### Finding 5: open defect, recovery after an agent restart was inconsistent

A short network drop recovered on its own. Recovery after an agent restart
did not behave the same way every time. In two cases the page reloaded by
itself after 22 and 39 seconds. In one case the viewer received 403 during
token verification and stopped responding entirely, which cannot be
recovered from a display that has no keyboard.

Fixed in Milestone 2 (edca6ae). Re-tested on 2026-11-28 at home with the
packaged exe and a phone: after the agent was closed and started again, the
viewer showed "Reconnecting..." and then returned to the code screen with "The
host was restarted or stopped. Enter the new code."

### Not covered by this session

The agent ran on Wi-Fi, not on the wired instructor PC, so the
wired-to-wireless path that normal use requires was not exercised. The
second classroom was not visited.

### Photographs

Photographs of this session are in the project Shared Folder.

## Run 2 - home network, Milestone 2, 2026-11-28

### Setup

| | |
|---|---|
| Host | Windows 11 |
| Network | Home Wi-Fi, 192.168.0.0/24, host at 192.168.0.2 |
| Viewers | Browser on the host itself and a second device at 192.168.0.237 |
| Build | Milestone 2 (d89ea1a), packaged `LinkCast.exe`, not run from source |

### Results: README checklist

| README step | Check | Result |
|---|---|---|
| 9 | Attempt limit: five wrong codes in a row count up to 5/5 and lock the address out for 60 seconds | Pass |
| 10a | Network drop of 30 seconds: "Reconnecting..." bar shown, stream returns by itself after the network is back, nothing done on the display | Pass |
| 10b | Agent restarted during a stream: viewer returns to the code screen with the host-restarted message | Pass |
| 10c | Agent stopped for a minute | Not run in this pass |
| 11 | Log file: columns aligned, redaction on every line, no full code or token anywhere | Pass |

### Results: additional checks

| Check | Result |
|---|---|
| Second exe started while the port is in use: error window with the port number | Pass |
| Stop, then Start: new code | Pass |
| Open log folder opens the folder in Explorer | Pass |
| Help panel (the i button) opens and a second click does not open a copy | Not checked in this pass |
| Wrong code in the viewer: large, readable message | Pass |
| Two viewers at once: window shows "Displays connected: 2" | Pass |
| Expired code: shown grey in the window with a hint to press Stop and Start | Pass |
| Close and immediate restart: no port-in-use error | Pass |
| Window on a small laptop screen | Not checked in this pass |

### Log: attempt limit

    2026-11-28 23:58:03  REJECT   192.168.0.2 wrong code (1/5)
    2026-11-28 23:58:05  REJECT   192.168.0.2 wrong code (2/5)
    2026-11-28 23:58:06  REJECT   192.168.0.2 wrong code (3/5)
    2026-11-28 23:58:06  REJECT   192.168.0.2 wrong code (4/5)
    2026-11-28 23:58:07  REJECT   192.168.0.2 wrong code (5/5)
    2026-11-28 23:58:07  LOCKOUT  192.168.0.2 for 60s

### Log: restart and clean stop

Shows the columns, the session duration and that the port is free again at
once.

    2026-11-28 23:53:59  START    agent on 192.168.0.2:8080  code=10***
    2026-11-28 23:54:56  SESSION  192.168.0.2 connected  token=DB***
    2026-11-28 23:55:00  SESSION  192.168.0.2 ended, 3s  token=DB***
    2026-11-28 23:55:00  STOP     agent stopped
    2026-11-28 23:55:02  START    agent on 192.168.0.2:8080  code=13***

### Code checks

(`bandit` prints its start time in UTC, hence 2026-11-29.)

    > python -m pytest
    platform win32 -- Python 3.13.6, pytest-9.1.1, pluggy-1.7.0
    collected 69 items

    tests\test_gui_text.py ...                                               [  4%]
    tests\test_launch.py .........                                           [ 17%]
    tests\test_limiter.py ............                                       [ 34%]
    tests\test_logging_scrub.py .....                                        [ 42%]
    tests\test_session.py .......................                            [ 75%]
    tests\test_sessionlog.py .................                               [100%]

    69 passed in 0.25s

    > ruff check .
    All checks passed!

    > ruff format --check .
    21 files already formatted

    > python -m bandit -r host -c pyproject.toml
    Run started:2026-11-29 05:27:56
    Test results:
            No issues identified.
    Code scanned:
            Total lines of code: 1110
    Total issues (by severity):
            Undefined: 0  Low: 0  Medium: 0  High: 0

### Screenshots

Screenshots of this run are in the project Shared Folder.

## Run 3 - both classrooms, 2026-11-30

### Setup

| | |
|---|---|
| Classrooms | Both amphitheater classrooms |
| Host | The classroom's wired PC in each room, not a laptop. Started from a USB stick as the packaged exe, so no Python was needed on the machines. SmartScreen did not appear |
| Display | Samsung TV with its built-in browser in each room |
| First classroom | Same room as on November 3. Display 10.11.5.x, host 10.70.1.x |
| Second classroom | New room. Display 10.11.9.x, host another PC in 10.70.1.x |
| Build | Milestone 2 (d89ea1a), the same packaged `LinkCast.exe` as in Run 2; the code has not changed since |

Host addresses are masked to the subnet throughout this section.

### Finding 1: the wired-to-wireless path works

The host was on a wired connection and the display on the wireless segment, in
different subnets. The picture came through in both classrooms. `ipconfig`
shows the address on the Ethernet adapter, with Wi-Fi disconnected:

    Ethernet adapter Ethernet:
       Connection-specific DNS Suffix  . : sccc.edu
       IPv4 Address. . . . . . . . . . . : 10.70.1.x
       Subnet Mask . . . . . . . . . . . : 255.255.255.0
       Default Gateway . . . . . . . . . : 10.70.1.1

    Wireless LAN adapter Wi-Fi:
       Media State . . . . . . . . . . . : Media disconnected

This closes Risk 1 of the Written Proposal and the untested wired-to-wireless
path from the November 3 session.

### Finding 2: network profile

On November 3 the laptop's network was Public. The classroom machine is on
the Domain profile, as the proposal expected:

    Name     InterfaceAlias     NetworkCategory
    sccc.edu Ethernet           DomainAuthenticated

### Finding 3: the firewall rule is needed on every machine

The rule for port 8080 was created on both classroom PCs, at different times.
Without administrator rights it is refused:

    New-NetFirewallRule : Access is denied.
    FullyQualifiedErrorId : Windows System Error 5,New-NetFirewallRule

From an administrator window it goes through (Profile Any, Direction Inbound,
Action Allow). For deployment: the rule is set on each machine separately, the
instructor cannot do it, and someone from IT is needed.

### Finding 4: the TV browser adds https://

On both displays, when the address was typed, the browser added `https://` by
itself and showed "Server not found". With `http://` typed explicitly at the
start, the page opened at once. This is browser behaviour, not a one-off
failure, and it is the only finding of the day that would actually break a
lesson start.

### Finding 5: return to the code screen on 403, on real firmware

Two Stop and Start cycles. Each time the display returned to the code screen
with the host-restarted message. This is the first check of edca6ae outside a
desktop browser.

### Finding 6: attempt limit on real hardware

Five wrong codes from the display counted up to 5/5 and locked it out. The
TV showed the wait message, readable from the back rows.

### Finding 7: stall thresholds

The stream was left running for five minutes. The "Reconnecting..." bar never
appeared while the picture was live.

### Log: second classroom

    2026-11-30 16:04:47  START    agent on 10.70.1.x:8080  code=60***
    2026-11-30 16:11:14  STOP     agent stopped
    2026-11-30 16:11:20  START    agent on 10.70.1.x:8080  code=22***
    2026-11-30 16:12:39  SESSION  10.11.9.x connected  token=uu***
    2026-11-30 16:15:01  SESSION  10.11.9.x ended, 2m 22s  token=uu***
    2026-11-30 16:15:01  STOP     agent stopped
    2026-11-30 16:15:12  START    agent on 10.70.1.x:8080  code=48***
    2026-11-30 16:15:33  REJECT   10.11.9.x wrong code (1/5)
    2026-11-30 16:15:40  REJECT   10.11.9.x wrong code (2/5)
    2026-11-30 16:15:47  REJECT   10.11.9.x wrong code (3/5)
    2026-11-30 16:15:54  REJECT   10.11.9.x wrong code (4/5)
    2026-11-30 16:16:01  REJECT   10.11.9.x wrong code (5/5)
    2026-11-30 16:16:01  LOCKOUT  10.11.9.x for 60s
    2026-11-30 16:17:47  SESSION  10.11.9.x connected  token=6M***

### Log: first classroom

    2026-11-30 16:25:07  START    agent on 10.70.1.x:8080  code=74***
    2026-11-30 16:27:52  SESSION  10.11.5.x connected  token=rI***
    2026-11-30 16:29:09  SESSION  10.11.5.x ended, 1m 02s  token=rI***
    2026-11-30 16:29:09  STOP     agent stopped
    2026-11-30 16:30:02  START    agent on 10.70.1.x:8080  code=46***

### Photographs

Photographs of this run are in the project Shared Folder.

## Still open

- Stall thresholds (`VIEWER_STALL_MIN_LOADS = 10`, `VIEWER_STALL_TIMEOUT_MS = 6000`)
  are still preliminary: the stream played on the classroom TV, but the
  thresholds were not tuned there.
- Measure bandwidth with real teaching material on screen, not an idle desktop.
  Image-heavy slides produce larger frames than the numbers above.
- Frame rate and bandwidth on the campus network with the chosen settings
- UAC secure desktop behaviour