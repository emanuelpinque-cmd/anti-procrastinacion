"""Quiz window (runs with the system python3, its Tk has real fonts).

    python3 evaluacion_gui.py preguntas <entrada.json> <salida.json>
        Shows the questions one by one, writes the answers (list of strings).
    python3 evaluacion_gui.py resultado <correccion.json>
        Shows the grade and the explanation of each question.
"""

import json
import sys
import threading
import tkinter as tk

from popup import ajustar_ventana

FONDO = "#14161a"
TEXTO = "#e8e8e8"
ACENTO = "#4da3ff"


def ventana(titulo):
    raiz = tk.Tk(className="vigilante-evaluacion")
    raiz.title(titulo)
    raiz.configure(bg=FONDO)
    raiz.geometry("1100x700")
    raiz.attributes("-topmost", True)
    # Floating, centered, pinned and focused (same as the popup)
    threading.Thread(target=ajustar_ventana, args=("vigilante-evaluacion", 1100, 700, True),
                     daemon=True).start()
    return raiz


def preguntas(entrada, salida):
    with open(entrada) as f:
        lista = json.load(f)
    respuestas = []
    i = 0
    while i < len(lista):
        respuestas.append("")
        i = i + 1
    estado = {"i": 0}

    raiz = ventana("Evaluación de la clase")
    # Closing the window = giving up: answers stay empty (and that goes in the report)
    raiz.protocol("WM_DELETE_WINDOW", raiz.destroy)

    cab = tk.Label(raiz, bg=FONDO, fg=ACENTO, font=("Sans", -26, "bold"))
    cab.pack(pady=(25, 10))
    enun = tk.Label(raiz, bg=FONDO, fg=TEXTO, font=("Sans", -24), wraplength=1000, justify="left")
    enun.pack(padx=40, pady=10, anchor="w")
    marco = tk.Frame(raiz, bg=FONDO)
    marco.pack(fill="both", expand=True, padx=40)
    eleccion = tk.IntVar(value=-1)
    caja = tk.Text(marco, height=8, font=("Sans", -22), bg="#22252b", fg=TEXTO,
                   insertbackground=TEXTO, wrap="word")
    boton = tk.Button(raiz, font=("Sans", -24, "bold"), bg=ACENTO, fg="black")
    boton.pack(pady=25, ipadx=20, ipady=6)

    def mostrar():
        p = lista[estado["i"]]
        cab.config(text="Pregunta %d de %d" % (estado["i"] + 1, len(lista)))
        enun.config(text=p["enunciado"])
        for w in marco.winfo_children():
            w.pack_forget()
        eleccion.set(-1)
        caja.delete("1.0", "end")
        if p["tipo"] == "multiple":
            j = 0
            while j < len(p["opciones"]):
                tk.Radiobutton(marco, text=p["opciones"][j], variable=eleccion, value=j, bg=FONDO,
                               fg=TEXTO, selectcolor="#22252b", activebackground=FONDO,
                               font=("Sans", -22), wraplength=950, justify="left",
                               anchor="w").pack(fill="x", pady=6)
                j = j + 1
        else:
            caja.pack(fill="both", expand=True)
            caja.focus_set()
        if estado["i"] == len(lista) - 1:
            boton.config(text="Terminar")
        else:
            boton.config(text="Siguiente")

    def guardar_y_seguir():
        p = lista[estado["i"]]
        if p["tipo"] == "multiple":
            k = eleccion.get()
            if 0 <= k < len(p["opciones"]):
                respuestas[estado["i"]] = p["opciones"][k]
        else:
            respuestas[estado["i"]] = caja.get("1.0", "end").strip()
        estado["i"] = estado["i"] + 1
        if estado["i"] >= len(lista):
            raiz.destroy()
        else:
            mostrar()

    boton.config(command=guardar_y_seguir)
    mostrar()
    raiz.mainloop()
    with open(salida, "w") as f:
        json.dump(respuestas, f, ensure_ascii=False)


def resultado(entrada):
    with open(entrada) as f:
        d = json.load(f)
    raiz = ventana("Resultado de la evaluación")
    tk.Label(raiz, text="Nota: %s / 10" % d["nota"], bg=FONDO, fg=ACENTO,
             font=("Sans", -44, "bold")).pack(pady=(25, 5))
    tk.Label(raiz, text=d.get("comentario_nota", ""), bg=FONDO, fg=TEXTO, font=("Sans", -22),
             wraplength=1000).pack(pady=5)
    texto = tk.Text(raiz, font=("Sans", -20), bg="#22252b", fg=TEXTO, wrap="word")
    texto.pack(fill="both", expand=True, padx=30, pady=10)
    i = 0
    while i < len(d["detalle"]):
        r = d["detalle"][i]
        texto.insert("end", "%d. %s\n" % (i + 1, r["enunciado"]))
        texto.insert("end", "   Tu respuesta: %s\n" % (r["respuesta"] or "(sin responder)"))
        texto.insert("end", "   Puntaje: %.1f — %s\n\n" % (r["puntaje"], r["explicacion"]))
        i = i + 1
    texto.insert("end", "Patrones: %s\n" % d.get("comentario_patrones", ""))
    texto.config(state="disabled")
    tk.Button(raiz, text="Cerrar", font=("Sans", -22, "bold"), bg=ACENTO, fg="black",
              command=raiz.destroy).pack(pady=15, ipadx=20)
    raiz.mainloop()


if __name__ == "__main__":
    if sys.argv[1] == "preguntas":
        preguntas(sys.argv[2], sys.argv[3])
    else:
        resultado(sys.argv[2])
