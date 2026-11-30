"""Super Productivity integration (reads the file the "Vigilante bridge" plugin writes).

File: ~/.local/state/vigilante/superproductivity.json
    {"ts", "evento", "foco": "sesion"|"pausa"|"descanso"|"inactivo",
     "foco_desde", "duracion_min", "tarea": {titulo, notas, proyecto, etiquetas, subtareas, ...}}

Uses:
  - Study sessions: when a focus session starts in SP, the watcher starts a
    session whose "subject" is the current task. Breaks are not watched.
  - During classes: the current task is extra context for Claude.

Simulate without SP (for tests):
    python -m vigilante.sp sesion "Ejercicios de la guía 3" "Materia X"
    python -m vigilante.sp descanso | pausa | inactivo
    python -m vigilante.sp play "Leer apunte" "Materia Y"   (timer of a study task, no focus mode)
    python -m vigilante.sp stop                         (that timer paused)
"""

import datetime
import json
import os
import sys
import time

RUTA = os.path.expanduser("~/.local/state/vigilante/superproductivity.json")


def leer():
    """Return the state dict, or None if there is no file / it is broken."""
    try:
        with open(RUTA) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def estado_foco(cfg):
    """Return (foco, minutos_en_ese_estado, dict_estado). foco is 'inactivo' if unknown."""
    d = leer()
    if d is None:
        return "inactivo", 0, None
    desde = d.get("foco_desde") or d.get("ts") or 0
    minutos = (time.time() * 1000 - desde) / 60000.0
    return d.get("foco", "inactivo"), minutos, d


def estado_vigilancia(cfg):
    """What the watcher should do now, according to Super Productivity.

    Returns (modo, minutos, limite_min, d):
      "vigilar"  : focus session running, OR tracking a task with a study tag
      "descanso" : focus-mode break (not watched; limite_min = its length)
      "pausa"    : focus paused, or the study task's timer paused (limite_min from config)
      "nada"     : nothing study-related going on
    minutos = how long it has been in that state.
    """
    spcfg = cfg.get("superproductivity", {})
    d = leer()
    if d is None:
        return "nada", 0, 0, None
    ahora = time.time() * 1000
    foco = d.get("foco", "inactivo")
    tarea = d.get("tarea")
    trackeando = d.get("trackeando", False)
    desde_foco = (ahora - (d.get("foco_desde") or ahora)) / 60000.0
    desde_track = (ahora - (d.get("trackeando_desde") or ahora)) / 60000.0

    if foco == "sesion":
        return "vigilar", desde_foco, 0, d
    # A newer play on a study task wins over an old focus pause/break
    if trackeando and tarea is not None and tarea_estudio(cfg, tarea) \
            and (d.get("trackeando_desde") or 0) > (d.get("foco_desde") or 0):
        return "vigilar", desde_track, 0, d
    if foco == "descanso":
        limite = d.get("descanso_min") or spcfg.get("descanso_minutos", 5)
        return "descanso", desde_foco, limite, d
    if foco == "pausa":
        return "pausa", desde_foco, spcfg.get("pausa_minutos", 10), d
    # No focus mode: it depends on the task timer and its tag
    if tarea is not None and tarea_estudio(cfg, tarea) and not tarea.get("hecha", False):
        if trackeando:
            return "vigilar", desde_track, 0, d
        return "pausa", desde_track, spcfg.get("pausa_minutos", 10), d
    return "nada", 0, 0, d


def tarea_estudio(cfg, tarea):
    """Does tracking this task (without focus mode) count as studying? (tag/project filter)"""
    spcfg = cfg.get("superproductivity", {})
    etiquetas = [e.lower() for e in spcfg.get("etiquetas_estudio", ["estudio"])]
    proyectos = [p.lower() for p in spcfg.get("proyectos_estudio", [])]
    for e in tarea.get("etiquetas", []):
        if e.lower() in etiquetas:
            return True
    if tarea.get("proyecto", "").lower() in proyectos:
        return True
    return False


def tarea_cuenta(cfg, tarea):
    """Does this task start a watched study session? (filter by tag/project in the config)"""
    spcfg = cfg.get("superproductivity", {})
    etiquetas = [e.lower() for e in spcfg.get("solo_etiquetas", [])]
    proyectos = [p.lower() for p in spcfg.get("solo_proyectos", [])]
    if not etiquetas and not proyectos:
        return True
    if tarea is None:
        return False
    for e in tarea.get("etiquetas", []):
        if e.lower() in etiquetas:
            return True
    if tarea.get("proyecto", "").lower() in proyectos:
        return True
    return False


def clase_desde_tarea(tarea, duracion_min):
    """Build a 'class' dict (like the schedule ones) from the SP task."""
    ahora = datetime.datetime.now()
    titulo = "Sesión de estudio"
    desc = "Sesión de foco de Super Productivity."
    if tarea is not None:
        titulo = tarea.get("titulo", titulo)
        partes = []
        if tarea.get("proyecto"):
            partes.append("Proyecto: " + tarea["proyecto"] + ".")
        if tarea.get("notas"):
            partes.append("Notas de la tarea: " + tarea["notas"][:400])
        if tarea.get("subtareas"):
            partes.append("Subtareas: " + "; ".join(tarea["subtareas"][:10]))
        if partes:
            desc = " ".join(partes)
    if duracion_min:
        desc = desc + " Duración del bloque de foco: %d min." % duracion_min
    return {
        "dia": "",
        "inicio": ahora.strftime("%H:%M"),
        "fin": "",
        # Safety end: the session really ends when SP says so
        "fin_dt": ahora + datetime.timedelta(hours=6),
        "materia": titulo,
        "descripcion": "Está ESTUDIANDO por su cuenta (no es una clase). Tarea: %s. %s" % (titulo, desc),
        "origen": "superproductivity",
        "tarea_id": tarea.get("id") if tarea else None,
        "tarea_titulo": tarea.get("titulo") if tarea else "",
    }


def texto_contexto(d):
    """One line for Claude's context during a class."""
    if d is None or d.get("tarea") is None:
        return ""
    t = d["tarea"]
    return "Tarea en curso en Super Productivity: %r (%s), foco: %s" % (t.get("titulo", ""), t.get("proyecto", ""),
                                                                          d.get("foco", ""))


def _simular(foco, titulo, proyecto, trackeando=True):
    os.makedirs(os.path.dirname(RUTA), exist_ok=True)
    viejo = leer() or {}
    tarea = viejo.get("tarea")
    if titulo:
        tarea = {"id": "sim", "titulo": titulo, "notas": "", "proyecto": proyecto, "etiquetas": ["estudio"],
                 "subtareas": [], "estimado_min": 60, "gastado_min": 0, "hecha": False}
    ahora = int(time.time() * 1000)
    d = {"ts": ahora, "evento": "simulado", "foco": foco, "foco_desde": ahora, "duracion_min": 25,
         "descanso_min": 1 if foco == "descanso" else None, "trackeando": trackeando,
         "trackeando_desde": ahora, "tarea": tarea}
    with open(RUTA, "w") as f:
        json.dump(d, f, ensure_ascii=False)
    print("estado simulado:", d)


if __name__ == "__main__":
    # Extra modes: "play" = tracking a study task without focus mode, "stop" = its timer paused
    if sys.argv[1] == "play" or sys.argv[1] == "stop":
        t = ""
        if len(sys.argv) > 2:
            t = sys.argv[2]
        _simular("inactivo", t, sys.argv[3] if len(sys.argv) > 3 else "", sys.argv[1] == "play")
        sys.exit(0)
    titulo = ""
    proyecto = ""
    if len(sys.argv) > 2:
        titulo = sys.argv[2]
    if len(sys.argv) > 3:
        proyecto = sys.argv[3]
    _simular(sys.argv[1], titulo, proyecto)
