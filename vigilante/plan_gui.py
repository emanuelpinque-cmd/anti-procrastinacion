"""Popup that asks how long you commit to study (runs with the system python3).

    python3 plan_gui.py start    "<task>"   -> asks the plan
    python3 plan_gui.py continue "<task>" "<what he did>"  -> plan done: continue or stop
    (the old Spanish modes "inicio" / "seguir" still work)

Prints one JSON line to stdout:
    {"tipo": "pomodoro", "cantidad": 2}   or   {"tipo": "flow", "minutos": 45}
    {"tipo": "terminar"}                   (only in "continue")
If the window is closed, nothing is printed (the watcher uses its default).
"""

import json
import os
import sys
import threading
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from popup import fit_window  # noqa: E402
from vigilante.i18n import tr  # noqa: E402

BG = "#14161a"
TEXT = "#e8e8e8"
RED = "#ff5a5a"
BLUE = "#4da3ff"
GREEN = "#3ecf8e"


def main():
    mode = sys.argv[1]
    task = ""
    if len(sys.argv) > 2:
        task = sys.argv[2]
    done = ""
    if len(sys.argv) > 3:
        done = sys.argv[3]
    # "seguir" is the old Spanish name of the "continue" mode
    is_continue = mode == "continue" or mode == "seguir"
    choice = {"valor": None}

    root = tk.Tk(className="vigilante-plan")
    root.title(tr("¿Cuánto vas a estudiar?", "How long will you study?"))
    root.configure(bg=BG)
    root.attributes("-topmost", True)
    # Closing it does nothing: you have to choose
    root.protocol("WM_DELETE_WINDOW", lambda: None)
    threading.Thread(target=fit_window, args=("vigilante-plan", 1000, 440, True), daemon=True).start()

    title = tr("¿Cuánto vas a estudiar?", "How long will you study?")
    if is_continue:
        title = tr("¡Cumpliste! ¿Seguís?", "You did it! Keep going?")
    tk.Label(root, text=title, bg=BG, fg=BLUE, font=("Sans", -40, "bold")).pack(pady=(25, 5))
    sub = task
    if is_continue and done:
        sub = "%s — %s" % (task, done)
    tk.Label(root, text=sub, bg=BG, fg=TEXT, font=("Sans", -22), wraplength=900).pack(pady=(0, 15))

    def pick(value):
        choice["valor"] = value
        root.destroy()

    def row(row_title, options, color):
        frame = tk.Frame(root, bg=BG)
        frame.pack(pady=8)
        tk.Label(frame, text=row_title, bg=BG, fg=color, font=("Sans", -22, "bold"),
                 width=12, anchor="e").pack(side="left", padx=10)
        for text, value in options:
            tk.Button(frame, text=text, font=("Sans", -22, "bold"), bg="#22252b", fg=TEXT,
                      activebackground=color, width=9,
                      command=lambda v=value: pick(v)).pack(side="left", padx=6, ipady=6)

    row("Pomodoro", [("1  (25′)", {"tipo": "pomodoro", "cantidad": 1}),
                     ("2  (55′)", {"tipo": "pomodoro", "cantidad": 2}),
                     ("4  (2 h)", {"tipo": "pomodoro", "cantidad": 4})], RED)
    row("Flow", [("20 min", {"tipo": "flow", "minutos": 20}),
                 ("45 min", {"tipo": "flow", "minutos": 45}),
                 ("90 min", {"tipo": "flow", "minutos": 90})], BLUE)

    other = tk.Frame(root, bg=BG)
    other.pack(pady=12)
    tk.Label(other, text=tr("Otro:", "Other:"), bg=BG, fg=TEXT, font=("Sans", -22)).pack(side="left", padx=6)
    box = tk.Entry(other, width=5, font=("Sans", -24), bg="#22252b", fg=TEXT, insertbackground=TEXT,
                   justify="center")
    box.pack(side="left")
    tk.Label(other, text=tr("min de flow", "min of flow"), bg=BG, fg=TEXT, font=("Sans", -22)).pack(side="left", padx=6)

    def other_ok(event=None):
        text = box.get().strip()
        if text.isdigit() and 1 <= int(text) <= 300:
            pick({"tipo": "flow", "minutos": int(text)})
        else:
            box.config(bg="#5a1d1d")

    tk.Button(other, text="OK", font=("Sans", -20, "bold"), bg=BLUE, fg="black",
              command=other_ok).pack(side="left", padx=8)
    box.bind("<Return>", other_ok)

    if is_continue:
        tk.Button(root, text=tr("Terminar por hoy (evaluación)", "Finish for today (evaluation)"),
                  font=("Sans", -22, "bold"), bg=GREEN,
                  fg="black", command=lambda: pick({"tipo": "terminar"})).pack(pady=15, ipadx=15, ipady=6)

    root.mainloop()
    if choice["valor"] is not None:
        print(json.dumps(choice["valor"]))


if __name__ == "__main__":
    main()
