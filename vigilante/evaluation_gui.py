"""Quiz window (runs with the system python3, its Tk has real fonts).

    python3 evaluation_gui.py questions <input.json> <output.json>
        Shows the questions one by one, writes the answers (list of strings).
    python3 evaluation_gui.py result <grading.json>
        Shows the grade and the explanation of each question.
    (the old Spanish modes "preguntas" / "resultado" still work)
"""

import json
import os
import sys
import threading
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from popup import fit_window  # noqa: E402
from vigilante import compat  # noqa: E402  (stdlib only)
from vigilante.i18n import tr  # noqa: E402

BG = "#14161a"
TEXT = "#e8e8e8"
ACCENT = "#4da3ff"


def make_window(title):
    root = tk.Tk(className="vigilante-evaluacion")
    root.title(title)
    root.configure(bg=BG)
    root.geometry("1100x700")
    root.attributes("-topmost", True)
    # Floating, centered, pinned and focused (same as the popup)
    threading.Thread(target=fit_window, args=("vigilante-evaluacion", 1100, 700, True),
                     daemon=True).start()
    return root


def show_questions(input_path, output_path):
    with open(input_path) as f:
        questions = compat.upgrade(json.load(f))    # English keys (old Spanish ones are upgraded)
    answers = []
    i = 0
    while i < len(questions):
        answers.append("")
        i = i + 1
    state = {"i": 0}

    root = make_window(tr("Evaluación de la clase", "Lesson quiz"))
    # Closing the window = giving up: answers stay empty (and that goes in the report)
    root.protocol("WM_DELETE_WINDOW", root.destroy)

    header = tk.Label(root, bg=BG, fg=ACCENT, font=("Sans", -26, "bold"))
    header.pack(pady=(25, 10))
    statement = tk.Label(root, bg=BG, fg=TEXT, font=("Sans", -24), wraplength=1000, justify="left")
    statement.pack(padx=40, pady=10, anchor="w")
    frame = tk.Frame(root, bg=BG)
    frame.pack(fill="both", expand=True, padx=40)
    choice = tk.IntVar(value=-1)
    box = tk.Text(frame, height=8, font=("Sans", -22), bg="#22252b", fg=TEXT,
                  insertbackground=TEXT, wrap="word")
    button = tk.Button(root, font=("Sans", -24, "bold"), bg=ACCENT, fg="black")
    button.pack(pady=25, ipadx=20, ipady=6)

    def show():
        q = questions[state["i"]]
        header.config(text=tr("Pregunta %d de %d", "Question %d of %d") % (state["i"] + 1, len(questions)))
        statement.config(text=q["statement"])
        for w in frame.winfo_children():
            w.pack_forget()
        choice.set(-1)
        box.delete("1.0", "end")
        if q["type"] == "multiple":
            j = 0
            while j < len(q["options"]):
                tk.Radiobutton(frame, text=q["options"][j], variable=choice, value=j, bg=BG,
                               fg=TEXT, selectcolor="#22252b", activebackground=BG,
                               font=("Sans", -22), wraplength=950, justify="left",
                               anchor="w").pack(fill="x", pady=6)
                j = j + 1
        else:
            box.pack(fill="both", expand=True)
            box.focus_set()
        if state["i"] == len(questions) - 1:
            button.config(text=tr("Terminar", "Finish"))
        else:
            button.config(text=tr("Siguiente", "Next"))

    def save_and_continue():
        q = questions[state["i"]]
        if q["type"] == "multiple":
            k = choice.get()
            if 0 <= k < len(q["options"]):
                answers[state["i"]] = q["options"][k]
        else:
            answers[state["i"]] = box.get("1.0", "end").strip()
        state["i"] = state["i"] + 1
        if state["i"] >= len(questions):
            root.destroy()
        else:
            show()

    button.config(command=save_and_continue)
    show()
    root.mainloop()
    with open(output_path, "w") as f:
        json.dump(answers, f, ensure_ascii=False)


def show_result(input_path):
    with open(input_path) as f:
        d = compat.upgrade(json.load(f))
    root = make_window(tr("Resultado de la evaluación", "Quiz result"))
    tk.Label(root, text=tr("Nota: %s / 10", "Grade: %s / 10") % d["grade"], bg=BG, fg=ACCENT,
             font=("Sans", -44, "bold")).pack(pady=(25, 5))
    tk.Label(root, text=d.get("grade_comment", ""), bg=BG, fg=TEXT, font=("Sans", -22),
             wraplength=1000).pack(pady=5)
    text = tk.Text(root, font=("Sans", -20), bg="#22252b", fg=TEXT, wrap="word")
    text.pack(fill="both", expand=True, padx=30, pady=10)
    i = 0
    while i < len(d["detail"]):
        r = d["detail"][i]
        text.insert("end", "%d. %s\n" % (i + 1, r["statement"]))
        text.insert("end", tr("   Tu respuesta: %s\n", "   Your answer: %s\n") % (
            r["answer"] or tr("(sin responder)", "(unanswered)")))
        text.insert("end", tr("   Puntaje: %.1f — %s\n\n", "   Score: %.1f — %s\n\n") % (r["score"], r["explanation"]))
        i = i + 1
    text.insert("end", tr("Patrones: %s\n", "Patterns: %s\n") % d.get("patterns_comment", ""))
    text.config(state="disabled")
    tk.Button(root, text=tr("Cerrar", "Close"), font=("Sans", -22, "bold"), bg=ACCENT, fg="black",
              command=root.destroy).pack(pady=15, ipadx=20)
    root.mainloop()


if __name__ == "__main__":
    # "preguntas" / "resultado" are the old Spanish names of "questions" / "result"
    if sys.argv[1] == "questions" or sys.argv[1] == "preguntas":
        show_questions(sys.argv[2], sys.argv[3])
    else:
        show_result(sys.argv[2])
