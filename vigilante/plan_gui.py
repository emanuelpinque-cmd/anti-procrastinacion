"""Popup that asks how long you commit to study (runs with the system python3).

    python3 plan_gui.py inicio  "<tarea>"   -> asks the plan
    python3 plan_gui.py seguir  "<tarea>" "<lo que hizo>"  -> plan done: continue or stop

Prints one JSON line to stdout:
    {"tipo": "pomodoro", "cantidad": 2}   or   {"tipo": "flow", "minutos": 45}
    {"tipo": "terminar"}                   (only in "seguir")
If the window is closed, nothing is printed (the watcher uses its default).
"""

import json
import sys
import threading
import tkinter as tk

from popup import ajustar_ventana

FONDO = "#14161a"
TEXTO = "#e8e8e8"
ROJO = "#ff5a5a"
AZUL = "#4da3ff"
VERDE = "#3ecf8e"


def main():
    modo = sys.argv[1]
    tarea = ""
    if len(sys.argv) > 2:
        tarea = sys.argv[2]
    hecho = ""
    if len(sys.argv) > 3:
        hecho = sys.argv[3]
    eleccion = {"valor": None}

    raiz = tk.Tk(className="vigilante-plan")
    raiz.title("¿Cuánto vas a estudiar?")
    raiz.configure(bg=FONDO)
    raiz.attributes("-topmost", True)
    # Closing it does nothing: you have to choose
    raiz.protocol("WM_DELETE_WINDOW", lambda: None)
    threading.Thread(target=ajustar_ventana, args=("vigilante-plan", 1000, 440, True), daemon=True).start()

    titulo = "¿Cuánto vas a estudiar?"
    if modo == "seguir":
        titulo = "¡Cumpliste! ¿Seguís?"
    tk.Label(raiz, text=titulo, bg=FONDO, fg=AZUL, font=("Sans", -40, "bold")).pack(pady=(25, 5))
    sub = tarea
    if modo == "seguir" and hecho:
        sub = "%s — %s" % (tarea, hecho)
    tk.Label(raiz, text=sub, bg=FONDO, fg=TEXTO, font=("Sans", -22), wraplength=900).pack(pady=(0, 15))

    def elegir(valor):
        eleccion["valor"] = valor
        raiz.destroy()

    def fila(texto_titulo, opciones, color):
        marco = tk.Frame(raiz, bg=FONDO)
        marco.pack(pady=8)
        tk.Label(marco, text=texto_titulo, bg=FONDO, fg=color, font=("Sans", -22, "bold"),
                 width=12, anchor="e").pack(side="left", padx=10)
        for texto, valor in opciones:
            tk.Button(marco, text=texto, font=("Sans", -22, "bold"), bg="#22252b", fg=TEXTO,
                      activebackground=color, width=9,
                      command=lambda v=valor: elegir(v)).pack(side="left", padx=6, ipady=6)

    fila("Pomodoro", [("1  (25′)", {"tipo": "pomodoro", "cantidad": 1}),
                      ("2  (55′)", {"tipo": "pomodoro", "cantidad": 2}),
                      ("4  (2 h)", {"tipo": "pomodoro", "cantidad": 4})], ROJO)
    fila("Flow", [("20 min", {"tipo": "flow", "minutos": 20}),
                  ("45 min", {"tipo": "flow", "minutos": 45}),
                  ("90 min", {"tipo": "flow", "minutos": 90})], AZUL)

    otro = tk.Frame(raiz, bg=FONDO)
    otro.pack(pady=12)
    tk.Label(otro, text="Otro:", bg=FONDO, fg=TEXTO, font=("Sans", -22)).pack(side="left", padx=6)
    caja = tk.Entry(otro, width=5, font=("Sans", -24), bg="#22252b", fg=TEXTO, insertbackground=TEXTO,
                    justify="center")
    caja.pack(side="left")
    tk.Label(otro, text="min de flow", bg=FONDO, fg=TEXTO, font=("Sans", -22)).pack(side="left", padx=6)

    def otro_ok(evento=None):
        texto = caja.get().strip()
        if texto.isdigit() and 1 <= int(texto) <= 300:
            elegir({"tipo": "flow", "minutos": int(texto)})
        else:
            caja.config(bg="#5a1d1d")

    tk.Button(otro, text="OK", font=("Sans", -20, "bold"), bg=AZUL, fg="black",
              command=otro_ok).pack(side="left", padx=8)
    caja.bind("<Return>", otro_ok)

    if modo == "seguir":
        tk.Button(raiz, text="Terminar por hoy (evaluación)", font=("Sans", -22, "bold"), bg=VERDE,
                  fg="black", command=lambda: elegir({"tipo": "terminar"})).pack(pady=15, ipadx=15, ipady=6)

    raiz.mainloop()
    if eleccion["valor"] is not None:
        print(json.dumps(eleccion["valor"]))


if __name__ == "__main__":
    main()
