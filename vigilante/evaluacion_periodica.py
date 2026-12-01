"""Periodic evaluation (every few days): Claude judges how you are really doing, with its own criteria.

It does NOT trust the configuration nor what you put in Super Productivity: it looks at objective
data and at what CHANGED, to catch the typical ways of gaming the system:
  - filling SP with tiny tasks or lowering estimates so the plan looks done,
  - ticking tasks as done without verified study time, deleting or ticking the debt task,
  - lowering the daily targets, shrinking the leisure lists, loosening thresholds in the config.

Inputs (last N days): verified study / leisure / dead time (bitácora), the daily plan history,
daily snapshots of SP and of the config (to diff them), session grades, guardian tampering log,
your goals and dates.

Output: grade, honesty verdict, detected tricks with evidence, a message, and Claude's own
minimum of daily study minutes (the "piso"). The daily plan uses max(config/SP target, piso):
lowering targets in the config or in SP does not lower Claude's floor.

Files: ~/.local/share/vigilante/evaluaciones/AAAA-MM-DD.json and .md, snapshots in
~/.local/share/vigilante/fotos/ (SP and config, one per day, kept 60 days).

    uv run python -m vigilante.evaluacion_periodica          # run now
"""

import datetime
import glob
import json
import os
import time

from . import claude_cli

BASE = os.path.expanduser("~/.local/share/vigilante")
FOTOS = os.path.join(BASE, "fotos")
EVALUACIONES = os.path.join(BASE, "evaluaciones")
ULTIMA = os.path.join(EVALUACIONES, "ultima.json")
GUARDIAN_LOG = "/var/log/vigilante/guardian.log"


# ---------------------------------------------------------------------- daily snapshots
def foto_del_dia(cfg, datos_sp):
    """Save today's compact snapshot of SP tasks and of the effective config (overwritten during the day)."""
    os.makedirs(FOTOS, exist_ok=True)
    hoy = datetime.date.today().isoformat()
    if datos_sp:
        tareas = [{"id": t["id"], "titulo": t["titulo"], "hecha": t["hecha"], "estimado": t.get("estimado_min", 0),
                   "gastado": t.get("gastado_min", 0), "etiquetas": t["etiquetas"], "padre": t["padre"],
                   "dueDay": t.get("dueDay")} for t in datos_sp["tareas"]]
        with open(os.path.join(FOTOS, "sp_%s.json" % hoy), "w") as f:
            json.dump(tareas, f, ensure_ascii=False)
    claves = {s: cfg.get(s) for s in ("plan_diario", "listas", "detector", "confianza", "intervalos", "bitacora",
                                      "superproductivity", "musica", "castigos")}
    claves["plan_config_app"] = _cargar(os.path.join(BASE, "plan_config.json"))
    with open(os.path.join(FOTOS, "config_%s.json" % hoy), "w") as f:
        json.dump(claves, f, ensure_ascii=False, sort_keys=True)
    # Keep 60 days
    limite = (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
    for ruta in glob.glob(os.path.join(FOTOS, "*.json")):
        if os.path.basename(ruta).split("_", 1)[1][:10] < limite:
            os.remove(ruta)


def _cargar(ruta):
    try:
        with open(ruta) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def cambios_sp(fechas):
    """Text list of what changed in SP between consecutive daily snapshots."""
    lineas = []
    anterior = None
    for fecha in fechas:
        actual = _cargar(os.path.join(FOTOS, "sp_%s.json" % fecha))
        if actual is None:
            continue
        if anterior is not None:
            antes = {t["id"]: t for t in anterior}
            ahora = {t["id"]: t for t in actual}
            for i, t in ahora.items():
                if i not in antes:
                    lineas.append("%s NUEVA tarea %r (estimado %d min, etiquetas %s)" % (
                        fecha, t["titulo"], t["estimado"], t["etiquetas"]))
                else:
                    a = antes[i]
                    if t["estimado"] < a["estimado"]:
                        lineas.append("%s BAJÓ la estimación de %r: %d -> %d min" % (
                            fecha, t["titulo"], a["estimado"], t["estimado"]))
                    if t["hecha"] and not a["hecha"]:
                        lineas.append("%s TILDADA como hecha %r (tiempo en SP: %d min)" % (
                            fecha, t["titulo"], t["gastado"]))
                    if a["etiquetas"] != t["etiquetas"]:
                        lineas.append("%s cambió etiquetas de %r: %s -> %s" % (
                            fecha, t["titulo"], a["etiquetas"], t["etiquetas"]))
            for i, a in antes.items():
                if i not in ahora:
                    lineas.append("%s BORRADA tarea %r (estimado %d, hecha=%s)" % (
                        fecha, a["titulo"], a["estimado"], a["hecha"]))
        anterior = actual
    return lineas


def cambios_config(fechas):
    lineas = []
    anterior = None
    for fecha in fechas:
        actual = _cargar(os.path.join(FOTOS, "config_%s.json" % fecha))
        if actual is None:
            continue
        if anterior is not None:
            for seccion in sorted(set(actual) | set(anterior)):
                a = anterior.get(seccion) or {}
                b = actual.get(seccion) or {}
                for clave in sorted(set(a) | set(b)):
                    if a.get(clave) != b.get(clave):
                        lineas.append("%s config %s.%s: %s -> %s" % (
                            fecha, seccion, clave, json.dumps(a.get(clave), ensure_ascii=False)[:120],
                            json.dumps(b.get(clave), ensure_ascii=False)[:120]))
        anterior = actual
    return lineas


# ---------------------------------------------------------------------- evaluation
ESQUEMA = {
    "type": "object",
    "properties": {
        "nota": {"type": "number", "minimum": 1, "maximum": 10},
        "honestidad": {"type": "string", "enum": ["bien", "dudosa", "trampa"]},
        "resumen": {"type": "string"},
        "trampas": {"type": "array", "items": {"type": "object", "properties": {
            "que": {"type": "string"}, "evidencia": {"type": "string"}}, "required": ["que", "evidencia"]}},
        "piso_min_diario": {"type": "integer", "minimum": 0, "maximum": 480},
        "piso_motivo": {"type": "string"},
        "mensaje": {"type": "string"},
        "recomendaciones": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["nota", "honestidad", "resumen", "trampas", "piso_min_diario", "piso_motivo", "mensaje",
                 "recomendaciones"],
}

SISTEMA = """Sos el evaluador de un estudiante de ingeniería que instaló, por voluntad propia, un sistema \
anti-procrastinación porque sabe que se autoengaña. Cada pocos días evaluás cómo viene, con TU criterio y \
sentido común: no aceptes su configuración ni su Super Productivity como verdad, porque él mismo los puede \
modificar para que todo parezca cumplido. Lo que vale es el estudio VERIFICADO (minutos en que el vigilante \
lo vio estudiar), sus fechas reales y su rendimiento en las evaluaciones.

Buscá trampas típicas: llenar SP de tareas mínimas o fáciles para sentir avance, bajar estimaciones, tildar \
tareas sin tiempo verificado, borrar o tildar la tarea de deuda, bajar objetivos en la config, sacar sitios de \
la lista de ocio, aflojar umbrales, sesiones cortadas, trampas registradas por el guardián. No inventes: \
citá la evidencia concreta. Si no hay datos suficientes, decilo y sé prudente.

piso_min_diario: los minutos de estudio verificado por día hábil que, con sentido común, necesita para llegar \
bien a sus fechas (no lo que él configuró). El sistema va a exigir como mínimo ese piso. Sé realista: ni \
regalado ni imposible.

mensaje: para él, directo, en español rioplatense, sin vueltas (podés ser duro si corresponde). \
Respondé solo con el JSON pedido."""


def evaluar(cfg, dias=3, modelo=None):
    """Run the evaluation over the last `dias` days. Returns (resultado_dict_or_None, info)."""
    hoy = datetime.date.today()
    fechas = [(hoy - datetime.timedelta(days=i)).isoformat() for i in range(dias, -1, -1)]
    # Only days since the plan started (earlier days were setup and tests)
    desde = cfg.get("plan_diario", {}).get("desde", "2000-01-01")
    fechas = [f for f in fechas if f >= desde] or [hoy.isoformat()]
    # Bitácora daily totals
    bit = []
    for f in fechas:
        r = _cargar(os.path.join(BASE, "bitacora", "dias", f + ".json"))
        if r:
            bit.append("%s %s · momentos: %s" % (f, json.dumps(r["totales_min"]),
                                                  "; ".join("%s %s %d min (antes: %s)" % (m["hora"], m["cat"], m["min"],
                                                                                         m["antes"]) for m in r["momentos"][:6])))
    plan = _cargar(os.path.join(BASE, "plan_diario.json")) or {"dias": {}}
    plan_txt = ["%s objetivo %d, hecho %d, %s, deuda->%d, racha %d" % (
        f, d["objetivo"], d["hecho"], d["resultado"], d["deuda_salida"], d["racha"])
        for f, d in sorted(plan["dias"].items()) if f in fechas]
    # Session reports: grades and tampering
    sesiones = []
    for carpeta in sorted(glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                 "sesiones", "*"))):
        nombre = os.path.basename(carpeta)
        if nombre[:10] in fechas and "Prueba" not in nombre:
            est = _cargar(os.path.join(carpeta, "estadisticas.json")) or {}
            ev = _cargar(os.path.join(carpeta, "evaluacion_resultado.json")) or {}
            sesiones.append("%s: concentrado %s, trampas %s, plan %s, nota %s" % (
                nombre[:40], est.get("veredictos"), est.get("trampas", 0), est.get("plan_resumen", "-"),
                ev.get("nota", "-")))
    guardian = []
    if os.path.exists(GUARDIAN_LOG):
        with open(GUARDIAN_LOG) as f:
            guardian = [l.strip() for l in f if l[:10] in fechas and "TRAMPA" in l]
    per = cfg.get("personal", {})
    texto = "\n".join([
        "Período evaluado: %s a %s." % (fechas[0], fechas[-1]),
        "Él: %s. Objetivos: %s. Próximas fechas: %s." % (per.get("quien", ""), "; ".join(per.get("objetivos", [])),
                                                         "; ".join(per.get("proximas_fechas", [])) or "(no cargadas)"),
        "", "Bitácora por día (minutos por categoría y momentos de ocio/tiempo muerto):", "\n".join(bit) or "(sin datos)",
        "", "Plan diario (objetivo según su config/SP, y lo que hizo verificado):", "\n".join(plan_txt) or "(sin datos)",
        "", "Sesiones (vigilante):", "\n".join(sesiones) or "(ninguna)",
        "", "Cambios en Super Productivity entre días:", "\n".join(cambios_sp(fechas)) or "(sin cambios o sin fotos)",
        "", "Cambios en la configuración entre días:", "\n".join(cambios_config(fechas)) or "(sin cambios o sin fotos)",
        "", "Trampas registradas por el guardián:", "\n".join(guardian) or "(ninguna)",
        "", "Piso anterior que vos mismo fijaste: %s" % ((_cargar(ULTIMA) or {}).get("piso_min_diario", "ninguno")),
    ])
    m = cfg["modelos"]
    if modelo is None:
        modelo = m.get("evaluacion_periodica", "opus")
    res, info = claude_cli.consultar(modelo, SISTEMA, texto, [], ESQUEMA, m.get("timeout_segundos", 90) * 4,
                                     m.get("effort_evaluacion_periodica", "high"))
    if res is None:
        return None, info
    res["fecha"] = hoy.isoformat()
    res["periodo"] = [fechas[0], fechas[-1]]
    res["modelo"] = modelo
    os.makedirs(EVALUACIONES, exist_ok=True)
    with open(os.path.join(EVALUACIONES, hoy.isoformat() + ".json"), "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    with open(ULTIMA, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    with open(os.path.join(EVALUACIONES, hoy.isoformat() + ".md"), "w") as f:
        f.write(markdown(res))
    return res, info


def markdown(r):
    L = ["# Evaluación de Claude — %s (%s a %s, %s)" % (r["fecha"], r["periodo"][0], r["periodo"][1], r["modelo"]),
         "", "**Nota: %s / 10 · Honestidad: %s**" % (r["nota"], r["honestidad"]), "", r["resumen"], "",
         "**Piso de estudio verificado que exige Claude: %d min por día hábil.** %s" % (
             r["piso_min_diario"], r["piso_motivo"]), ""]
    if r["trampas"]:
        L.append("## Trampas detectadas")
        L.append("")
        for t in r["trampas"]:
            L.append("- **%s**: %s" % (t["que"], t["evidencia"]))
        L.append("")
    L.append("## Mensaje")
    L.append("")
    L.append(r["mensaje"])
    L.append("")
    if r["recomendaciones"]:
        L.append("## Recomendaciones")
        L.append("")
        for x in r["recomendaciones"]:
            L.append("- " + x)
    return "\n".join(L) + "\n"


def piso_actual():
    """Claude's floor of daily minutes (0 if none). Used by the daily plan on weekdays."""
    u = _cargar(ULTIMA)
    if not u:
        return 0
    return int(u.get("piso_min_diario", 0))


def vencimiento(cfg, historial_plan):
    """When the next evaluation is due (datetime), or None if there are not enough closed days yet.
    - after an evaluation: that date + cada_dias, at `hora`;
    - the first one: the day after the cada_dias-th closed plan day, at `hora`.
    If the PC is off at that moment it runs as soon as it is on again (now >= due)."""
    ecfg = cfg.get("evaluacion_periodica", {})
    cada = ecfg.get("cada_dias", 3)
    h, m = ecfg.get("hora", "21:00").split(":")
    u = _cargar(ULTIMA)
    if u and u.get("fecha"):
        dia = datetime.date.fromisoformat(u["fecha"]) + datetime.timedelta(days=cada)
    else:
        cerrados = sorted(f for f, d in historial_plan.get("dias", {}).items()
                          if d.get("cerrado") and d.get("resultado") != "libre")
        if len(cerrados) < cada:
            return None
        dia = datetime.date.fromisoformat(cerrados[cada - 1]) + datetime.timedelta(days=1)
    return datetime.datetime.combine(dia, datetime.time(int(h), int(m)))


def toca_evaluar(cada_dias):
    u = _cargar(ULTIMA)
    if not u:
        return True
    try:
        ultima = datetime.date.fromisoformat(u["fecha"])
    except (KeyError, ValueError):
        return True
    return (datetime.date.today() - ultima).days >= cada_dias


if __name__ == "__main__":
    import sys
    from . import config as cfgmod
    cfg = cfgmod.cargar()
    modelo = sys.argv[1] if len(sys.argv) > 1 else None
    r, info = evaluar(cfg, cfg.get("evaluacion_periodica", {}).get("dias", 3), modelo)
    if r is None:
        print("falló:", info.get("error"))
    else:
        print(markdown(r))
        print("tokens: %d de entrada, %d de salida" % (info["tokens_in"], info["tokens_out"]))
