"""Send commands to Super Productivity through the Vigilante bridge plugin (v0.3.0+).

Super Productivity must be open with the plugin enabled. The plugin checks
~/.local/state/vigilante/sp_comandos.json every 5 s, runs the commands with the
official API and writes sp_resultados.json (and sp_export.json for "exportar").

    python -m vigilante.sp_cmd exportar               # print tasks/projects/tags
    python -m vigilante.sp_cmd archivo comandos.json  # run a list of commands

Commands (JSON list):
    {"op": "addTag", "title": "estudio"}
    {"op": "addProject", "title": "Materia X"}
    {"op": "addTask", "ref": "tp", "title": "...", "notes": "...", "proyecto": "Materia X",
     "etiquetas": ["estudio", "Today"], "estimado_min": 90, "dueDay": "2026-12-05"}
    {"op": "addTask", "title": "subtarea", "padre": "ref:tp"}
    {"op": "updateTask", "taskId": "...", "cambios": {"isDone": true}}
    {"op": "exportar"}
"""

import json
import os
import sys
import time

DIR = os.path.expanduser("~/.local/state/vigilante")
COMANDOS = os.path.join(DIR, "sp_comandos.json")
RESULTADOS = os.path.join(DIR, "sp_resultados.json")
EXPORT = os.path.join(DIR, "sp_export.json")


def enviar(comandos, espera=30):
    """Write the commands and wait for the plugin. Returns the results list or None (timeout)."""
    os.makedirs(DIR, exist_ok=True)
    enviado = time.time() * 1000
    tmp = COMANDOS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(comandos, f, ensure_ascii=False)
    os.rename(tmp, COMANDOS)
    limite = time.time() + espera
    while True:
        if os.path.exists(RESULTADOS):
            try:
                with open(RESULTADOS) as f:
                    d = json.load(f)
                if d.get("ts", 0) >= enviado:
                    return d["resultados"]
            except (OSError, json.JSONDecodeError):
                pass
        if time.time() > limite:
            return None
        time.sleep(0.5)


def exportar():
    """Ask for a fresh export and return it (dict) or None."""
    antes = 0
    if os.path.exists(EXPORT):
        antes = os.path.getmtime(EXPORT)
    r = enviar([{"op": "exportar"}])
    if r is None or not os.path.exists(EXPORT) or os.path.getmtime(EXPORT) <= antes:
        return None
    with open(EXPORT) as f:
        return json.load(f)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    if sys.argv[1] == "exportar":
        d = exportar()
        if d is None:
            print("Sin respuesta: ¿Super Productivity está abierto con el plugin activo (v0.3.0+)?")
            sys.exit(1)
        print("Proyectos:", ", ".join(p["titulo"] for p in d["proyectos"]))
        print("Etiquetas:", ", ".join(t["titulo"] for t in d["etiquetas"]))
        for t in d["tareas"]:
            marca = "x" if t["hecha"] else " "
            sangria = "    " if t["padre"] else ""
            print("%s[%s] %s  (%s; %s)" % (sangria, marca, t["titulo"], t["proyecto"], ", ".join(t["etiquetas"])))
    elif sys.argv[1] == "archivo":
        with open(sys.argv[2]) as f:
            comandos = json.load(f)
        r = enviar(comandos)
        if r is None:
            print("Sin respuesta: ¿Super Productivity está abierto con el plugin activo (v0.3.0+)?")
            sys.exit(1)
        for x in r:
            print("ok " if x["ok"] else "ERR", x["op"], x.get("title") or "", x.get("resultado") or x.get("error") or "")
