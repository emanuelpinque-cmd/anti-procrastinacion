"""Super Productivity integration (reads the file the "Vigilante bridge" plugin writes).

File: ~/.local/state/vigilante/superproductivity.json
    {"ts", "event", "focus": "session"|"pause"|"break"|"idle",
     "focus_since", "duration_min", "task": {title, notes, project, tags, subtasks, ...}}
(the old plugin writes the same file with Spanish keys: compat.read_json upgrades them)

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

from . import compat
from .i18n import tr

STATE_FILE = os.path.expanduser("~/.local/state/vigilante/superproductivity.json")


def read_state():
    """Return the state dict, or None if there is no file / it is broken."""
    # compat upgrades the Spanish keys/values of the old plugin to English
    return compat.read_json(STATE_FILE, None)


def focus_state(cfg):
    """Return (focus, minutes_in_that_state, state_dict). focus is 'idle' if unknown."""
    d = read_state()
    if d is None:
        return "idle", 0, None
    since = d.get("focus_since") or d.get("ts") or 0
    minutes = (time.time() * 1000 - since) / 60000.0
    return d.get("focus", "idle"), minutes, d


def watch_state(cfg):
    """What the watcher should do now, according to Super Productivity.

    Returns (mode, minutes, limit_min, d):
      "watch"    : focus session running, OR tracking a task with a study tag
      "break"    : focus-mode break (not watched; limit_min = its length)
      "pause"    : focus paused, or the study task's timer paused (limit_min from config)
      "none"     : nothing study-related going on
    minutes = how long it has been in that state.
    """
    spcfg = cfg.get("superproductivity", {})
    d = read_state()
    if d is None:
        return "none", 0, 0, None
    now = time.time() * 1000
    focus = d.get("focus", "idle")
    task = d.get("task")
    tracking = d.get("tracking", False)
    since_focus = (now - (d.get("focus_since") or now)) / 60000.0
    since_track = (now - (d.get("tracking_since") or now)) / 60000.0

    if focus == "session":
        return "watch", since_focus, 0, d
    # A newer play on a study task wins over an old focus pause/break
    if tracking and task is not None and is_study_task(cfg, task) \
            and (d.get("tracking_since") or 0) > (d.get("focus_since") or 0):
        return "watch", since_track, 0, d
    if focus == "break":
        limit = d.get("break_min") or spcfg.get("break_minutes", 5)
        return "break", since_focus, limit, d
    if focus == "pause":
        return "pause", since_focus, spcfg.get("pause_minutes", 10), d
    # No focus mode: it depends on the task timer and its tag
    if task is not None and is_study_task(cfg, task) and not task.get("done", False):
        if tracking:
            return "watch", since_track, 0, d
        return "pause", since_track, spcfg.get("pause_minutes", 10), d
    return "none", 0, 0, d


def is_study_task(cfg, task):
    """Does tracking this task (without focus mode) count as studying? (tag/project filter)"""
    spcfg = cfg.get("superproductivity", {})
    tags = [e.lower() for e in spcfg.get("study_tags", ["estudio"])]
    projects = [p.lower() for p in spcfg.get("study_projects", [])]
    for e in task.get("tags", []):
        if e.lower() in tags:
            return True
    if task.get("project", "").lower() in projects:
        return True
    return False


def counts_for_session(cfg, task):
    """Does this task start a watched study session? (filter by tag/project in the config)"""
    spcfg = cfg.get("superproductivity", {})
    tags = [e.lower() for e in spcfg.get("only_tags", [])]
    projects = [p.lower() for p in spcfg.get("only_projects", [])]
    if not tags and not projects:
        return True
    if task is None:
        return False
    for e in task.get("tags", []):
        if e.lower() in tags:
            return True
    if task.get("project", "").lower() in projects:
        return True
    return False


def lesson_from_task(task, duration_min):
    """Build a 'lesson' dict (like the schedule ones) from the SP task."""
    now = datetime.datetime.now()
    title = tr("Sesión de estudio", "Study session")
    desc = tr("Sesión de foco de Super Productivity.", "Super Productivity focus session.")
    if task is not None:
        title = task.get("title", title)
        parts = []
        if task.get("project"):
            parts.append(tr("Proyecto: ", "Project: ") + task["project"] + ".")
        if task.get("notes"):
            parts.append(tr("Notas de la tarea: ", "Task notes: ") + task["notes"][:400])
        if task.get("subtasks"):
            parts.append(tr("Subtareas: ", "Subtasks: ") + "; ".join(task["subtasks"][:10]))
        if parts:
            desc = " ".join(parts)
    if duration_min:
        desc = desc + tr(" Duración del bloque de foco: %d min.", " Focus block length: %d min.") % duration_min
    return {
        "day": "",
        "start": now.strftime("%H:%M"),
        "end": "",
        # Safety end: the session really ends when SP says so
        "end_dt": now + datetime.timedelta(hours=6),
        "subject": title,
        "description": tr("Está ESTUDIANDO por su cuenta (no es una clase). Tarea: %s. %s",
                          "He is STUDYING on his own (this is not a lesson). Task: %s. %s") % (title, desc),
        "origin": "superproductivity",
        "task_id": task.get("id") if task else None,
        "task_title": task.get("title") if task else "",
    }


def context_text(d):
    """One line for Claude's context during a lesson."""
    if d is None or d.get("task") is None:
        return ""
    t = d["task"]
    # Persisted focus value, shown as before in Spanish
    focus_names = {"session": tr("sesion", "session"), "pause": tr("pausa", "pause"),
                   "break": tr("descanso", "break"), "idle": tr("inactivo", "idle")}
    focus = d.get("focus", "")
    return tr("Tarea en curso en Super Productivity: %r (%s), foco: %s",
              "Task in progress in Super Productivity: %r (%s), focus: %s") % (
        t.get("title", ""), t.get("project", ""), focus_names.get(focus, focus))


def _simulate(focus, title, project, tracking=True):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    old = read_state() or {}
    task = old.get("task")
    if title:
        task = {"id": "sim", "title": title, "notes": "", "project": project, "tags": ["estudio"],
                "subtasks": [], "estimate_min": 60, "spent_min": 0, "done": False}
    now = int(time.time() * 1000)
    d = {"ts": now, "event": "simulated", "focus": focus, "focus_since": now, "duration_min": 25,
         "break_min": 1 if focus == "break" else None, "tracking": tracking,
         "tracking_since": now, "task": task}
    # Keep the plugin version marker (its absence means the old plugin: see compat.sp_plugin_is_legacy)
    if "plugin_version" in old:
        d["plugin_version"] = old["plugin_version"]
    with open(STATE_FILE, "w") as f:
        json.dump(d, f, ensure_ascii=False)
    print(tr("estado simulado:", "simulated state:"), d)


if __name__ == "__main__":
    # Old Spanish names of the focus states -> the persisted (English) values written to the file
    focus_aliases = {"sesion": "session", "descanso": "break", "pausa": "pause", "inactivo": "idle"}
    # Extra modes: "play" = tracking a study task without focus mode, "stop" = its timer paused
    if sys.argv[1] == "play" or sys.argv[1] == "stop":
        t = ""
        if len(sys.argv) > 2:
            t = sys.argv[2]
        _simulate("idle", t, sys.argv[3] if len(sys.argv) > 3 else "", sys.argv[1] == "play")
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
