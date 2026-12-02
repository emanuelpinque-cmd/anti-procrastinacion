"""Strong popup window: big, centered, floating, pinned (visible on every workspace).

Runs as its own process so the watcher loop never blocks:
    python -m vigilante.popup <level> <title> <message>
level 1 = orange warning, 2 = red, 3 = red + shaking.
The button only unlocks after a few seconds, so you have to read it.
"""

import subprocess
import sys
import threading
import time
import tkinter as tk
import os

# Standalone script run by the system python3: make the package importable (stdlib only)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from vigilante.i18n import tr

WINDOW_CLASS = "vigilante-popup"


def fit_window(window_class=WINDOW_CLASS, width=1200, height=560, pin=True):
    """Ask Hyprland to float, resize, center, pin and focus our window (Lua dispatch syntax)."""
    address = ""
    attempts = 0
    while True:
        out = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True).stdout
        if window_class in out.lower():
            import json
            for c in json.loads(out):
                if c.get("class", "").lower() == window_class:
                    address = c["address"]
        attempts = attempts + 1
        if address or attempts > 20:
            break
        time.sleep(0.1)
    if not address:
        return
    w = 'window = "address:%s"' % address
    commands = ["hl.dsp.window.float({ %s })" % w,
                "hl.dsp.window.resize({ %s, x = %d, y = %d })" % (w, width, height),
                "hl.dsp.window.center({ %s })" % w]
    if pin:
        commands.append("hl.dsp.window.pin({ %s })" % w)
    commands.append("hl.dsp.focus({ %s })" % w)
    for d in commands:
        subprocess.run(["hyprctl", "dispatch", d], capture_output=True)


def show(level, title, message, lock_seconds=5):
    colors = {1: ("#2b1a00", "#ffae00"), 2: ("#2b0000", "#ff3b3b"), 3: ("#3a0000", "#ff1a1a")}
    background, accent = colors.get(level, colors[2])

    root = tk.Tk(className=WINDOW_CLASS)
    root.title("VIGILANTE")
    root.configure(bg=background)
    root.attributes("-topmost", True)
    # Closing with the window manager does nothing: you have to press the button
    root.protocol("WM_DELETE_WINDOW", lambda: None)

    tk.Label(root, text=title, bg=background, fg=accent,
             font=("Sans", -64, "bold")).pack(pady=(30, 10))
    tk.Label(root, text=message, bg=background, fg="white", font=("Sans", -32),
             wraplength=1100, justify="center").pack(padx=30, pady=10, expand=True)
    button = tk.Button(root, text=tr("Esperá %d s...", "Wait %d s...") % lock_seconds, state="disabled",
                       font=("Sans", -30, "bold"), bg=accent, fg="black",
                       activebackground="white", command=root.destroy)
    button.pack(pady=(10, 30), ipadx=20, ipady=6)

    def countdown(n):
        if n <= 0:
            button.config(text=tr("Vuelvo a la clase", "Back to the lesson"), state="normal")
        else:
            button.config(text=tr("Esperá %d s...", "Wait %d s...") % n)
            root.after(1000, countdown, n - 1)

    def shake(i):
        # Level 3: shake the window a bit by changing the label padding
        if i < 12:
            root.configure(padx=(i % 2) * 14)
            root.after(60, shake, i + 1)

    countdown(lock_seconds)
    if level >= 3:
        shake(0)
    threading.Thread(target=fit_window, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    level = 2
    title = tr("TE ESTOY VIENDO", "I AM WATCHING YOU")
    message = tr("Volvé a la clase.", "Go back to the lesson.")
    if len(sys.argv) > 1:
        level = int(sys.argv[1])
    if len(sys.argv) > 2:
        title = sys.argv[2]
    if len(sys.argv) > 3:
        message = sys.argv[3]
    show(level, title, message)
