"""The launch window: address, code, status, one Start/Stop button."""

import contextlib
import ctypes
import os
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from host import config
from host.agent import Agent
from host.session import spaced
from host.sessionlog import log_dir

REFRESH_MS = 1000
WRAP = 620
CODE_COLOR = "#000000"
EXPIRED_CODE_COLOR = "#9a9a9a"

HELP_TEXT = """\
LinkCast shows your screen on the classroom display.

1. On the display, open the address shown in this window. Type it with
   http:// at the start, otherwise the display's browser adds https://
   and the page does not open.
2. Enter the code shown in this window.

The code works for one hour. A display that is already connected keeps
working after that.

If the display asks for a code again, read the new one from this window.

Stop ends the session for every connected display.

Log file for IT: %LOCALAPPDATA%\\LinkCast\\logs\\linkcast.log"""


def code_status_text(seconds_left: float) -> str:
    seconds = int(seconds_left)
    if seconds <= 0:
        return (
            "Code expired. Displays already connected keep working. "
            "Press Stop, then Start, for a new code."
        )
    if seconds < 60:
        unit = "second" if seconds == 1 else "seconds"
        return f"Code works for new displays for {seconds} more {unit}"
    minutes = (seconds + 59) // 60  # round up: never say 0 minutes while it works
    unit = "minute" if minutes == 1 else "minutes"
    return f"Code works for new displays for {minutes} more {unit}"


class LaunchWindow:
    def __init__(self, root: tk.Tk, agent: Agent, log_path: Path | None) -> None:
        self.root = root
        self.agent = agent
        root.title("LinkCast")
        root.protocol("WM_DELETE_WINDOW", self.close)
        # Fixed minimum width so the window does not jump in size when the
        # text changes (running, expired, stopped).
        root.minsize(680, 0)
        # Minimising needs no handling: the agent runs in its own threads.

        # Always available, also while not sharing; placed in the corner so it
        # does not shift the centred layout.
        self.help_window: tk.Toplevel | None = None
        tk.Button(
            root,
            text="i",
            font=("Segoe UI", 11, "bold"),
            width=3,
            command=self.show_help,
        ).place(relx=1.0, x=-8, y=8, anchor="ne")

        pad = {"padx": 24}
        self.open_heading = tk.Label(root, font=("Segoe UI", 14))
        self.open_heading.pack(pady=(20, 0), **pad)
        self.url_label = tk.Label(root, font=("Segoe UI", 28, "bold"))
        self.url_label.pack(**pad)
        self.code_heading = tk.Label(root, font=("Segoe UI", 14))
        self.code_heading.pack(pady=(16, 0), **pad)
        self.code_label = tk.Label(root, font=("Consolas", 48, "bold"))
        self.code_label.pack(**pad)
        self.status_label = tk.Label(
            root, font=("Segoe UI", 12), wraplength=WRAP, justify="center"
        )
        self.status_label.pack(**pad)
        self.viewers_label = tk.Label(root, font=("Segoe UI", 16))
        self.viewers_label.pack(pady=(8, 0), **pad)
        self.warning_label = tk.Label(
            root, font=("Segoe UI", 12, "bold"), fg="#b00020", wraplength=WRAP
        )
        self.warning_label.pack(**pad)
        self.button = tk.Button(
            root, font=("Segoe UI", 20, "bold"), width=12, command=self.toggle
        )
        self.button.pack(pady=16)
        log_text = (
            f"Log file: {log_path}" if log_path else "Log file could not be opened"
        )
        tk.Label(root, text=log_text, font=("Segoe UI", 8), fg="#555555").pack(**pad)
        tk.Button(
            root,
            text="Open log folder",
            font=("Segoe UI", 9),
            command=self.open_log_folder,
        ).pack(pady=(4, 12))

    def show_help(self) -> None:
        # One panel only: a second click just brings the open one forward.
        if self.help_window is not None and self.help_window.winfo_exists():
            self.help_window.lift()
            self.help_window.focus_set()
            return
        win = tk.Toplevel(self.root)
        win.title("LinkCast help")
        win.transient(self.root)
        win.resizable(False, False)
        tk.Label(
            win, text=HELP_TEXT, font=("Segoe UI", 12), justify="left", anchor="w"
        ).pack(padx=24, pady=(20, 12), anchor="w")
        tk.Button(
            win, text="Close", font=("Segoe UI", 12), width=10, command=win.destroy
        ).pack(pady=(0, 16))
        self.help_window = win

    def open_log_folder(self) -> None:
        path = log_dir()
        try:
            # Create it first so the button works on a machine with no log yet.
            path.mkdir(parents=True, exist_ok=True)
            # Fixed app-owned path, not user input.
            os.startfile(path)  # noqa: S606  # nosec B606
        except OSError as exc:
            messagebox.showerror(
                "LinkCast", f"Could not open the log folder:\n\n{path}\n\n({exc})"
            )

    def start_agent(self) -> None:
        try:
            self.agent.start()
        except OSError as exc:
            messagebox.showerror(
                "LinkCast",
                f"Could not start: port {config.PORT} is not available.\n\n"
                "Is another copy of LinkCast already running? "
                "The port is set in host/config.py.\n\n"
                f"({exc})",
            )

    def toggle(self) -> None:
        if self.agent.running:
            # A stray click would drop every display and change the code.
            if not messagebox.askyesno(
                "LinkCast",
                "Stop sharing the screen?\n\nConnected displays go back to the "
                "code screen, and Start gives a new code.",
            ):
                return
            self.agent.stop()
        else:
            self.start_agent()
        self.refresh_labels()

    def close(self) -> None:
        self.agent.stop()
        self.root.destroy()

    def refresh_labels(self) -> None:
        agent = self.agent
        if not agent.running:
            self.open_heading.config(text="")
            self.url_label.config(text="Not sharing")
            self.code_heading.config(text="")
            self.code_label.config(text="")
            self.status_label.config(text="Press Start to share the screen.")
            self.viewers_label.config(text="")
            self.warning_label.config(text="")
            self.button.config(text="Start")
            return
        seconds_left = agent.code_seconds_left()
        self.open_heading.config(text="On the classroom display, open:")
        self.url_label.config(text=agent.url)
        self.code_heading.config(text="Then enter the code:")
        # Grey once expired, so nobody reads out a code that no longer works.
        self.code_label.config(
            text=spaced(agent.code),
            fg=CODE_COLOR if seconds_left > 0 else EXPIRED_CODE_COLOR,
        )
        self.status_label.config(text=code_status_text(seconds_left))
        self.viewers_label.config(text=f"Displays connected: {agent.viewer_count()}")
        warning = ""
        if not agent.ip_found:
            warning = (
                "WARNING: no LAN address was found (not connected to a network?). "
                "The address above only works on this computer."
            )
        self.warning_label.config(text=warning)
        self.button.config(text="Stop")

    def tick(self) -> None:
        self.refresh_labels()
        self.root.after(REFRESH_MS, self.tick)


def run_window(agent: Agent, log_path: Path | None) -> int:
    # Without this Windows scales the window as a bitmap and the text is blurry.
    with contextlib.suppress(Exception):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    window = LaunchWindow(root, agent, log_path)
    window.start_agent()  # sharing begins without a click
    window.tick()
    root.mainloop()
    agent.stop()  # no-op after a normal close; covers other ways out of mainloop
    return 0
