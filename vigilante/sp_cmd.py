"""Send commands to Super Productivity through the Vigilante bridge plugin (v0.3.0+).

Super Productivity must be open with the plugin enabled. The plugin checks
~/.local/state/vigilante/sp_commands.json every 5 s, runs the commands with the
official API and writes sp_results.json (and sp_export.json for "export").
The OLD plugin (v0.7.0, until it is reinstalled by hand) uses Spanish file names, keys and ops
(sp_comandos.json, sp_resultados.json, "exportar"...): send() detects it with
compat.sp_plugin_is_legacy and translates the commands, so callers always use the English format.

    python -m vigilante.sp_cmd export                 # print tasks/projects/tags
    python -m vigilante.sp_cmd file commands.json     # run a list of commands
    (the old Spanish names "exportar" / "archivo" still work)

Commands (JSON list):
    {"op": "addTag", "title": "estudio"}
    {"op": "addProject", "title": "Subject X"}
    {"op": "addTask", "ref": "tp", "title": "...", "notes": "...", "project": "Subject X",
     "tags": ["estudio", "Today"], "estimate_min": 90, "dueDay": "2026-12-05"}
    {"op": "addTask", "title": "subtask", "parent": "ref:tp"}
    {"op": "updateTask", "taskId": "...", "changes": {"isDone": true}}
    {"op": "export"}
"""

import json
import os
import sys
import time

from . import compat
from .i18n import tr

STATE_DIR = os.path.expanduser("~/.local/state/vigilante")
# File names of the NEW plugin (the old one uses compat.sp_files(True), chosen on every send)
COMMANDS_FILE = os.path.join(STATE_DIR, compat.sp_files(False)["commands"])
RESULTS_FILE = os.path.join(STATE_DIR, compat.sp_files(False)["results"])
EXPORT_FILE = os.path.join(STATE_DIR, compat.sp_files(False)["export"])
STATE_FILE = os.path.join(STATE_DIR, compat.sp_files(False)["state"])


def plugin_is_legacy():
    """True while the installed Super Productivity plugin is the old Spanish one."""
    return compat.sp_plugin_is_legacy(compat.read_json(STATE_FILE, None))


def send(commands, wait_seconds=30):
    """Write the commands and wait for the plugin. Returns the results list or None (timeout).
    Commands and results are always in the English format (the old plugin is translated here)."""
    os.makedirs(STATE_DIR, exist_ok=True)
    files = compat.sp_files(plugin_is_legacy())
    commands_file = os.path.join(STATE_DIR, files["commands"])
    results_file = os.path.join(STATE_DIR, files["results"])
    legacy = files["commands"] != compat.sp_files(False)["commands"]
    to_send = []
    for c in commands:
        c = compat.upgrade_sp_command(c)           # accepts old Spanish commands too
        if legacy:
            c = compat.to_legacy_sp_command(c)
        to_send.append(c)
    sent_at = time.time() * 1000
    tmp = commands_file + ".tmp"
    with open(tmp, "w") as f:
        json.dump(to_send, f, ensure_ascii=False)
    os.rename(tmp, commands_file)
    deadline = time.time() + wait_seconds
    while True:
        if os.path.exists(results_file):
            d = compat.read_json(results_file, None)
            if d is not None and d.get("ts", 0) >= sent_at:
                return d["results"]
        if time.time() > deadline:
            return None
        time.sleep(0.5)


def export():
    """Ask for a fresh export and return it (dict) or None."""
    before = 0
    if os.path.exists(EXPORT_FILE):
        before = os.path.getmtime(EXPORT_FILE)
    r = send([{"op": "export"}])
    if r is None or not os.path.exists(EXPORT_FILE) or os.path.getmtime(EXPORT_FILE) <= before:
        return None
    return compat.read_json(EXPORT_FILE, None)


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
        print(tr("Proyectos:", "Projects:"), ", ".join(p["title"] for p in d["projects"]))
        print(tr("Etiquetas:", "Tags:"), ", ".join(t["title"] for t in d["tags"]))
        for t in d["tasks"]:
            mark = "x" if t["done"] else " "
            indent = "    " if t["parent"] else ""
            print("%s[%s] %s  (%s; %s)" % (indent, mark, t["title"], t["project"], ", ".join(t["tags"])))
    elif sys.argv[1] == "file" or sys.argv[1] == "archivo":
        with open(sys.argv[2]) as f:
            commands = json.load(f)
        r = send(commands)
        if r is None:
            print(tr("Sin respuesta: ¿Super Productivity está abierto con el plugin activo (v0.3.0+)?",
                     "No answer: is Super Productivity open with the plugin enabled (v0.3.0+)?"))
            sys.exit(1)
        for x in r:
            print("ok " if x["ok"] else "ERR", x["op"], x.get("title") or "", x.get("result") or x.get("error") or "")
