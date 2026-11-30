"""Strong popup window: big, centered, floating, pinned (visible on every workspace).

Runs as its own process so the watcher loop never blocks:
    python -m vigilante.popup <nivel> <titulo> <mensaje>
nivel 1 = orange warning, 2 = red, 3 = red + shaking.
The button only unlocks after a few seconds, so you have to read it.
"""

import subprocess
import sys
import threading
import time
import tkinter as tk

CLASE = "vigilante-popup"


def ajustar_ventana(clase=CLASE, ancho=1200, alto=560, fijar=True):
    """Ask Hyprland to float, resize, center, pin and focus our window (Lua dispatch syntax)."""
    direccion = ""
    intentos = 0
    while True:
        out = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True).stdout
        if clase in out.lower():
            import json
            for c in json.loads(out):
                if c.get("class", "").lower() == clase:
                    direccion = c["address"]
        intentos = intentos + 1
        if direccion or intentos > 20:
            break
        time.sleep(0.1)
    if not direccion:
        return
    w = 'window = "address:%s"' % direccion
    ordenes = ["hl.dsp.window.float({ %s })" % w,
               "hl.dsp.window.resize({ %s, x = %d, y = %d })" % (w, ancho, alto),
               "hl.dsp.window.center({ %s })" % w]
    if fijar:
        ordenes.append("hl.dsp.window.pin({ %s })" % w)
    ordenes.append("hl.dsp.focus({ %s })" % w)
    for d in ordenes:
        subprocess.run(["hyprctl", "dispatch", d], capture_output=True)


def mostrar(nivel, titulo, mensaje, segundos_bloqueo=5):
    colores = {1: ("#2b1a00", "#ffae00"), 2: ("#2b0000", "#ff3b3b"), 3: ("#3a0000", "#ff1a1a")}
    fondo, acento = colores.get(nivel, colores[2])

    raiz = tk.Tk(className=CLASE)
    raiz.title("VIGILANTE")
    raiz.configure(bg=fondo)
    raiz.attributes("-topmost", True)
    # Closing with the window manager does nothing: you have to press the button
    raiz.protocol("WM_DELETE_WINDOW", lambda: None)

    tk.Label(raiz, text=titulo, bg=fondo, fg=acento,
             font=("Sans", -64, "bold")).pack(pady=(30, 10))
    tk.Label(raiz, text=mensaje, bg=fondo, fg="white", font=("Sans", -32),
             wraplength=1100, justify="center").pack(padx=30, pady=10, expand=True)
    boton = tk.Button(raiz, text="Esperá %d s..." % segundos_bloqueo, state="disabled",
                      font=("Sans", -30, "bold"), bg=acento, fg="black",
                      activebackground="white", command=raiz.destroy)
    boton.pack(pady=(10, 30), ipadx=20, ipady=6)

    def cuenta(n):
        if n <= 0:
            boton.config(text="Vuelvo a la clase", state="normal")
        else:
            boton.config(text="Esperá %d s..." % n)
            raiz.after(1000, cuenta, n - 1)

    def temblar(i):
        # Level 3: shake the window a bit by changing the label padding
        if i < 12:
            raiz.configure(padx=(i % 2) * 14)
            raiz.after(60, temblar, i + 1)

    cuenta(segundos_bloqueo)
    if nivel >= 3:
        temblar(0)
    threading.Thread(target=ajustar_ventana, daemon=True).start()
    raiz.mainloop()


if __name__ == "__main__":
    nivel = 2
    titulo = "TE ESTOY VIENDO"
    mensaje = "Volvé a la clase."
    if len(sys.argv) > 1:
        nivel = int(sys.argv[1])
    if len(sys.argv) > 2:
        titulo = sys.argv[2]
    if len(sys.argv) > 3:
        mensaje = sys.argv[3]
    mostrar(nivel, titulo, mensaje)
