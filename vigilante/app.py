"""Vigilante: small desktop app (runs with the system python3, its Tk has real fonts).

Two modes:
  - Clase virtual : pick the subject and length, starts the class watcher now.
  - Estudiar      : lists the Super Productivity tasks tagged "estudio", you pick
                    one and a plan; the app starts that task in SP (opens SP if
                    needed) and the watcher follows the session.
While a session runs it shows the live status, and "Detener" stops it (recorded).

Launch: from the Hyprland launcher ("Vigilante"), or
    /usr/bin/python3 ~/Projects/anti-procrastinacion/vigilante/app.py
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
import tomllib
from tkinter import ttk

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)
sys.path.insert(0, AQUI)

from popup import ajustar_ventana  # noqa: E402
from vigilante import sp_cmd  # noqa: E402  (stdlib only)

PYTHON = os.path.join(RAIZ, ".venv", "bin", "python")
ESTADO = os.path.expanduser("~/.local/state/vigilante/estado_vigilante.json")
PREFERENCIAS = os.path.expanduser("~/.local/state/vigilante/preferencias.json")


def leer_preferencias():
    try:
        with open(PREFERENCIAS) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def leer_json(ruta):
    try:
        with open(ruta) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def guardar_preferencias(datos):
    """Merge with the saved ones (each switch saves only its own key)."""
    todo = leer_preferencias()
    todo.update(datos)
    os.makedirs(os.path.dirname(PREFERENCIAS), exist_ok=True)
    with open(PREFERENCIAS, "w") as f:
        json.dump(todo, f)
LOG = os.path.join(RAIZ, "sesiones", "app_ultimo.log")

FONDO = "#14161a"
PANEL = "#1d2026"
TEXTO = "#e8e8e8"
GRIS = "#8a8f98"
AZUL = "#4da3ff"
ROJO = "#ff5a5a"
VERDE = "#3ecf8e"


def cargar_config():
    ruta = "/etc/anti-procrastinacion/config.toml"
    if not os.path.exists(ruta):
        ruta = os.path.join(RAIZ, "config.toml")
    with open(ruta, "rb") as f:
        return tomllib.load(f)


def leer_estado():
    """Status written by the watcher, or None if no watcher is alive."""
    try:
        with open(ESTADO) as f:
            d = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    pid = d.get("pid", 0)
    vivo = False
    if pid:
        try:
            os.kill(pid, 0)
            vivo = True
        except OSError:
            vivo = False
    if not vivo or d.get("estado") == "terminado":
        return None
    return d


def sp_abierto():
    r = subprocess.run(["pgrep", "-f", "[s]uper-productivity/app.asar|/usr/bin/super-productivity|electron.*super-pro"],
                       capture_output=True)
    return r.returncode == 0


class App:
    def __init__(self):
        self.cfg = cargar_config()
        self.proceso = None
        self.tareas = []          # (id, title shown) of study tasks
        self.confirmar = False    # "Detener" needs two clicks

        self.raiz = tk.Tk(className="vigilante-app")
        self.raiz.title("Vigilante")
        self.raiz.configure(bg=FONDO)
        threading.Thread(target=ajustar_ventana, args=("vigilante-app", 900, 880, False), daemon=True).start()

        estilo = ttk.Style()
        estilo.theme_use("clam")
        estilo.configure("TCombobox", fieldbackground=PANEL, background=PANEL, foreground=TEXTO)

        tk.Label(self.raiz, text="👁  Vigilante", bg=FONDO, fg=AZUL, font=("Sans", -38, "bold")).pack(pady=(20, 4))
        self.lbl_estado = tk.Label(self.raiz, text="", bg=FONDO, fg=GRIS, font=("Sans", -20), wraplength=840,
                                   justify="center")
        self.lbl_estado.pack(pady=(0, 4))
        # Daily plan progress (written every minute by the bitácora service)
        self.lbl_plan = tk.Label(self.raiz, text="", bg=FONDO, fg=GRIS, font=("Sans", -19, "bold"))
        self.lbl_plan.pack(pady=(0, 10))

        # Mode buttons
        modos = tk.Frame(self.raiz, bg=FONDO)
        modos.pack(pady=6)
        self.btn_clase = tk.Button(modos, text="🎓  Clase virtual", font=("Sans", -24, "bold"), width=16,
                                   bg=PANEL, fg=TEXTO, command=lambda: self.mostrar("clase"))
        self.btn_clase.pack(side="left", padx=8, ipady=8)
        self.btn_estudio = tk.Button(modos, text="📚  Estudiar", font=("Sans", -24, "bold"), width=16,
                                     bg=PANEL, fg=TEXTO, command=lambda: self.mostrar("estudio"))
        self.btn_estudio.pack(side="left", padx=8, ipady=8)
        self.btn_plan = tk.Button(modos, text="📅  Plan", font=("Sans", -24, "bold"), width=9,
                                  bg=PANEL, fg=TEXTO, command=lambda: self.mostrar("plan"))
        self.btn_plan.pack(side="left", padx=8, ipady=8)

        self.inicio_proceso = 0.0
        self.pausar_espera = False   # True while the class watcher runs (no SP waiting watcher)

        # Evaluation at the end: on/off (read by the watcher when the session ends)
        self.evaluacion = tk.BooleanVar(value=leer_preferencias().get("evaluacion", True))
        self.evaluacion.trace_add("write", lambda *a: guardar_preferencias({"evaluacion": self.evaluacion.get()}))
        # End-of-session audit (a big model reviews the logs and tunes the system), and with Opus or Sonnet
        prefs = leer_preferencias()
        self.auditoria = tk.BooleanVar(value=prefs.get("auditoria", True))
        self.auditoria.trace_add("write", lambda *a: guardar_preferencias({"auditoria": self.auditoria.get()}))
        self.auditoria_opus = tk.BooleanVar(value=prefs.get("auditoria_opus", False))
        self.auditoria_opus.trace_add("write",
                                      lambda *a: guardar_preferencias({"auditoria_opus": self.auditoria_opus.get()}))

        self.cuerpo = tk.Frame(self.raiz, bg=FONDO)
        self.cuerpo.pack(fill="both", expand=True, padx=30, pady=10)
        self.armar_clase()
        self.armar_estudio()
        self.armar_corriendo()
        self.armar_plan()

        self.mostrar("plan" if "--plan" in sys.argv else "estudio")
        self.asegurar_espera()
        self.actualizar()
        self.raiz.mainloop()

    # ------------------------------------------------------------------ panels
    def titulo(self, padre, texto):
        tk.Label(padre, text=texto, bg=FONDO, fg=TEXTO, font=("Sans", -22, "bold")).pack(anchor="w", pady=(10, 4))

    def armar_clase(self):
        f = tk.Frame(self.cuerpo, bg=FONDO)
        self.f_clase = f
        self.titulo(f, "Materia")
        materias = [c["materia"] for c in self.cfg.get("clases", [])]
        self.cb_materia = ttk.Combobox(f, values=materias, font=("Sans", -22))
        if materias:
            self.cb_materia.set(materias[0])
        self.cb_materia.pack(fill="x")
        self.titulo(f, "De qué trata (opcional)")
        self.en_desc = tk.Entry(f, font=("Sans", -20), bg=PANEL, fg=TEXTO, insertbackground=TEXTO)
        self.en_desc.pack(fill="x")
        self.titulo(f, "Duración (minutos)")
        self.sp_minutos = tk.Spinbox(f, from_=10, to=300, increment=10, font=("Sans", -24), width=6,
                                     bg=PANEL, fg=TEXTO, buttonbackground=PANEL, insertbackground=TEXTO)
        self.sp_minutos.delete(0, "end")
        self.sp_minutos.insert(0, "120")
        self.sp_minutos.pack(anchor="w")
        self.switch_evaluacion(f)
        tk.Button(f, text="Empezar la clase", font=("Sans", -24, "bold"), bg=AZUL, fg="black",
                  command=self.empezar_clase).pack(pady=25, ipadx=20, ipady=8)

    def armar_estudio(self):
        f = tk.Frame(self.cuerpo, bg=FONDO)
        self.f_estudio = f
        fila = tk.Frame(f, bg=FONDO)
        fila.pack(fill="x")
        tk.Label(fila, text="Tarea (etiqueta \"estudio\")", bg=FONDO, fg=TEXTO,
                 font=("Sans", -22, "bold")).pack(side="left", pady=(10, 4))
        tk.Button(fila, text="↻", font=("Sans", -20), bg=PANEL, fg=TEXTO,
                  command=self.cargar_tareas).pack(side="right")
        # exportselection=False: the selection is not lost when clicking other widgets
        self.lista = tk.Listbox(f, font=("Sans", -20), height=9, bg=PANEL, fg=TEXTO, selectbackground=AZUL,
                                selectforeground="black", activestyle="none", highlightthickness=0,
                                exportselection=False)
        self.lista.pack(fill="both", expand=True)

        self.titulo(f, "¿Cuánto vas a estudiar?")
        self.plan = tk.StringVar(value='{"tipo": "pomodoro", "cantidad": 1}')
        opciones = tk.Frame(f, bg=FONDO)
        opciones.pack(anchor="w")
        valores = [("🍅 1", '{"tipo": "pomodoro", "cantidad": 1}'), ("🍅 2", '{"tipo": "pomodoro", "cantidad": 2}'),
                   ("🍅 4", '{"tipo": "pomodoro", "cantidad": 4}'), ("🌊 20′", '{"tipo": "flow", "minutos": 20}'),
                   ("🌊 45′", '{"tipo": "flow", "minutos": 45}'), ("🌊 90′", '{"tipo": "flow", "minutos": 90}')]
        for texto, valor in valores:
            tk.Radiobutton(opciones, text=texto, variable=self.plan, value=valor, indicatoron=False, width=6,
                           font=("Sans", -20, "bold"), bg=PANEL, fg=TEXTO, selectcolor=AZUL,
                           activebackground=AZUL).pack(side="left", padx=3, ipady=4)
        tk.Label(opciones, text="  otro:", bg=FONDO, fg=TEXTO, font=("Sans", -20)).pack(side="left")
        self.en_otro = tk.Entry(opciones, width=4, font=("Sans", -20), bg=PANEL, fg=TEXTO, insertbackground=TEXTO)
        self.en_otro.pack(side="left")
        tk.Label(opciones, text="min", bg=FONDO, fg=TEXTO, font=("Sans", -20)).pack(side="left")

        self.switch_evaluacion(f)
        botones = tk.Frame(f, bg=FONDO)
        botones.pack(anchor="w", pady=(10, 0))
        tk.Button(botones, text="📸  Sesión de fotos", font=("Sans", -18), bg=PANEL,
                  fg=TEXTO, command=self.sesion_fotos).pack(side="left", padx=(0, 10))
        tk.Button(botones, text="📊  Mi día", font=("Sans", -18), bg=PANEL,
                  fg=TEXTO, command=self.mi_dia).pack(side="left")
        tk.Button(f, text="Empezar a estudiar", font=("Sans", -24, "bold"), bg=VERDE, fg="black",
                  command=self.empezar_estudio).pack(pady=20, ipadx=20, ipady=8)

    def switch_evaluacion(self, padre):
        fila = tk.Frame(padre, bg=FONDO)
        fila.pack(anchor="w", pady=(12, 0))
        opciones = ((self.evaluacion, "Evaluación al final"),
                    (self.auditoria, "Auditoría al final"),
                    (self.auditoria_opus, "con Opus (más caro)"))
        for var, texto in opciones:
            tk.Checkbutton(fila, text=texto, variable=var, font=("Sans", -19), bg=FONDO, fg=TEXTO,
                           selectcolor=PANEL, activebackground=FONDO,
                           activeforeground=TEXTO).pack(side="left", padx=(0, 14))

    def armar_corriendo(self):
        f = tk.Frame(self.cuerpo, bg=FONDO)
        self.f_corriendo = f
        # Trust bar: low trust = Claude reviews more often
        fila = tk.Frame(f, bg=FONDO)
        fila.pack(fill="x", pady=(0, 10))
        tk.Label(fila, text="Confianza", bg=FONDO, fg=TEXTO, font=("Sans", -20, "bold")).pack(side="left")
        self.barra = tk.Canvas(fila, height=26, bg=PANEL, highlightthickness=0)
        self.barra.pack(side="left", fill="x", expand=True, padx=12)
        self.lbl_confianza = tk.Label(fila, text="", bg=FONDO, fg=TEXTO, font=("Sans", -20, "bold"), width=5)
        self.lbl_confianza.pack(side="left")
        self.lbl_detalle = tk.Label(f, text="", bg=PANEL, fg=TEXTO, font=("Sans", -20), justify="left",
                                    anchor="nw", wraplength=800, padx=16, pady=14)
        self.lbl_detalle.pack(fill="both", expand=True)
        self.switch_evaluacion(f)
        self.btn_detener = tk.Button(f, text="Detener", font=("Sans", -22, "bold"), bg=PANEL, fg=ROJO,
                                     command=self.detener)
        self.btn_detener.pack(pady=15, ipadx=20, ipady=6)

    def mostrar(self, cual):
        for fr in (self.f_clase, self.f_estudio, self.f_corriendo, self.f_plan):
            fr.pack_forget()
        self.btn_plan.config(bg=AZUL if cual == "plan" else PANEL, fg="black" if cual == "plan" else TEXTO)
        self.btn_clase.config(bg=AZUL if cual == "clase" else PANEL, fg="black" if cual == "clase" else TEXTO)
        self.btn_estudio.config(bg=AZUL if cual == "estudio" else PANEL, fg="black" if cual == "estudio" else TEXTO)
        if cual == "clase":
            self.f_clase.pack(fill="both", expand=True)
        elif cual == "estudio":
            self.f_estudio.pack(fill="both", expand=True)
            if not self.tareas:
                self.cargar_tareas()
        elif cual == "plan":
            self.f_plan.pack(fill="both", expand=True)
            self.refrescar_plan()
        else:
            self.f_corriendo.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ actions
    def lanzar(self, args):
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        salida = open(LOG, "a")
        self.proceso = subprocess.Popen([PYTHON, "-m", "vigilante"] + args, cwd=RAIZ, stdout=salida,
                                        stderr=subprocess.STDOUT, start_new_session=True)
        self.confirmar = False
        self.inicio_proceso = time.time()

    def asegurar_espera(self):
        """With the app open there is always a watcher waiting for SP study sessions,
        so starting a task from SP itself is also caught."""
        if leer_estado() is None and (self.proceso is None or self.proceso.poll() is not None):
            self.lanzar(["--solo-sp"])

    def parar_vigilante(self):
        d = leer_estado()
        pid = d.get("pid", 0) if d else 0
        if not pid and self.proceso is not None and self.proceso.poll() is None:
            pid = self.proceso.pid
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        # Wait until it finished (max 15 s)
        limite = time.time() + 15
        while time.time() < limite and leer_estado() is not None:
            time.sleep(0.3)

    def empezar_clase(self):
        materia = self.cb_materia.get().strip()
        if not materia:
            self.lbl_estado.config(text="Elegí o escribí la materia.", fg=ROJO)
            return
        minutos = self.sp_minutos.get().strip()
        if not minutos.isdigit():
            minutos = "120"
        # The waiting SP watcher gives way to the class watcher
        self.pausar_espera = True
        self.parar_vigilante()
        self.lanzar(["--clase", materia, "--minutos", minutos, "--descripcion", self.en_desc.get().strip()])
        self.mostrar("corriendo")

    def cargar_tareas(self):
        self.lista.delete(0, "end")
        self.lista.insert("end", "  Cargando tareas de Super Productivity...")
        threading.Thread(target=self._cargar_tareas, daemon=True).start()

    def _cargar_tareas(self):
        if not sp_abierto():
            self.raiz.after(0, lambda: self._mostrar_lista([], "Abriendo Super Productivity..."))
            subprocess.Popen(["super-productivity"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            time.sleep(8)
        datos = None
        intento = 0
        while datos is None and intento < 3:
            datos = sp_cmd.exportar()
            intento = intento + 1
        if datos is None:
            self.raiz.after(0, lambda: self._mostrar_lista([], "Super Productivity no responde (¿plugin activo?)."))
            return
        self.datos_sp = datos
        por_id = {}
        for t in datos["tareas"]:
            por_id[t["id"]] = t
        filas = []
        for t in datos["tareas"]:
            if t["hecha"]:
                continue
            etiquetas = t["etiquetas"]
            padre = por_id.get(t["padre"]) if t["padre"] else None
            if padre:
                etiquetas = etiquetas + padre["etiquetas"]
            if "estudio" not in etiquetas:
                continue
            if padre:
                filas.append((t["id"], "      ↳ " + t["titulo"]))
            else:
                filas.append((t["id"], "%s   [%s]" % (t["titulo"], t["proyecto"])))
        # Parents first, each followed by its subtasks
        orden = []
        for t in datos["tareas"]:
            if not t["padre"]:
                for f in filas:
                    if f[0] == t["id"]:
                        orden.append(f)
                for f in filas:
                    hijo = por_id.get(f[0])
                    if hijo and hijo["padre"] == t["id"]:
                        orden.append(f)
        self.raiz.after(0, lambda: self._mostrar_lista(orden, ""))

    def _mostrar_lista(self, filas, aviso):
        self.tareas = filas
        self.lista.delete(0, "end")
        if aviso:
            self.lista.insert("end", "  " + aviso)
        for _, texto in filas:
            self.lista.insert("end", texto)
        if filas:
            self.lista.selection_set(0)

    def empezar_estudio(self):
        sel = self.lista.curselection()
        if not sel or not self.tareas or sel[0] >= len(self.tareas):
            self.lbl_estado.config(text="Elegí una tarea de la lista.", fg=ROJO)
            return
        tarea_id = self.tareas[sel[0]][0]
        plan = self.plan.get()
        otro = self.en_otro.get().strip()
        if otro.isdigit() and 1 <= int(otro) <= 300:
            plan = json.dumps({"tipo": "flow", "minutos": int(otro)})
        # The waiting watcher picks this plan (no popup), then SP starts the task
        os.makedirs(os.path.dirname(ESTADO), exist_ok=True)
        with open(os.path.join(os.path.dirname(ESTADO), "plan_pedido.json"), "w") as f:
            json.dump({"ts": time.time(), "plan": json.loads(plan)}, f)
        self.asegurar_espera()
        self.plan_elegido = plan
        self.lbl_estado.config(text="Arrancando el foco en Super Productivity...", fg=AZUL)
        threading.Thread(target=self._arrancar_tarea, args=(tarea_id,), daemon=True).start()

    def _arrancar_tarea(self, tarea_id):
        # A parent task with subtasks: time goes to its "General" subtask (created if missing);
        # at the end the watcher splits it among the subtasks
        objetivo = tarea_id
        datos = getattr(self, "datos_sp", None)
        if datos:
            hijas = [t for t in datos["tareas"] if t["padre"] == tarea_id]
            if hijas:
                general = [t for t in hijas if t["titulo"] == "General"]
                if general:
                    objetivo = general[0]["id"]
                else:
                    r = sp_cmd.enviar([{"op": "addTask", "title": "General", "padre": tarea_id,
                                        "notes": "Tiempo de estudio general. Al terminar, el vigilante lo reparte "
                                                 "entre las subtareas."}], espera=20)
                    if r and r[0].get("ok"):
                        objetivo = r[0]["resultado"]
        # Start the task's time tracking in SP (SP does not let plugins drive its focus timer).
        # Release the current task first, so SP reports a fresh play even if it was already active.
        r = sp_cmd.enviar([{"op": "startTask", "taskId": None},
                           {"op": "startTask", "taskId": objetivo}], espera=20)
        if r is None or not r[-1].get("ok"):
            self.raiz.after(0, lambda: self.lbl_estado.config(
                text="Super Productivity no respondió: dale play a la tarea a mano.", fg=ROJO))
            return
        # Then open SP's focus screen (shortcut F) with the running task, for its timer
        time.sleep(1)
        ventanas = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True).stdout)
        for v in ventanas:
            if v.get("class") == "superproductivity":
                w = 'window = "address:%s"' % v["address"]
                subprocess.run(["hyprctl", "dispatch", "hl.dsp.focus({ %s })" % w], capture_output=True)
                subprocess.run(["hyprctl", "dispatch", 'hl.dsp.send_shortcut({ mods = "", key = "F", %s })' % w],
                               capture_output=True)

    def mi_dia(self):
        """Today's activity summary (bitácora) in a small window."""
        r = subprocess.run([PYTHON, "-m", "vigilante.bitacora", "hoy"], cwd=RAIZ, capture_output=True, text=True)
        texto = r.stdout or "Todavía no hay datos de hoy (¿está corriendo la bitácora?)."
        v = tk.Toplevel(self.raiz)
        v.title("Mi día")
        v.configure(bg=FONDO)
        caja = tk.Text(v, font=("Monospace", -16), bg=PANEL, fg=TEXTO, wrap="none", width=96, height=34)
        caja.pack(fill="both", expand=True, padx=12, pady=12)
        caja.insert("1.0", texto.replace("```", "").replace("| ---", "|----"))
        caja.config(state="disabled")

    def sesion_fotos(self):
        """Guided photo session (popups tell you when to use the phone). Not during a session."""
        d = leer_estado()
        if d is not None and d.get("materia"):
            self.lbl_estado.config(text="Terminá la sesión antes de sacar fotos (la cámara está en uso).", fg=ROJO)
            return
        subprocess.Popen([PYTHON, "-m", "vigilante.aprendizaje", "sesion"], cwd=RAIZ,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.lbl_estado.config(text="📸 Sesión de fotos: seguí los carteles (~1 min). Te aviso al terminar.", fg=AZUL)

    def detener(self):
        if not self.confirmar:
            self.confirmar = True
            self.btn_detener.config(text="¿Seguro? Queda registrado en el reporte", bg=ROJO, fg="black")
            self.raiz.after(5000, self._cancelar_confirmacion)
            return
        threading.Thread(target=self.parar_vigilante, daemon=True).start()
        self._cancelar_confirmacion()

    def _cancelar_confirmacion(self):
        self.confirmar = False
        self.btn_detener.config(text="Detener", bg=PANEL, fg=ROJO)

    # ------------------------------------------------------------------ status
    def dibujar_confianza(self, c):
        self.barra.update_idletasks()
        ancho = max(10, self.barra.winfo_width())
        color = VERDE
        if c < 0.67:
            color = "#ffae00"
        if c < 0.34:
            color = ROJO
        self.barra.delete("all")
        self.barra.create_rectangle(0, 0, int(ancho * c), 26, fill=color, width=0)
        self.lbl_confianza.config(text="%d%%" % round(c * 100), fg=color)

    # ------------------------------------------------------------------ plan tab
    def armar_plan(self):
        f = tk.Frame(self.cuerpo, bg=FONDO)
        self.f_plan = f
        self.lbl_plan_hoy = tk.Label(f, text="", bg=PANEL, fg=TEXTO, font=("Sans", -19), justify="left",
                                     anchor="nw", wraplength=800, padx=14, pady=10)
        self.lbl_plan_hoy.pack(fill="x")

        tk.Label(f, text="Objetivo de estudio verificado por día (minutos)", bg=FONDO, fg=TEXTO,
                 font=("Sans", -20, "bold")).pack(anchor="w", pady=(12, 4))
        fila = tk.Frame(f, bg=FONDO)
        fila.pack(anchor="w")
        self.spins = {}
        nombres = [("lunes", "Lun"), ("martes", "Mar"), ("miercoles", "Mié"), ("jueves", "Jue"),
                   ("viernes", "Vie"), ("sabado", "Sáb"), ("domingo", "Dom")]
        for clave, corto in nombres:
            col = tk.Frame(fila, bg=FONDO)
            col.pack(side="left", padx=4)
            tk.Label(col, text=corto, bg=FONDO, fg=GRIS, font=("Sans", -17)).pack()
            sp = tk.Spinbox(col, from_=0, to=480, increment=15, width=4, font=("Sans", -20), bg=PANEL, fg=TEXTO,
                            buttonbackground=PANEL, insertbackground=TEXTO, justify="center")
            sp.pack()
            self.spins[clave] = sp
        tk.Button(fila, text="Guardar", font=("Sans", -18, "bold"), bg=AZUL, fg="black",
                  command=self.guardar_objetivos).pack(side="left", padx=(14, 0), ipady=4)
        self.lbl_plan_aviso = tk.Label(f, text="Se puede subir, no bajar (lo pediste así). Los cambios quedan "
                                              "registrados y Claude los evalúa cada 3 días.",
                                       bg=FONDO, fg=GRIS, font=("Sans", -16), wraplength=820, justify="left")
        self.lbl_plan_aviso.pack(anchor="w", pady=(4, 8))

        self.txt_plan = tk.Text(f, font=("Monospace", -15), bg=PANEL, fg=TEXTO, height=14, wrap="word",
                                highlightthickness=0)
        self.txt_plan.pack(fill="both", expand=True)

    def _config_plan(self):
        """Effective daily targets: config.toml + config.local.toml + targets raised in the app."""
        objetivos = dict(self.cfg.get("plan_diario", {}).get("objetivo_min", {}))
        local = os.path.join(RAIZ, "config.local.toml")
        if os.path.exists(local):
            with open(local, "rb") as fh:
                objetivos.update(tomllib.load(fh).get("plan_diario", {}).get("objetivo_min", {}))
        app = leer_json(os.path.expanduser("~/.local/share/vigilante/plan_config.json")) or {}
        for k, v in app.get("objetivo_min", {}).items():
            objetivos[k] = max(objetivos.get(k, 0), int(v))
        return objetivos

    def guardar_objetivos(self):
        actuales = self._config_plan()
        nuevos = {}
        for clave, sp in self.spins.items():
            texto = sp.get().strip()
            if not texto.isdigit():
                self.lbl_plan_aviso.config(text="Poné números enteros de minutos.", fg=ROJO)
                return
            valor = int(texto)
            if valor < actuales.get(clave, 0):
                self.lbl_plan_aviso.config(text="No se puede bajar %s de %d min (lo pediste así). Si fue una "
                                                "excepción real, Claude lo tiene en cuenta en su evaluación."
                                                % (clave, actuales.get(clave, 0)), fg=ROJO)
                return
            nuevos[clave] = valor
        ruta = os.path.expanduser("~/.local/share/vigilante/plan_config.json")
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "w") as fh:
            json.dump({"objetivo_min": nuevos, "ts": int(time.time())}, fh)
        self.lbl_plan_aviso.config(text="Guardado. Rige desde ahora (el plan se recalcula en ~1 min).", fg=VERDE)
        self.refrescar_plan()

    def refrescar_plan(self):
        objetivos = self._config_plan()
        for clave, sp in self.spins.items():
            sp.delete(0, "end")
            sp.insert(0, str(objetivos.get(clave, 0)))
        pcfg = self.cfg.get("plan_diario", {})
        desde = pcfg.get("desde", "2000-01-01")
        hoy = time.strftime("%Y-%m-%d")
        h = leer_json(os.path.expanduser("~/.local/state/vigilante/plan_hoy.json")) or {}
        lineas = []
        if hoy < desde:
            lineas.append("📅 El plan empieza a exigir el %s. Hoy es libre (no suma ni genera deuda)." % desde)
        elif h.get("fecha") == hoy and h.get("objetivo", 0) > 0:
            estado = "cumplido ✅" if h["hecho"] >= h["objetivo"] else (
                "al día 🟡" if h["hecho"] >= h.get("esperado", 0) else "atrasado 🔴")
            lineas.append("Hoy: %d / %d min de estudio verificado — %s" % (h["hecho"], h["objetivo"], estado))
            lineas.append("A esta hora deberías llevar ~%d · deuda incluida %d · límite %s · racha %d" % (
                h.get("esperado", 0), h.get("deuda", 0), h.get("limite", ""), h.get("racha", 0)))
        else:
            lineas.append("Hoy: libre (sin objetivo para este día).")
        lineas.append("Horario del plan: %s a %s. Solo cuenta lo que el vigilante te vio estudiar." % (
            pcfg.get("hora_inicio", "10:00"), pcfg.get("hora_limite", "22:00")))
        self.lbl_plan_hoy.config(text="\n".join(lineas))

        t = []
        t.append("TAREAS DE ESTUDIO DE HOY (Super Productivity)")
        tareas = h.get("tareas") or []
        if tareas:
            for x in tareas:
                marca = "✔" if x["estimado"] and x["hecho"] >= x["estimado"] else "·"
                t.append("  %s %-46s %3d / %3d min" % (marca, x["titulo"][:46], x["hecho"], x["estimado"]))
        else:
            t.append("  (ninguna) — en SP poné la tarea en Today con etiqueta 'estudio' y una estimación.")
            t.append("  Las tareas repetitivas también sirven: ponele la etiqueta y la estimación en su repetición.")
        hist = leer_json(os.path.expanduser("~/.local/share/vigilante/plan_diario.json")) or {}
        dias = sorted((hist.get("dias") or {}).items())[-7:]
        t.append("")
        t.append("ÚLTIMOS DÍAS")
        if dias:
            for fecha, d in dias:
                t.append("  %s  %3d / %3d min  %-12s deuda→%d  racha %d" % (
                    fecha, d["hecho"], d["objetivo"], d["resultado"], d["deuda_salida"], d["racha"]))
        else:
            t.append("  (todavía no hay días cerrados)")
        t.append("  Deuda actual para el próximo día: %d min" % hist.get("deuda_min", 0))
        ev = leer_json(os.path.expanduser("~/.local/share/vigilante/evaluaciones/ultima.json"))
        t.append("")
        t.append("EVALUACIÓN DE CLAUDE (cada 3 días)")
        if ev:
            t.append("  %s: %s/10 · honestidad %s · piso %d min por día hábil" % (
                ev["fecha"], ev["nota"], ev["honestidad"], ev["piso_min_diario"]))
            t.append("  " + ev.get("mensaje", "")[:300])
        else:
            t.append("  Todavía no hubo. La primera llega cuando haya 3 días de plan cerrados.")
        self.txt_plan.config(state="normal")
        self.txt_plan.delete("1.0", "end")
        self.txt_plan.insert("1.0", "\n".join(t))
        self.txt_plan.config(state="disabled")

    def mostrar_plan(self):
        try:
            with open(os.path.expanduser("~/.local/state/vigilante/plan_hoy.json")) as f:
                p = json.load(f)
        except (OSError, json.JSONDecodeError):
            self.lbl_plan.config(text="")
            return
        desde = self.cfg.get("plan_diario", {}).get("desde", "2000-01-01")
        if time.strftime("%Y-%m-%d") < desde:
            d = desde.split("-")
            self.lbl_plan.config(text="Plan diario: empieza el %s/%s (ver pestaña 📅 Plan)" % (d[2], d[1]), fg=GRIS)
            return
        if p.get("fecha") != time.strftime("%Y-%m-%d") or p.get("objetivo", 0) <= 0:
            self.lbl_plan.config(text="Plan de hoy: libre (sin objetivo para este día)", fg=GRIS)
            return
        texto = "Plan de hoy: %d / %d min" % (p["hecho"], p["objetivo"])
        if p.get("deuda"):
            texto = texto + " · deuda %d" % p["deuda"]
        if p.get("racha"):
            texto = texto + " · racha %d 🔥" % p["racha"]
        color = VERDE
        if p["hecho"] < p["objetivo"]:
            color = ROJO if p["hecho"] < p.get("esperado", 0) else "#ffae00"
        self.lbl_plan.config(text=texto, fg=color)

    def actualizar(self):
        self.mostrar_plan()
        if self.f_plan.winfo_ismapped() and int(time.time()) % 30 == 0:
            self.refrescar_plan()
        d = leer_estado()
        en_sesion = d is not None and bool(d.get("materia"))
        if en_sesion:
            if not self.f_corriendo.winfo_ismapped() and not self.f_plan.winfo_ismapped():
                self.mostrar("corriendo")
            estado = d.get("estado", "")
            iconos = {"vigilando": "🔴 Vigilando", "pausa": "⏸ Pausa", "descanso": "☕ Descanso"}
            self.lbl_estado.config(text=iconos.get(estado, estado), fg=ROJO if estado == "vigilando" else AZUL)
            lineas = []
            modo = "Clase virtual" if d.get("modo") == "horario" else "Estudio (Super Productivity)"
            lineas.append("%s: %s   (desde %s)" % (modo, d["materia"], d.get("inicio", "")))
            if d.get("plan"):
                lineas.append(d["plan"])
            if d.get("ultimo"):
                lineas.append("Última revisión: " + d["ultimo"])
            # The next review time is NOT shown: it would tell you when to hide the phone
            lineas.append("Reincidencias: %d" % d.get("reincidencias", 0))
            local = d.get("local") or {}
            if local:
                if "p_celular" in local:
                    lineas.append("Detector local: %d persona(s) · celular en uso %d%% (filtro aprendido) · %d ms" % (
                        local.get("personas", 0), round(local["p_celular"] * 100), local.get("ms", 0)))
                else:
                    lineas.append("Detector local: %d persona(s) · celular %.2f · %d ms" % (
                        local.get("personas", 0), local.get("celular", 0.0), local.get("ms", 0)))
            self.dibujar_confianza(d.get("confianza", 1.0))
            self.lbl_detalle.config(text="\n\n".join(lineas))
        else:
            if self.f_corriendo.winfo_ismapped():
                self.mostrar("estudio")
                self.lbl_estado.config(text="Sesión terminada. El reporte quedó en sesiones/.", fg=VERDE)
                self.pausar_espera = False
            elif d is not None and d.get("estado") == "esperando":
                if self.lbl_estado.cget("fg") != ROJO:
                    self.lbl_estado.config(text="⏳ Esperando: arrancá una tarea de estudio (acá o en Super "
                                                "Productivity)", fg=GRIS)
            elif time.time() - self.inicio_proceso > 6:
                self.lbl_estado.config(text="Vigilante apagado", fg=GRIS)
            # Keep a watcher waiting while the app is open (not during a class start)
            if not self.pausar_espera and time.time() - self.inicio_proceso > 6:
                self.asegurar_espera()
        self.raiz.after(1000, self.actualizar)


if __name__ == "__main__":
    App()
