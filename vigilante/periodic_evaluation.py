"""Periodic evaluation (every few days): Claude judges how you are really doing, with its own criteria.

It does NOT trust the configuration nor what you put in Super Productivity: it looks at objective
data and at what CHANGED, to catch the typical ways of gaming the system:
  - filling SP with tiny tasks or lowering estimates so the plan looks done,
  - ticking tasks as done without verified study time, deleting or ticking the debt task,
  - lowering the daily targets, shrinking the leisure lists, loosening thresholds in the config.

Inputs (last N days): verified study / leisure / dead time (activity log), the daily plan history,
daily snapshots of SP and of the config (to diff them), session grades, guardian tampering log,
your goals and dates.

Output: grade, honesty verdict, detected tricks with evidence, a message, and Claude's own
minimum of daily study minutes (the "floor"). The daily plan uses max(config/SP target, piso):
lowering targets in the config or in SP does not lower Claude's floor.

Files: ~/.local/share/vigilante/evaluaciones/AAAA-MM-DD.json and .md, snapshots in
~/.local/share/vigilante/fotos/ (SP and config, one per day, kept 60 days).

    uv run python -m vigilante.periodic_evaluation          # run now
"""

import datetime
import glob
import json
import os
import time

from . import claude_cli
from .i18n import tr

BASE = os.path.expanduser("~/.local/share/vigilante")
SNAPSHOTS_DIR = os.path.join(BASE, "fotos")
EVALUATIONS_DIR = os.path.join(BASE, "evaluaciones")
LATEST_FILE = os.path.join(EVALUATIONS_DIR, "ultima.json")
GUARDIAN_LOG = "/var/log/vigilante/guardian.log"


# ---------------------------------------------------------------------- daily snapshots
def save_daily_snapshot(cfg, sp_data):
    """Save today's compact snapshot of SP tasks and of the effective config (overwritten during the day)."""
    os.makedirs(SNAPSHOTS_DIR, exist_ok=True)
    today = datetime.date.today().isoformat()
    if sp_data:
        tasks = [{"id": t["id"], "titulo": t["titulo"], "hecha": t["hecha"], "estimado": t.get("estimado_min", 0),
                  "gastado": t.get("gastado_min", 0), "etiquetas": t["etiquetas"], "padre": t["padre"],
                  "dueDay": t.get("dueDay")} for t in sp_data["tareas"]]
        with open(os.path.join(SNAPSHOTS_DIR, "sp_%s.json" % today), "w") as f:
            json.dump(tasks, f, ensure_ascii=False)
    keys = {s: cfg.get(s) for s in ("plan_diario", "listas", "detector", "confianza", "intervalos", "bitacora",
                                    "superproductivity", "musica", "castigos")}
    keys["plan_config_app"] = _load_json(os.path.join(BASE, "plan_config.json"))
    with open(os.path.join(SNAPSHOTS_DIR, "config_%s.json" % today), "w") as f:
        json.dump(keys, f, ensure_ascii=False, sort_keys=True)
    # Keep 60 days
    limit = (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
    for path in glob.glob(os.path.join(SNAPSHOTS_DIR, "*.json")):
        if os.path.basename(path).split("_", 1)[1][:10] < limit:
            os.remove(path)


def _load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def sp_changes(dates):
    """Text list of what changed in SP between consecutive daily snapshots."""
    lines = []
    previous = None
    for date in dates:
        current = _load_json(os.path.join(SNAPSHOTS_DIR, "sp_%s.json" % date))
        if current is None:
            continue
        if previous is not None:
            before = {t["id"]: t for t in previous}
            now = {t["id"]: t for t in current}
            for i, t in now.items():
                if i not in before:
                    lines.append(tr("%s NUEVA tarea %r (estimado %d min, etiquetas %s)",
                                    "%s NEW task %r (estimate %d min, tags %s)") % (
                        date, t["titulo"], t["estimado"], t["etiquetas"]))
                else:
                    a = before[i]
                    if t["estimado"] < a["estimado"]:
                        lines.append(tr("%s BAJÓ la estimación de %r: %d -> %d min",
                                        "%s LOWERED the estimate of %r: %d -> %d min") % (
                            date, t["titulo"], a["estimado"], t["estimado"]))
                    if t["hecha"] and not a["hecha"]:
                        lines.append(tr("%s TILDADA como hecha %r (tiempo en SP: %d min)",
                                        "%s TICKED as done %r (time in SP: %d min)") % (
                            date, t["titulo"], t["gastado"]))
                    if a["etiquetas"] != t["etiquetas"]:
                        lines.append(tr("%s cambió etiquetas de %r: %s -> %s",
                                        "%s changed tags of %r: %s -> %s") % (
                            date, t["titulo"], a["etiquetas"], t["etiquetas"]))
            for i, a in before.items():
                if i not in now:
                    lines.append(tr("%s BORRADA tarea %r (estimado %d, hecha=%s)",
                                    "%s DELETED task %r (estimate %d, done=%s)") % (
                        date, a["titulo"], a["estimado"], a["hecha"]))
        previous = current
    return lines


def config_changes(dates):
    lines = []
    previous = None
    for date in dates:
        current = _load_json(os.path.join(SNAPSHOTS_DIR, "config_%s.json" % date))
        if current is None:
            continue
        if previous is not None:
            for section in sorted(set(current) | set(previous)):
                a = previous.get(section) or {}
                b = current.get(section) or {}
                for key in sorted(set(a) | set(b)):
                    if a.get(key) != b.get(key):
                        lines.append(tr("%s config %s.%s: %s -> %s", "%s config %s.%s: %s -> %s") % (
                            date, section, key, json.dumps(a.get(key), ensure_ascii=False)[:120],
                            json.dumps(b.get(key), ensure_ascii=False)[:120]))
        previous = current
    return lines


# ---------------------------------------------------------------------- evaluation
SCHEMA = {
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

SYSTEM_PROMPT = tr("""Sos el evaluador de un estudiante de ingeniería que instaló, por voluntad propia, un sistema \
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
Respondé solo con el JSON pedido.""",
                   """You are the evaluator of an engineering student who installed, of his own free will, an \
anti-procrastination system because he knows he fools himself. Every few days you evaluate how he is doing, with YOUR \
criteria and common sense: do not accept his configuration or his Super Productivity as truth, because he himself can \
modify them to make everything look done. What counts is VERIFIED study (minutes in which the watcher \
saw him studying), his real dates and his performance in the quizzes.

Look for typical tricks: filling SP with minimal or easy tasks to feel progress, lowering estimates, ticking \
tasks without verified time, deleting or ticking the debt task, lowering targets in the config, removing sites from \
the leisure list, loosening thresholds, cut-short sessions, tricks logged by the guardian. Do not make things up: \
cite the concrete evidence. If there is not enough data, say so and be prudent.

piso_min_diario: the minutes of verified study per working day that, with common sense, he needs to reach his \
dates well (not what he configured). The system will demand at least that floor. Be realistic: neither \
a giveaway nor impossible.

mensaje: for him, direct, in plain English, no beating around the bush (you may be harsh if warranted). \
Answer only with the requested JSON.""")


def evaluate(cfg, days=3, model=None):
    """Run the evaluation over the last `days` days. Returns (result_dict_or_None, info)."""
    today = datetime.date.today()
    dates = [(today - datetime.timedelta(days=i)).isoformat() for i in range(days, -1, -1)]
    # Only days since the plan started (earlier days were setup and tests)
    since = cfg.get("plan_diario", {}).get("desde", "2000-01-01")
    dates = [f for f in dates if f >= since] or [today.isoformat()]
    # Activity log daily totals
    log_lines = []
    for f in dates:
        r = _load_json(os.path.join(BASE, "bitacora", "dias", f + ".json"))
        if r:
            log_lines.append(tr("%s %s · momentos: %s", "%s %s · moments: %s") % (
                f, json.dumps(r["totales_min"]),
                "; ".join(tr("%s %s %d min (antes: %s)", "%s %s %d min (before: %s)") % (
                    m["hora"], m["cat"], m["min"], m["antes"]) for m in r["momentos"][:6])))
    plan = _load_json(os.path.join(BASE, "plan_diario.json")) or {"dias": {}}
    plan_text = [tr("%s objetivo %d, hecho %d, %s, deuda->%d, racha %d",
                    "%s target %d, done %d, %s, debt->%d, streak %d") % (
        f, d["objetivo"], d["hecho"], d["resultado"], d["deuda_salida"], d["racha"])
        for f, d in sorted(plan["dias"].items()) if f in dates]
    # Session reports: grades and tampering
    sessions = []
    for folder in sorted(glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                "sesiones", "*"))):
        name = os.path.basename(folder)
        if name[:10] in dates and "Prueba" not in name:
            stats = _load_json(os.path.join(folder, "estadisticas.json")) or {}
            ev = _load_json(os.path.join(folder, "evaluacion_resultado.json")) or {}
            sessions.append(tr("%s: concentrado %s, trampas %s, plan %s, nota %s",
                               "%s: focused %s, cheats %s, plan %s, grade %s") % (
                name[:40], stats.get("veredictos"), stats.get("trampas", 0), stats.get("plan_resumen", "-"),
                ev.get("nota", "-")))
    guardian = []
    if os.path.exists(GUARDIAN_LOG):
        with open(GUARDIAN_LOG) as f:
            guardian = [l.strip() for l in f if l[:10] in dates and "TRAMPA" in l]
    personal = cfg.get("personal", {})
    text = "\n".join([
        tr("Período evaluado: %s a %s.", "Evaluated period: %s to %s.") % (dates[0], dates[-1]),
        tr("Él: %s. Objetivos: %s. Próximas fechas: %s.", "Him: %s. Goals: %s. Upcoming dates: %s.") % (
            personal.get("quien", ""), "; ".join(personal.get("objetivos", [])),
            "; ".join(personal.get("proximas_fechas", [])) or tr("(no cargadas)", "(not loaded)")),
        "", tr("Bitácora por día (minutos por categoría y momentos de ocio/tiempo muerto):",
               "Activity log per day (minutes per category and leisure/dead-time moments):"),
        "\n".join(log_lines) or tr("(sin datos)", "(no data)"),
        "", tr("Plan diario (objetivo según su config/SP, y lo que hizo verificado):",
               "Daily plan (target according to his config/SP, and what he verifiably did):"),
        "\n".join(plan_text) or tr("(sin datos)", "(no data)"),
        "", tr("Sesiones (vigilante):", "Sessions (watcher):"), "\n".join(sessions) or tr("(ninguna)", "(none)"),
        "", tr("Cambios en Super Productivity entre días:", "Changes in Super Productivity between days:"),
        "\n".join(sp_changes(dates)) or tr("(sin cambios o sin fotos)", "(no changes or no snapshots)"),
        "", tr("Cambios en la configuración entre días:", "Changes in the configuration between days:"),
        "\n".join(config_changes(dates)) or tr("(sin cambios o sin fotos)", "(no changes or no snapshots)"),
        "", tr("Trampas registradas por el guardián:", "Cheats logged by the guardian:"),
        "\n".join(guardian) or tr("(ninguna)", "(none)"),
        "", tr("Piso anterior que vos mismo fijaste: %s", "Previous floor that you yourself set: %s") % (
            (_load_json(LATEST_FILE) or {}).get("piso_min_diario", tr("ninguno", "none"))),
    ])
    m = cfg["modelos"]
    if model is None:
        model = m.get("evaluacion_periodica", "opus")
    res, info = claude_cli.ask(model, SYSTEM_PROMPT, text, [], SCHEMA, m.get("timeout_segundos", 90) * 4,
                               m.get("effort_evaluacion_periodica", "high"))
    if res is None:
        return None, info
    res["fecha"] = today.isoformat()
    res["periodo"] = [dates[0], dates[-1]]
    res["modelo"] = model
    os.makedirs(EVALUATIONS_DIR, exist_ok=True)
    with open(os.path.join(EVALUATIONS_DIR, today.isoformat() + ".json"), "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    with open(LATEST_FILE, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    with open(os.path.join(EVALUATIONS_DIR, today.isoformat() + ".md"), "w") as f:
        f.write(markdown(res))
    return res, info


def markdown(r):
    lines = [tr("# Evaluación de Claude — %s (%s a %s, %s)", "# Claude's evaluation — %s (%s to %s, %s)") % (
                r["fecha"], r["periodo"][0], r["periodo"][1], r["modelo"]),
             "", tr("**Nota: %s / 10 · Honestidad: %s**", "**Grade: %s / 10 · Honesty: %s**") % (
                 r["nota"], r["honestidad"]), "", r["resumen"], "",
             tr("**Piso de estudio verificado que exige Claude: %d min por día hábil.** %s",
                "**Verified-study floor that Claude demands: %d min per working day.** %s") % (
                 r["piso_min_diario"], r["piso_motivo"]), ""]
    if r["trampas"]:
        lines.append(tr("## Trampas detectadas", "## Detected cheats"))
        lines.append("")
        for t in r["trampas"]:
            lines.append("- **%s**: %s" % (t["que"], t["evidencia"]))
        lines.append("")
    lines.append(tr("## Mensaje", "## Message"))
    lines.append("")
    lines.append(r["mensaje"])
    lines.append("")
    if r["recomendaciones"]:
        lines.append(tr("## Recomendaciones", "## Recommendations"))
        lines.append("")
        for x in r["recomendaciones"]:
            lines.append("- " + x)
    return "\n".join(lines) + "\n"


def current_floor():
    """Claude's floor of daily minutes (0 if none). Used by the daily plan on weekdays."""
    latest = _load_json(LATEST_FILE)
    if not latest:
        return 0
    return int(latest.get("piso_min_diario", 0))


def due_time(cfg, plan_history):
    """When the next evaluation is due (datetime), or None if there are not enough closed days yet.
    - after an evaluation: that date + cada_dias, at `hora`;
    - the first one: the day after the cada_dias-th closed plan day, at `hora`.
    If the PC is off at that moment it runs as soon as it is on again (now >= due)."""
    ecfg = cfg.get("evaluacion_periodica", {})
    every = ecfg.get("cada_dias", 3)
    h, m = ecfg.get("hora", "21:00").split(":")
    latest = _load_json(LATEST_FILE)
    if latest and latest.get("fecha"):
        day = datetime.date.fromisoformat(latest["fecha"]) + datetime.timedelta(days=every)
    else:
        closed = sorted(f for f, d in plan_history.get("dias", {}).items()
                        if d.get("cerrado") and d.get("resultado") != "libre")
        if len(closed) < every:
            return None
        day = datetime.date.fromisoformat(closed[every - 1]) + datetime.timedelta(days=1)
    return datetime.datetime.combine(day, datetime.time(int(h), int(m)))


def is_due(every_days):
    latest = _load_json(LATEST_FILE)
    if not latest:
        return True
    try:
        last = datetime.date.fromisoformat(latest["fecha"])
    except (KeyError, ValueError):
        return True
    return (datetime.date.today() - last).days >= every_days


if __name__ == "__main__":
    import sys
    from . import config as cfgmod
    cfg = cfgmod.load()
    model = sys.argv[1] if len(sys.argv) > 1 else None
    r, info = evaluate(cfg, cfg.get("evaluacion_periodica", {}).get("dias", 3), model)
    if r is None:
        print(tr("falló:", "failed:"), info.get("error"))
    else:
        print(markdown(r))
        print(tr("tokens: %d de entrada, %d de salida", "tokens: %d in, %d out") % (info["tokens_in"], info["tokens_out"]))
