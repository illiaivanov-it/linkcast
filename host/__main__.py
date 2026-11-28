"""Start the LinkCast host agent: ``python -m host``."""

import argparse
import logging
import os
import sys
from pathlib import Path

from host import config
from host.agent import Agent
from host.session import Session, spaced
from host.sessionlog import setup_file_log


def positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError("must be a whole number of seconds, 1 or more")
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m host", description="LinkCast host agent."
    )
    parser.add_argument(
        "--code-ttl",
        type=positive_int,
        default=config.CODE_LIFETIME_SECONDS,
        metavar="SECONDS",
        help="how long the code can be used to connect "
        f"(default {config.CODE_LIFETIME_SECONDS}); handy for testing expiry",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="run in this console instead of opening the window",
    )
    return parser.parse_args(argv)


def format_lifetime(seconds: float) -> str:
    """ "60 minutes", "1 minute", or "45 seconds" when not whole minutes."""
    seconds = int(seconds)
    if seconds >= 60 and seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    return f"{seconds} second{'' if seconds == 1 else 's'}"


def print_banner(
    ip: str, ip_found: bool, session: Session, log_path: Path | None = None
) -> None:
    # The banner is the ONE place the full code is printed, on purpose: the
    # instructor reads it aloud. Request logging never shows it.
    print()
    print("  LinkCast is running.")
    print()
    print("  1. On the classroom display, open this address in the browser:")
    print()
    print(f"         http://{ip}:{config.PORT}")
    print()
    print("  2. When asked, enter this code:")
    print()
    print(f"         {spaced(session.code)}")
    print()
    lifetime = format_lifetime(session.lifetime)
    print(f"  The code can be used to connect for the next {lifetime}.")
    print("  Displays already connected are never cut off.")
    print("  Restart this program to get a new code.  Press Ctrl+C to stop.")
    if log_path is not None:
        print(f"  Log file: {log_path}")
    if not ip_found:
        print()
        print("  WARNING: no LAN address was found (not connected to a network?).")
        print("  The address above only works on this computer.")
    print(flush=True)


def run_console(agent: Agent, log_path: Path | None) -> int:
    try:
        agent.start()
    except OSError as exc:
        print(f"Could not listen on port {config.PORT}: {exc}", file=sys.stderr)
        print(
            "Is another copy running? The port is set in host/config.py.",
            file=sys.stderr,
        )
        return 1
    print_banner(agent.ip, agent.ip_found, agent.session, log_path)
    # The main thread only waits, in short slices, so Ctrl+C (KeyboardInterrupt)
    # is delivered promptly on Windows, where a blocking call would swallow it.
    try:
        while agent.wait(0.5):
            pass
    except KeyboardInterrupt:
        print("\nStopping LinkCast...")
    finally:
        agent.stop()
    print("Stopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # The packaged exe has no console to print to, so --console would leave an
    # invisible process running; always open the window there.
    use_window = not args.console or getattr(sys, "frozen", False)
    if use_window:
        try:
            import tkinter  # noqa: F401
        except ImportError:
            print("The window needs tkinter, which is missing; using the console.")
            use_window = False
    if use_window:
        # A windowed launch (pythonw, windowed exe) has no stdout/stderr; print
        # and stdlib error reports would fail on None.
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is not None:
        logging.basicConfig(
            level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S"
        )
    log_path = setup_file_log()  # once per process, not per Start
    agent = Agent(args.code_ttl)
    if use_window:
        from host.gui import run_window

        return run_window(agent, log_path)
    return run_console(agent, log_path)


if __name__ == "__main__":
    raise SystemExit(main())
