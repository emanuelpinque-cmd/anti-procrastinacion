"""Send commands to Super Productivity through the Vigilante bridge plugin (v0.3.0+).

Super Productivity must be open with the plugin enabled. The plugin checks
~/.local/state/vigilante/sp_comandos.json every 5 s, runs the commands with the
official API and writes sp_resultados.json (and sp_export.json for "exportar").

    python -m vigilante.sp_cmd export                 # print tasks/projects/tags
    python -m vigilante.sp_cmd file commands.json     # run a list of commands
    (the old Spanish names "exportar" / "archivo" still work)

Commands (JSON list):
    {"op": "addTag", "title": "estudio"}
    {"op": "addProject", "title": "Subject X"}
    {"op": "addTask", "ref": "tp", "title": "...", "notes": "...", "proyecto": "Subject X",
     "etiquetas": ["estudio", "Today"], "estimado_min": 90, "dueDay": "2026-12-05"}
    {"op": "addTask", "title": "subtask", "padre": "ref:tp"}
    {"op": "updateTask", "taskId": "...", "cambios": {"isDone": true}}
    {"op": "exportar"}
"""

import json
import os
import sys
import time

from .i18n import tr

STATE_DIR = os.path.expanduser("~/.local/state/vigilante")
COMMANDS_FILE = os.path.join(STATE_DIR, "sp_comandos.json")
RESULTS_FILE = os.path.join(STATE_DIR, "sp_resultados.json")
EXPORT_FILE = os.path.join(STATE_DIR, "sp_export.json")


def send(commands, wait_seconds=30):
    """Write the commands and wait for the plugin. Returns the results list or None (timeout)."""
    os.makedirs(STATE_DIR, exist_ok=True)
    sent_at = time.time() * 1000
    tmp = COMMANDS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(commands, f, ensure_ascii=False)
    os.rename(tmp, COMMANDS_FILE)
    deadline = time.time() + wait_seconds
    while True:
        if os.path.exists(RESULTS_FILE):
            try:
                with open(RESULTS_FILE) as f:
                    d = json.load(f)
                if d.get("ts", 0) >= sent_at:
                    return d["resultados"]
            except (OSError, json.JSONDecodeError):
                pass
        if time.time() > deadline:
            return None
        time.sleep(0.5)


def export():
    """Ask for a fresh export and return it (dict) or None."""
    before = 0
    if os.path.exists(EXPORT_FILE):
        before = os.path.getmtime(EXPORT_FILE)
    r = send([{"op": "exportar"}])
    if r is None or not os.path.exists(EXPORT_FILE) or os.path.getmtime(EXPORT_FILE) <= before:
        return None
    with open(EXPORT_FILE) as f:
        return json.load(f)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    if sys.argv[1] == "export" or sys.argv[1] == "exportar":
        d = export()
        if d is None:
            print(tr("Sin respuesta: ¿Super Productivity está abierto con el plugin activo (v0.3.0+)?",
                     "No answer: is Super Productivity open with the plugin enabled (v0.3.0+)?"))
            sys.exit(1)
        print(tr("Proyectos:", "Projects:"), ", ".join(p["titulo"] for p in d["proyectos"]))
        print(tr("Etiquetas:", "Tags:"), ", ".join(t["titulo"] for t in d["etiquetas"]))
        for t in d["tareas"]:
            mark = "x" if t["hecha"] else " "
            indent = "    " if t["padre"] else ""
            print("%s[%s] %s  (%s; %s)" % (indent, mark, t["titulo"], t["proyecto"], ", ".join(t["etiquetas"])))
    elif sys.argv[1] == "file" or sys.argv[1] == "archivo":
        with open(sys.argv[2]) as f:
            commands = json.load(f)
        r = send(commands)
        if r is None:
            print(tr("Sin respuesta: ¿Super Productivity está abierto con el plugin activo (v0.3.0+)?",
                     "No answer: is Super Productivity open with the plugin enabled (v0.3.0+)?"))
            sys.exit(1)
        for x in r:
            print("ok " if x["ok"] else "ERR", x["op"], x.get("title") or "", x.get("resultado") or x.get("error") or "")
