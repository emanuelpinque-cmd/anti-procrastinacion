"""Vigilante: small desktop app (runs with the system python3, its Tk has real fonts).

Two modes:
  - Virtual lesson : pick the subject and length, starts the lesson watcher now.
  - Study          : lists the Super Productivity tasks tagged "estudio", you pick
                     one and a plan; the app starts that task in SP (opens SP if
                     needed) and the watcher follows the session.
While a session runs it shows the live status, and "Stop" stops it (recorded).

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

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from popup import fit_window  # noqa: E402
from vigilante import compat, sp_cmd  # noqa: E402  (stdlib only)
from vigilante.i18n import tr  # noqa: E402

PYTHON = os.path.join(ROOT, ".venv", "bin", "python")
STATE_DIR = os.path.expanduser("~/.local/state/vigilante")
SHARE_DIR = os.path.expanduser("~/.local/share/vigilante")
STATE_FILE = os.path.join(STATE_DIR, "watcher_state.json")
PREFERENCES_FILE = os.path.join(STATE_DIR, "preferences.json")


def read_preferences():
    # compat reads the new file, or the old preferencias.json (upgraded to English keys)
    return compat.read_json(PREFERENCES_FILE, {})


def read_json(path):
    """JSON file by its NEW path (old Spanish file and keys are found/upgraded by compat)."""
    return compat.read_json(path, None)


def save_preferences(data):
    """Merge with the saved ones (each switch saves only its own key)."""
    everything = read_preferences()
    everything.update(data)
    os.makedirs(os.path.dirname(PREFERENCES_FILE), exist_ok=True)
    with open(PREFERENCES_FILE, "w") as f:
        json.dump(everything, f)
LOG = os.path.join(ROOT, "sessions", "app_last.log")

# Persisted weekday names are English; the Spanish UI keeps showing the Spanish ones
WEEKDAYS_ES = {"monday": "lunes", "tuesday": "martes", "wednesday": "miercoles", "thursday": "jueves",
               "friday": "viernes", "saturday": "sabado", "sunday": "domingo"}

BG = "#14161a"
PANEL = "#1d2026"
TEXT = "#e8e8e8"
GRAY = "#8a8f98"
BLUE = "#4da3ff"
RED = "#ff5a5a"
GREEN = "#3ecf8e"


def load_config():
    path = "/etc/anti-procrastinacion/config.toml"
    if not os.path.exists(path):
        path = os.path.join(ROOT, "config.toml")
    with open(path, "rb") as f:
        return compat.upgrade_config(tomllib.load(f))


def read_state():
    """Status written by the watcher, or None if no watcher is alive."""
    d = read_json(STATE_FILE)
    if d is None:
        return None
    pid = d.get("pid", 0)
    alive = False
    if pid:
        try:
            os.kill(pid, 0)
            alive = True
        except OSError:
            alive = False
    if not alive or d.get("state") == "finished":
        return None
    return d


def sp_is_open():
    r = subprocess.run(["pgrep", "-f", "[s]uper-productivity/app.asar|/usr/bin/super-productivity|electron.*super-pro"],
                       capture_output=True)
    return r.returncode == 0


class App:
    def __init__(self):
        self.cfg = load_config()
        self.process = None
        self.tasks = []           # (id, title shown) of study tasks
        self.confirm = False      # "Stop" needs two clicks

        self.root = tk.Tk(className="vigilante-app")
        self.root.title("Vigilante")
        self.root.configure(bg=BG)
        threading.Thread(target=fit_window, args=("vigilante-app", 900, 880, False), daemon=True).start()

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=PANEL, background=PANEL, foreground=TEXT)

        tk.Label(self.root, text="👁  Vigilante", bg=BG, fg=BLUE, font=("Sans", -38, "bold")).pack(pady=(20, 4))
        self.lbl_state = tk.Label(self.root, text="", bg=BG, fg=GRAY, font=("Sans", -20), wraplength=840,
                                  justify="center")
        self.lbl_state.pack(pady=(0, 4))
        # Daily plan progress (written every minute by the activity log service)
        self.lbl_plan = tk.Label(self.root, text="", bg=BG, fg=GRAY, font=("Sans", -19, "bold"))
        self.lbl_plan.pack(pady=(0, 10))

        # Mode buttons
        modes = tk.Frame(self.root, bg=BG)
        modes.pack(pady=6)
        self.btn_lesson = tk.Button(modes, text=tr("🎓  Clase virtual", "🎓  Virtual lesson"),
                                    font=("Sans", -24, "bold"), width=16,
                                    bg=PANEL, fg=TEXT, command=lambda: self.show("lesson"))
        self.btn_lesson.pack(side="left", padx=8, ipady=8)
        self.btn_study = tk.Button(modes, text=tr("📚  Estudiar", "📚  Study"), font=("Sans", -24, "bold"), width=16,
                                   bg=PANEL, fg=TEXT, command=lambda: self.show("study"))
        self.btn_study.pack(side="left", padx=8, ipady=8)
        self.btn_plan = tk.Button(modes, text="📅  Plan", font=("Sans", -24, "bold"), width=9,
                                  bg=PANEL, fg=TEXT, command=lambda: self.show("plan"))
        self.btn_plan.pack(side="left", padx=8, ipady=8)

        self.process_start = 0.0
        self.pause_waiting = False   # True while the lesson watcher runs (no SP waiting watcher)

        # Quiz at the end: on/off (read by the watcher when the session ends)
        self.quiz = tk.BooleanVar(value=read_preferences().get("quiz", True))
        self.quiz.trace_add("write", lambda *a: save_preferences({"quiz": self.quiz.get()}))
        # End-of-session audit (a big model reviews the logs and tunes the system), and with Opus or Sonnet
        prefs = read_preferences()
        self.audit = tk.BooleanVar(value=prefs.get("audit", True))
        self.audit.trace_add("write", lambda *a: save_preferences({"audit": self.audit.get()}))
        self.audit_opus = tk.BooleanVar(value=prefs.get("audit_opus", False))
        self.audit_opus.trace_add("write",
                                  lambda *a: save_preferences({"audit_opus": self.audit_opus.get()}))

        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=30, pady=10)
        self.build_lesson()
        self.build_study()
        self.build_running()
        self.build_plan()

        self.show("plan" if "--plan" in sys.argv else "study")
        self.ensure_waiting()
        self.update()
        self.root.mainloop()

    # ------------------------------------------------------------------ panels
    def heading(self, parent, text):
        tk.Label(parent, text=text, bg=BG, fg=TEXT, font=("Sans", -22, "bold")).pack(anchor="w", pady=(10, 4))

    def build_lesson(self):
        f = tk.Frame(self.body, bg=BG)
        self.f_lesson = f
        self.heading(f, tr("Materia", "Subject"))
        subjects = [c["subject"] for c in self.cfg.get("lessons", [])]
        self.cb_subject = ttk.Combobox(f, values=subjects, font=("Sans", -22))
        if subjects:
            self.cb_subject.set(subjects[0])
        self.cb_subject.pack(fill="x")
        self.heading(f, tr("De qué trata (opcional)", "What it is about (optional)"))
        self.en_desc = tk.Entry(f, font=("Sans", -20), bg=PANEL, fg=TEXT, insertbackground=TEXT)
        self.en_desc.pack(fill="x")
        self.heading(f, tr("Duración (minutos)", "Duration (minutes)"))
        self.sp_minutes = tk.Spinbox(f, from_=10, to=300, increment=10, font=("Sans", -24), width=6,
                                     bg=PANEL, fg=TEXT, buttonbackground=PANEL, insertbackground=TEXT)
        self.sp_minutes.delete(0, "end")
        self.sp_minutes.insert(0, "120")
        self.sp_minutes.pack(anchor="w")
        self.quiz_switch(f)
        tk.Button(f, text=tr("Empezar la clase", "Start the lesson"), font=("Sans", -24, "bold"), bg=BLUE, fg="black",
                  command=self.start_lesson).pack(pady=25, ipadx=20, ipady=8)

    def build_study(self):
        f = tk.Frame(self.body, bg=BG)
        self.f_study = f
        row = tk.Frame(f, bg=BG)
        row.pack(fill="x")
        tk.Label(row, text=tr("Tarea (etiqueta \"estudio\")", "Task (tag \"estudio\")"), bg=BG, fg=TEXT,
                 font=("Sans", -22, "bold")).pack(side="left", pady=(10, 4))
        tk.Button(row, text="↻", font=("Sans", -20), bg=PANEL, fg=TEXT,
                  command=self.load_tasks).pack(side="right")
        # exportselection=False: the selection is not lost when clicking other widgets
        self.listbox = tk.Listbox(f, font=("Sans", -20), height=9, bg=PANEL, fg=TEXT, selectbackground=BLUE,
                                  selectforeground="black", activestyle="none", highlightthickness=0,
                                  exportselection=False)
        self.listbox.pack(fill="both", expand=True)

        self.heading(f, tr("¿Cuánto vas a estudiar?", "How long will you study?"))
        self.plan = tk.StringVar(value='{"type": "pomodoro", "count": 1}')
        options = tk.Frame(f, bg=BG)
        options.pack(anchor="w")
        values = [("🍅 1", '{"type": "pomodoro", "count": 1}'), ("🍅 2", '{"type": "pomodoro", "count": 2}'),
                  ("🍅 4", '{"type": "pomodoro", "count": 4}'), ("🌊 20′", '{"type": "flow", "minutes": 20}'),
                  ("🌊 45′", '{"type": "flow", "minutes": 45}'), ("🌊 90′", '{"type": "flow", "minutes": 90}')]
        for text, value in values:
            tk.Radiobutton(options, text=text, variable=self.plan, value=value, indicatoron=False, width=6,
                           font=("Sans", -20, "bold"), bg=PANEL, fg=TEXT, selectcolor=BLUE,
                           activebackground=BLUE).pack(side="left", padx=3, ipady=4)
        tk.Label(options, text=tr("  otro:", "  other:"), bg=BG, fg=TEXT, font=("Sans", -20)).pack(side="left")
        self.en_other = tk.Entry(options, width=4, font=("Sans", -20), bg=PANEL, fg=TEXT, insertbackground=TEXT)
        self.en_other.pack(side="left")
        tk.Label(options, text="min", bg=BG, fg=TEXT, font=("Sans", -20)).pack(side="left")

        self.quiz_switch(f)
        buttons = tk.Frame(f, bg=BG)
        buttons.pack(anchor="w", pady=(10, 0))
        tk.Button(buttons, text=tr("📸  Sesión de fotos", "📸  Photo session"), font=("Sans", -18), bg=PANEL,
                  fg=TEXT, command=self.photo_session).pack(side="left", padx=(0, 10))
        tk.Button(buttons, text=tr("📊  Mi día", "📊  My day"), font=("Sans", -18), bg=PANEL,
                  fg=TEXT, command=self.my_day).pack(side="left")
        tk.Button(f, text=tr("Empezar a estudiar", "Start studying"), font=("Sans", -24, "bold"), bg=GREEN, fg="black",
                  command=self.start_study).pack(pady=20, ipadx=20, ipady=8)

    def quiz_switch(self, parent):
        row = tk.Frame(parent, bg=BG)
        row.pack(anchor="w", pady=(12, 0))
        options = ((self.quiz, tr("Evaluación al final", "Quiz at the end")),
                   (self.audit, tr("Auditoría al final", "Audit at the end")),
                   (self.audit_opus, tr("con Opus (más caro)", "with Opus (more expensive)")))
        for var, text in options:
            tk.Checkbutton(row, text=text, variable=var, font=("Sans", -19), bg=BG, fg=TEXT,
                           selectcolor=PANEL, activebackground=BG,
                           activeforeground=TEXT).pack(side="left", padx=(0, 14))

    def build_running(self):
        f = tk.Frame(self.body, bg=BG)
        self.f_running = f
        # Trust bar: low trust = Claude reviews more often
        row = tk.Frame(f, bg=BG)
        row.pack(fill="x", pady=(0, 10))
        tk.Label(row, text=tr("Confianza", "Trust"), bg=BG, fg=TEXT, font=("Sans", -20, "bold")).pack(side="left")
        self.bar = tk.Canvas(row, height=26, bg=PANEL, highlightthickness=0)
        self.bar.pack(side="left", fill="x", expand=True, padx=12)
        self.lbl_trust = tk.Label(row, text="", bg=BG, fg=TEXT, font=("Sans", -20, "bold"), width=5)
        self.lbl_trust.pack(side="left")
        self.lbl_detail = tk.Label(f, text="", bg=PANEL, fg=TEXT, font=("Sans", -20), justify="left",
                                   anchor="nw", wraplength=800, padx=16, pady=14)
        self.lbl_detail.pack(fill="both", expand=True)
        self.quiz_switch(f)
        self.btn_stop = tk.Button(f, text=tr("Detener", "Stop"), font=("Sans", -22, "bold"), bg=PANEL, fg=RED,
                                  command=self.stop)
        self.btn_stop.pack(pady=15, ipadx=20, ipady=6)

    def show(self, which):
        for fr in (self.f_lesson, self.f_study, self.f_running, self.f_plan):
            fr.pack_forget()
        self.btn_plan.config(bg=BLUE if which == "plan" else PANEL, fg="black" if which == "plan" else TEXT)
        self.btn_lesson.config(bg=BLUE if which == "lesson" else PANEL, fg="black" if which == "lesson" else TEXT)
        self.btn_study.config(bg=BLUE if which == "study" else PANEL, fg="black" if which == "study" else TEXT)
        if which == "lesson":
            self.f_lesson.pack(fill="both", expand=True)
        elif which == "study":
            self.f_study.pack(fill="both", expand=True)
            if not self.tasks:
                self.load_tasks()
        elif which == "plan":
            self.f_plan.pack(fill="both", expand=True)
            self.refresh_plan()
        else:
            self.f_running.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ actions
    def launch(self, args):
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        output = open(LOG, "a")
        self.process = subprocess.Popen([PYTHON, "-m", "vigilante"] + args, cwd=ROOT, stdout=output,
                                        stderr=subprocess.STDOUT, start_new_session=True)
        self.confirm = False
        self.process_start = time.time()

    def ensure_waiting(self):
        """With the app open there is always a watcher waiting for SP study sessions,
        so starting a task from SP itself is also caught."""
        if read_state() is None and (self.process is None or self.process.poll() is not None):
            self.launch(["--sp-only"])

    def stop_watcher(self):
        d = read_state()
        pid = d.get("pid", 0) if d else 0
        if not pid and self.process is not None and self.process.poll() is None:
            pid = self.process.pid
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        # Wait until it finished (max 15 s)
        deadline = time.time() + 15
        while time.time() < deadline and read_state() is not None:
            time.sleep(0.3)

    def start_lesson(self):
        subject = self.cb_subject.get().strip()
        if not subject:
            self.lbl_state.config(text=tr("Elegí o escribí la materia.", "Pick or type the subject."), fg=RED)
            return
        minutes = self.sp_minutes.get().strip()
        if not minutes.isdigit():
            minutes = "120"
        # The waiting SP watcher gives way to the lesson watcher
        self.pause_waiting = True
        self.stop_watcher()
        self.launch(["--lesson", subject, "--minutes", minutes, "--description", self.en_desc.get().strip()])
        self.show("running")

    def load_tasks(self):
        self.listbox.delete(0, "end")
        self.listbox.insert("end", tr("  Cargando tareas de Super Productivity...",
                                      "  Loading Super Productivity tasks..."))
        threading.Thread(target=self._load_tasks, daemon=True).start()

    def _load_tasks(self):
        if not sp_is_open():
            self.root.after(0, lambda: self._show_list([], tr("Abriendo Super Productivity...",
                                                              "Opening Super Productivity...")))
            subprocess.Popen(["super-productivity"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            time.sleep(8)
        data = None
        attempt = 0
        while data is None and attempt < 3:
            data = sp_cmd.export()
            attempt = attempt + 1
        if data is None:
            self.root.after(0, lambda: self._show_list([], tr("Super Productivity no responde (¿plugin activo?).",
                                                              "Super Productivity does not answer (plugin enabled?).")))
            return
        self.sp_data = data
        by_id = {}
        for t in data["tasks"]:
            by_id[t["id"]] = t
        rows = []
        for t in data["tasks"]:
            if t["done"]:
                continue
            tags = t["tags"]
            parent = by_id.get(t["parent"]) if t["parent"] else None
            if parent:
                tags = tags + parent["tags"]
            if "estudio" not in tags:
                continue
            if parent:
                rows.append((t["id"], "      ↳ " + t["title"]))
            else:
                rows.append((t["id"], "%s   [%s]" % (t["title"], t["project"])))
        # Parents first, each followed by its subtasks
        ordered = []
        for t in data["tasks"]:
            if not t["parent"]:
                for f in rows:
                    if f[0] == t["id"]:
                        ordered.append(f)
                for f in rows:
                    child = by_id.get(f[0])
                    if child and child["parent"] == t["id"]:
                        ordered.append(f)
        self.root.after(0, lambda: self._show_list(ordered, ""))

    def _show_list(self, rows, notice):
        self.tasks = rows
        self.listbox.delete(0, "end")
        if notice:
            self.listbox.insert("end", "  " + notice)
        for _, text in rows:
            self.listbox.insert("end", text)
        if rows:
            self.listbox.selection_set(0)

    def start_study(self):
        sel = self.listbox.curselection()
        if not sel or not self.tasks or sel[0] >= len(self.tasks):
            self.lbl_state.config(text=tr("Elegí una tarea de la lista.", "Pick a task from the list."), fg=RED)
            return
        task_id = self.tasks[sel[0]][0]
        plan = self.plan.get()
        other = self.en_other.get().strip()
        if other.isdigit() and 1 <= int(other) <= 300:
            plan = json.dumps({"type": "flow", "minutes": int(other)})
        # The waiting watcher picks this plan (no popup), then SP starts the task
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(os.path.join(os.path.dirname(STATE_FILE), "plan_request.json"), "w") as f:
            json.dump({"ts": time.time(), "plan": json.loads(plan)}, f)
        self.ensure_waiting()
        self.chosen_plan = plan
        self.lbl_state.config(text=tr("Arrancando el foco en Super Productivity...",
                                      "Starting the focus in Super Productivity..."), fg=BLUE)
        threading.Thread(target=self._start_task, args=(task_id,), daemon=True).start()

    def _start_task(self, task_id):
        # A parent task with subtasks: time goes to its "General" subtask (created if missing);
        # at the end the watcher splits it among the subtasks
        target = task_id
        data = getattr(self, "sp_data", None)
        if data:
            children = [t for t in data["tasks"] if t["parent"] == task_id]
            if children:
                general = [t for t in children if t["title"] == "General"]
                if general:
                    target = general[0]["id"]
                else:
                    r = sp_cmd.send([{"op": "addTask", "title": "General", "parent": task_id,
                                      "notes": tr("Tiempo de estudio general. Al terminar, el vigilante lo reparte "
                                                  "entre las subtareas.",
                                                  "General study time. At the end, the watcher splits it "
                                                  "among the subtasks.")}], wait_seconds=20)
                    if r and r[0].get("ok"):
                        target = r[0]["result"]
        # Start the task's time tracking in SP (SP does not let plugins drive its focus timer).
        # Release the current task first, so SP reports a fresh play even if it was already active.
        r = sp_cmd.send([{"op": "startTask", "taskId": None},
                         {"op": "startTask", "taskId": target}], wait_seconds=20)
        if r is None or not r[-1].get("ok"):
            self.root.after(0, lambda: self.lbl_state.config(
                text=tr("Super Productivity no respondió: dale play a la tarea a mano.",
                        "Super Productivity did not answer: press play on the task by hand."), fg=RED))
            return
        # Then open SP's focus screen (shortcut F) with the running task, for its timer
        time.sleep(1)
        windows = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True).stdout)
        for v in windows:
            if v.get("class") == "superproductivity":
                w = 'window = "address:%s"' % v["address"]
                subprocess.run(["hyprctl", "dispatch", "hl.dsp.focus({ %s })" % w], capture_output=True)
                subprocess.run(["hyprctl", "dispatch", 'hl.dsp.send_shortcut({ mods = "", key = "F", %s })' % w],
                               capture_output=True)

    def my_day(self):
        """Visual dashboard (today + history) as a local HTML page in the browser."""
        self.lbl_state.config(text=tr("Armando el panel de tu día...", "Building your day panel..."), fg=BLUE)
        subprocess.Popen([PYTHON, "-m", "vigilante.panel", "--open"], cwd=ROOT, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)

    def photo_session(self):
        """Guided photo session (popups tell you when to use the phone). Not during a session."""
        d = read_state()
        if d is not None and d.get("subject"):
            self.lbl_state.config(text=tr("Terminá la sesión antes de sacar fotos (la cámara está en uso).",
                                          "Finish the session before taking photos (the camera is in use)."), fg=RED)
            return
        subprocess.Popen([PYTHON, "-m", "vigilante.learning", "session"], cwd=ROOT,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.lbl_state.config(text=tr("📸 Sesión de fotos: seguí los carteles (~1 min). Te aviso al terminar.",
                                      "📸 Photo session: follow the signs (~1 min). I will tell you when it ends."),
                              fg=BLUE)

    def stop(self):
        if not self.confirm:
            self.confirm = True
            self.btn_stop.config(text=tr("¿Seguro? Queda registrado en el reporte",
                                         "Sure? It is recorded in the report"), bg=RED, fg="black")
            self.root.after(5000, self._cancel_confirmation)
            return
        threading.Thread(target=self.stop_watcher, daemon=True).start()
        self._cancel_confirmation()

    def _cancel_confirmation(self):
        self.confirm = False
        self.btn_stop.config(text=tr("Detener", "Stop"), bg=PANEL, fg=RED)

    # ------------------------------------------------------------------ status
    def draw_trust(self, c):
        self.bar.update_idletasks()
        width = max(10, self.bar.winfo_width())
        color = GREEN
        if c < 0.67:
            color = "#ffae00"
        if c < 0.34:
            color = RED
        self.bar.delete("all")
        self.bar.create_rectangle(0, 0, int(width * c), 26, fill=color, width=0)
        self.lbl_trust.config(text="%d%%" % round(c * 100), fg=color)

    # ------------------------------------------------------------------ plan tab
    def build_plan(self):
        f = tk.Frame(self.body, bg=BG)
        self.f_plan = f
        self.lbl_plan_today = tk.Label(f, text="", bg=PANEL, fg=TEXT, font=("Sans", -19), justify="left",
                                       anchor="nw", wraplength=800, padx=14, pady=10)
        self.lbl_plan_today.pack(fill="x")

        tk.Label(f, text=tr("Objetivo de estudio verificado por día (minutos)",
                            "Verified study target per day (minutes)"), bg=BG, fg=TEXT,
                 font=("Sans", -20, "bold")).pack(anchor="w", pady=(12, 4))
        row = tk.Frame(f, bg=BG)
        row.pack(anchor="w")
        self.spins = {}
        names = [("monday", tr("Lun", "Mon")), ("tuesday", tr("Mar", "Tue")), ("wednesday", tr("Mié", "Wed")),
                 ("thursday", tr("Jue", "Thu")), ("friday", tr("Vie", "Fri")), ("saturday", tr("Sáb", "Sat")),
                 ("sunday", tr("Dom", "Sun"))]
        for key, short in names:
            col = tk.Frame(row, bg=BG)
            col.pack(side="left", padx=4)
            tk.Label(col, text=short, bg=BG, fg=GRAY, font=("Sans", -17)).pack()
            sp = tk.Spinbox(col, from_=0, to=480, increment=15, width=4, font=("Sans", -20), bg=PANEL, fg=TEXT,
                            buttonbackground=PANEL, insertbackground=TEXT, justify="center")
            sp.pack()
            self.spins[key] = sp
        tk.Button(row, text=tr("Guardar", "Save"), font=("Sans", -18, "bold"), bg=BLUE, fg="black",
                  command=self.save_targets).pack(side="left", padx=(14, 0), ipady=4)
        self.lbl_plan_notice = tk.Label(f, text=tr("Se puede subir, no bajar (lo pediste así). Los cambios quedan "
                                                   "registrados y Claude los evalúa cada 3 días.",
                                                   "It can go up, not down (you asked for it that way). Changes are "
                                                   "recorded and Claude evaluates them every 3 days."),
                                        bg=BG, fg=GRAY, font=("Sans", -16), wraplength=820, justify="left")
        self.lbl_plan_notice.pack(anchor="w", pady=(4, 8))

        self.txt_plan = tk.Text(f, font=("Monospace", -15), bg=PANEL, fg=TEXT, height=14, wrap="word",
                                highlightthickness=0)
        self.txt_plan.pack(fill="both", expand=True)

    def _plan_config(self):
        """Effective daily targets: config.toml + config.local.toml + targets raised in the app."""
        targets = dict(self.cfg.get("daily_plan", {}).get("target_min", {}))
        local = os.path.join(ROOT, "config.local.toml")
        if os.path.exists(local):
            with open(local, "rb") as fh:
                local_cfg = compat.upgrade_config(tomllib.load(fh))
                targets.update(local_cfg.get("daily_plan", {}).get("target_min", {}))
        app = read_json(os.path.join(SHARE_DIR, "plan_config.json")) or {}
        for k, v in app.get("target_min", {}).items():
            targets[k] = max(targets.get(k, 0), int(v))
        return targets

    def save_targets(self):
        current = self._plan_config()
        new = {}
        for key, sp in self.spins.items():
            text = sp.get().strip()
            if not text.isdigit():
                self.lbl_plan_notice.config(text=tr("Poné números enteros de minutos.",
                                                    "Type whole numbers of minutes."), fg=RED)
                return
            value = int(text)
            if value < current.get(key, 0):
                # The weekday is shown in Spanish as before (the persisted key is English)
                day_name = tr(WEEKDAYS_ES.get(key, key), key)
                self.lbl_plan_notice.config(text=tr("No se puede bajar %s de %d min (lo pediste así). Si fue una "
                                                    "excepción real, Claude lo tiene en cuenta en su evaluación.",
                                                    "%s cannot go below %d min (you asked for it that way). If it "
                                                    "was a real exception, Claude takes it into account in its "
                                                    "evaluation.") % (day_name, current.get(key, 0)), fg=RED)
                return
            new[key] = value
        path = os.path.join(SHARE_DIR, "plan_config.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            json.dump({"target_min": new, "ts": int(time.time())}, fh)
        self.lbl_plan_notice.config(text=tr("Guardado. Rige desde ahora (el plan se recalcula en ~1 min).",
                                            "Saved. It applies from now on (the plan is recalculated in ~1 min)."),
                                    fg=GREEN)
        self.refresh_plan()

    def refresh_plan(self):
        targets = self._plan_config()
        for key, sp in self.spins.items():
            sp.delete(0, "end")
            sp.insert(0, str(targets.get(key, 0)))
        pcfg = self.cfg.get("daily_plan", {})
        since = pcfg.get("since", "2000-01-01")
        today = time.strftime("%Y-%m-%d")
        h = read_json(os.path.join(STATE_DIR, "plan_today.json")) or {}
        lines = []
        if today < since:
            lines.append(tr("📅 El plan empieza a exigir el %s. Hoy es libre (no suma ni genera deuda).",
                            "📅 The plan starts being demanding on %s. Today is free (it neither adds nor "
                            "generates debt).") % since)
        elif h.get("date") == today and h.get("target", 0) > 0:
            status = tr("cumplido ✅", "done ✅") if h["done"] >= h["target"] else (
                tr("al día 🟡", "on track 🟡") if h["done"] >= h.get("expected", 0) else tr("atrasado 🔴", "behind 🔴"))
            lines.append(tr("Hoy: %d / %d min de estudio verificado — %s",
                            "Today: %d / %d min of verified study — %s") % (h["done"], h["target"], status))
            lines.append(tr("A esta hora deberías llevar ~%d · deuda incluida %d · límite %s · racha %d",
                            "By now you should have ~%d · debt included %d · limit %s · streak %d") % (
                h.get("expected", 0), h.get("debt", 0), h.get("limit", ""), h.get("streak", 0)))
        else:
            lines.append(tr("Hoy: libre (sin objetivo para este día).", "Today: free (no target for this day)."))
        lines.append(tr("Horario del plan: %s a %s. Solo cuenta lo que el vigilante te vio estudiar.",
                        "Plan hours: %s to %s. Only what the watcher saw you study counts.") % (
            pcfg.get("start_time", "10:00"), pcfg.get("deadline_time", "22:00")))
        self.lbl_plan_today.config(text="\n".join(lines))

        # Persisted result / honesty values, shown translated
        result_names = {"met": tr("cumplido", "done"), "partial": tr("parcial", "partial"),
                        "not_met": tr("no cumplido", "not done"), "free": tr("libre", "free"),
                        "in_progress": tr("en curso", "in progress")}
        honesty_names = {"good": tr("bien", "good"), "doubtful": tr("dudosa", "doubtful"),
                         "cheat": tr("trampa", "cheating")}
        t = []
        t.append(tr("TAREAS DE ESTUDIO DE HOY (Super Productivity)", "TODAY'S STUDY TASKS (Super Productivity)"))
        tasks = h.get("tasks") or []
        if tasks:
            for x in tasks:
                mark = "✔" if x["estimate"] and x["done"] >= x["estimate"] else "·"
                t.append("  %s %-46s %3d / %3d min" % (mark, x["title"][:46], x["done"], x["estimate"]))
        else:
            t.append(tr("  (ninguna) — en SP poné la tarea en Today con etiqueta 'estudio' y una estimación.",
                        "  (none) — in SP put the task in Today with the tag 'estudio' and an estimate."))
            t.append(tr("  Las tareas repetitivas también sirven: ponele la etiqueta y la estimación en su repetición.",
                        "  Repeating tasks work too: set the tag and the estimate in its repetition."))
        hist = read_json(os.path.join(SHARE_DIR, "daily_plan.json")) or {}
        days = sorted((hist.get("days") or {}).items())[-7:]
        t.append("")
        t.append(tr("ÚLTIMOS DÍAS", "LAST DAYS"))
        if days:
            for date, d in days:
                t.append(tr("  %s  %3d / %3d min  %-12s deuda→%d  racha %d",
                            "  %s  %3d / %3d min  %-12s debt→%d  streak %d") % (
                    date, d["done"], d["target"], result_names.get(d["result"], d["result"]),
                    d["debt_out"], d["streak"]))
        else:
            t.append(tr("  (todavía no hay días cerrados)", "  (no closed days yet)"))
        t.append(tr("  Deuda actual para el próximo día: %d min", "  Current debt for the next day: %d min") %
                 hist.get("debt_min", 0))
        ev = read_json(os.path.join(SHARE_DIR, "evaluations", "last.json"))
        t.append("")
        t.append(tr("EVALUACIÓN DE CLAUDE (cada 3 días)", "CLAUDE'S EVALUATION (every 3 days)"))
        if ev:
            t.append(tr("  %s: %s/10 · honestidad %s · piso %d min por día hábil",
                        "  %s: %s/10 · honesty %s · floor %d min per working day") % (
                ev["date"], ev["grade"], honesty_names.get(ev["honesty"], ev["honesty"]),
                ev["daily_floor_min"]))
            t.append("  " + ev.get("message", "")[:300])
        else:
            t.append(tr("  Todavía no hubo. La primera llega cuando haya 3 días de plan cerrados.",
                        "  None yet. The first one comes when there are 3 closed plan days."))
        self.txt_plan.config(state="normal")
        self.txt_plan.delete("1.0", "end")
        self.txt_plan.insert("1.0", "\n".join(t))
        self.txt_plan.config(state="disabled")

    def show_plan(self):
        p = read_json(os.path.join(STATE_DIR, "plan_today.json"))
        if p is None:
            self.lbl_plan.config(text="")
            return
        since = self.cfg.get("daily_plan", {}).get("since", "2000-01-01")
        if time.strftime("%Y-%m-%d") < since:
            d = since.split("-")
            self.lbl_plan.config(text=tr("Plan diario: empieza el %s/%s (ver pestaña 📅 Plan)",
                                         "Daily plan: starts on %s/%s (see the 📅 Plan tab)") % (d[2], d[1]), fg=GRAY)
            return
        if p.get("date") != time.strftime("%Y-%m-%d") or p.get("target", 0) <= 0:
            self.lbl_plan.config(text=tr("Plan de hoy: libre (sin objetivo para este día)",
                                         "Today's plan: free (no target for this day)"), fg=GRAY)
            return
        text = tr("Plan de hoy: %d / %d min", "Today's plan: %d / %d min") % (p["done"], p["target"])
        if p.get("debt"):
            text = text + tr(" · deuda %d", " · debt %d") % p["debt"]
        if p.get("streak"):
            text = text + tr(" · racha %d 🔥", " · streak %d 🔥") % p["streak"]
        color = GREEN
        if p["done"] < p["target"]:
            color = RED if p["done"] < p.get("expected", 0) else "#ffae00"
        self.lbl_plan.config(text=text, fg=color)

    def update(self):
        self.show_plan()
        if self.f_plan.winfo_ismapped() and int(time.time()) % 30 == 0:
            self.refresh_plan()
        d = read_state()
        in_session = d is not None and bool(d.get("subject"))
        if in_session:
            if not self.f_running.winfo_ismapped() and not self.f_plan.winfo_ismapped():
                self.show("running")
            state = d.get("state", "")
            icons = {"watching": tr("🔴 Vigilando", "🔴 Watching"), "pause": tr("⏸ Pausa", "⏸ Paused"),
                     "break": tr("☕ Descanso", "☕ Break")}
            self.lbl_state.config(text=icons.get(state, state), fg=RED if state == "watching" else BLUE)
            lines = []
            mode = tr("Clase virtual", "Virtual lesson") if d.get("mode") == "schedule" else tr(
                "Estudio (Super Productivity)", "Study (Super Productivity)")
            lines.append(tr("%s: %s   (desde %s)", "%s: %s   (since %s)") % (mode, d["subject"], d.get("start", "")))
            if d.get("plan"):
                lines.append(d["plan"])
            if d.get("last"):
                lines.append(tr("Última revisión: ", "Last review: ") + d["last"])
            # The next review time is NOT shown: it would tell you when to hide the phone
            lines.append(tr("Reincidencias: %d", "Repeat offenses: %d") % d.get("strikes", 0))
            local = d.get("local") or {}
            if local:
                if "phone_prob" in local:
                    lines.append(tr("Detector local: %d persona(s) · celular en uso %d%% (filtro aprendido) · %d ms",
                                    "Local detector: %d person(s) · phone in use %d%% (learned filter) · %d ms") % (
                        local.get("people", 0), round(local["phone_prob"] * 100), local.get("ms", 0)))
                else:
                    lines.append(tr("Detector local: %d persona(s) · celular %.2f · %d ms",
                                    "Local detector: %d person(s) · phone %.2f · %d ms") % (
                        local.get("people", 0), local.get("phone", 0.0), local.get("ms", 0)))
            self.draw_trust(d.get("trust", 1.0))
            self.lbl_detail.config(text="\n\n".join(lines))
        else:
            if self.f_running.winfo_ismapped():
                self.show("study")
                self.lbl_state.config(text=tr("Sesión terminada. El reporte quedó en sesiones/.",
                                              "Session finished. The report is in sessions/."), fg=GREEN)
                self.pause_waiting = False
            elif d is not None and d.get("state") == "waiting":
                if self.lbl_state.cget("fg") != RED:
                    self.lbl_state.config(text=tr("⏳ Esperando: arrancá una tarea de estudio (acá o en Super "
                                                  "Productivity)",
                                                  "⏳ Waiting: start a study task (here or in Super "
                                                  "Productivity)"), fg=GRAY)
            elif time.time() - self.process_start > 6:
                self.lbl_state.config(text=tr("Vigilante apagado", "Vigilante is off"), fg=GRAY)
            # Keep a watcher waiting while the app is open (not during a lesson start)
            if not self.pause_waiting and time.time() - self.process_start > 6:
                self.ensure_waiting()
        self.root.after(1000, self.update)


if __name__ == "__main__":
    App()
