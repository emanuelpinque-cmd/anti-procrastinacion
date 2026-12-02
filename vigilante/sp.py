"""Super Productivity integration (reads the file the "Vigilante bridge" plugin writes).

File: ~/.local/state/vigilante/superproductivity.json
    {"ts", "evento", "foco": "sesion"|"pausa"|"descanso"|"inactivo",
     "foco_desde", "duracion_min", "tarea": {titulo, notas, proyecto, etiquetas, subtareas, ...}}

Uses:
  - Study sessions: when a focus session starts in SP, the watcher starts a
    session whose "subject" is the current task. Breaks are not watched.
  - During classes: the current task is extra context for Claude.

Simulate without SP (for tests):
    python -m vigilante.sp session "Exercises of guide 3" "Subject X"
    python -m vigilante.sp break | pause | idle
    python -m vigilante.sp play "Read notes" "Subject Y"   (timer of a study task, no focus mode)
    python -m vigilante.sp stop                         (that timer paused)
The old Spanish names (sesion, descanso, pausa, inactivo) still work.
"""

import datetime
import json
import os
import sys
import time

from .i18n import tr

STATE_FILE = os.path.expanduser("~/.local/state/vigilante/superproductivity.json")


def read_state():
    """Return the state dict, or None if there is no file / it is broken."""
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def focus_state(cfg):
    """Return (focus, minutes_in_that_state, state_dict). focus is 'inactivo' if unknown."""
    d = read_state()
    if d is None:
        return "inactivo", 0, None
    since = d.get("foco_desde") or d.get("ts") or 0
    minutes = (time.time() * 1000 - since) / 60000.0
    return d.get("foco", "inactivo"), minutes, d


def watch_state(cfg):
    """What the watcher should do now, according to Super Productivity.

    Returns (mode, minutes, limit_min, d):
      "vigilar"  : focus session running, OR tracking a task with a study tag
      "descanso" : focus-mode break (not watched; limit_min = its length)
      "pausa"    : focus paused, or the study task's timer paused (limit_min from config)
      "nada"     : nothing study-related going on
    minutes = how long it has been in that state.
    """
    spcfg = cfg.get("superproductivity", {})
    d = read_state()
    if d is None:
        return "nada", 0, 0, None
    now = time.time() * 1000
    focus = d.get("foco", "inactivo")
    task = d.get("tarea")
    tracking = d.get("trackeando", False)
    since_focus = (now - (d.get("foco_desde") or now)) / 60000.0
    since_track = (now - (d.get("trackeando_desde") or now)) / 60000.0

    if focus == "sesion":
        return "vigilar", since_focus, 0, d
    # A newer play on a study task wins over an old focus pause/break
    if tracking and task is not None and is_study_task(cfg, task) \
            and (d.get("trackeando_desde") or 0) > (d.get("foco_desde") or 0):
        return "vigilar", since_track, 0, d
    if focus == "descanso":
        limit = d.get("descanso_min") or spcfg.get("descanso_minutos", 5)
        return "descanso", since_focus, limit, d
    if focus == "pausa":
        return "pausa", since_focus, spcfg.get("pausa_minutos", 10), d
    # No focus mode: it depends on the task timer and its tag
    if task is not None and is_study_task(cfg, task) and not task.get("hecha", False):
        if tracking:
            return "vigilar", since_track, 0, d
        return "pausa", since_track, spcfg.get("pausa_minutos", 10), d
    return "nada", 0, 0, d


def is_study_task(cfg, task):
    """Does tracking this task (without focus mode) count as studying? (tag/project filter)"""
    spcfg = cfg.get("superproductivity", {})
    tags = [e.lower() for e in spcfg.get("etiquetas_estudio", ["estudio"])]
    projects = [p.lower() for p in spcfg.get("proyectos_estudio", [])]
    for e in task.get("etiquetas", []):
        if e.lower() in tags:
            return True
    if task.get("proyecto", "").lower() in projects:
        return True
    return False


def counts_for_session(cfg, task):
    """Does this task start a watched study session? (filter by tag/project in the config)"""
    spcfg = cfg.get("superproductivity", {})
    tags = [e.lower() for e in spcfg.get("solo_etiquetas", [])]
    projects = [p.lower() for p in spcfg.get("solo_proyectos", [])]
    if not tags and not projects:
        return True
    if task is None:
        return False
    for e in task.get("etiquetas", []):
        if e.lower() in tags:
            return True
    if task.get("proyecto", "").lower() in projects:
        return True
    return False


def lesson_from_task(task, duration_min):
    """Build a 'lesson' dict (like the schedule ones) from the SP task."""
    now = datetime.datetime.now()
    title = tr("Sesión de estudio", "Study session")
    desc = tr("Sesión de foco de Super Productivity.", "Super Productivity focus session.")
    if task is not None:
        title = task.get("titulo", title)
        parts = []
        if task.get("proyecto"):
            parts.append(tr("Proyecto: ", "Project: ") + task["proyecto"] + ".")
        if task.get("notas"):
            parts.append(tr("Notas de la tarea: ", "Task notes: ") + task["notas"][:400])
        if task.get("subtareas"):
            parts.append(tr("Subtareas: ", "Subtasks: ") + "; ".join(task["subtareas"][:10]))
        if parts:
            desc = " ".join(parts)
    if duration_min:
        desc = desc + tr(" Duración del bloque de foco: %d min.", " Focus block length: %d min.") % duration_min
    return {
        "dia": "",
        "inicio": now.strftime("%H:%M"),
        "fin": "",
        # Safety end: the session really ends when SP says so
        "fin_dt": now + datetime.timedelta(hours=6),
        "materia": title,
        "descripcion": tr("Está ESTUDIANDO por su cuenta (no es una clase). Tarea: %s. %s",
                          "He is STUDYING on his own (this is not a lesson). Task: %s. %s") % (title, desc),
        "origen": "superproductivity",
        "tarea_id": task.get("id") if task else None,
        "tarea_titulo": task.get("titulo") if task else "",
    }


def context_text(d):
    """One line for Claude's context during a lesson."""
    if d is None or d.get("tarea") is None:
        return ""
    t = d["tarea"]
    return tr("Tarea en curso en Super Productivity: %r (%s), foco: %s",
              "Task in progress in Super Productivity: %r (%s), focus: %s") % (
        t.get("titulo", ""), t.get("proyecto", ""), d.get("foco", ""))


def _simulate(focus, title, project, tracking=True):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    old = read_state() or {}
    task = old.get("tarea")
    if title:
        task = {"id": "sim", "titulo": title, "notas": "", "proyecto": project, "etiquetas": ["estudio"],
                "subtareas": [], "estimado_min": 60, "gastado_min": 0, "hecha": False}
    now = int(time.time() * 1000)
    d = {"ts": now, "evento": "simulado", "foco": focus, "foco_desde": now, "duracion_min": 25,
         "descanso_min": 1 if focus == "descanso" else None, "trackeando": tracking,
         "trackeando_desde": now, "tarea": task}
    with open(STATE_FILE, "w") as f:
        json.dump(d, f, ensure_ascii=False)
    print(tr("estado simulado:", "simulated state:"), d)


if __name__ == "__main__":
    # English names of the focus states -> the persisted (Spanish) values written to the file
    focus_aliases = {"session": "sesion", "break": "descanso", "pause": "pausa", "idle": "inactivo"}
    # Extra modes: "play" = tracking a study task without focus mode, "stop" = its timer paused
    if sys.argv[1] == "play" or sys.argv[1] == "stop":
        t = ""
        if len(sys.argv) > 2:
            t = sys.argv[2]
        _simulate("inactivo", t, sys.argv[3] if len(sys.argv) > 3 else "", sys.argv[1] == "play")
        sys.exit(0)
    title = ""
    project = ""
    if len(sys.argv) > 2:
        title = sys.argv[2]
    if len(sys.argv) > 3:
        project = sys.argv[3]
    focus = sys.argv[1]
    if focus in focus_aliases:
        focus = focus_aliases[focus]
    _simulate(focus, title, project)
