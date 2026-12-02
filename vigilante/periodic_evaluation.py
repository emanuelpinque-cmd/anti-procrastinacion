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
minimum of daily study minutes (the "floor"). The daily plan uses max(config/SP target, floor):
lowering targets in the config or in SP does not lower Claude's floor.

Files: ~/.local/share/vigilante/evaluations/YYYY-MM-DD.json and .md, snapshots in
~/.local/share/vigilante/snapshots/ (SP and config, one per day, kept 60 days).
The old Spanish-named files (evaluaciones/, fotos/) are still read (compat) but never written.

    uv run python -m vigilante.periodic_evaluation          # run now
"""

import datetime
import glob
import json
import os
import time

from . import claude_cli
from . import compat
from . import config as cfgmod
from .i18n import tr

BASE = os.path.expanduser("~/.local/share/vigilante")
SNAPSHOTS_DIR = os.path.join(BASE, "snapshots")
EVALUATIONS_DIR = os.path.join(BASE, "evaluations")
LATEST_FILE = os.path.join(EVALUATIONS_DIR, "last.json")
GUARDIAN_LOG = "/var/log/vigilante/guardian.log"


# ---------------------------------------------------------------------- daily snapshots
def save_daily_snapshot(cfg, sp_data):
    """Save today's compact snapshot of SP tasks and of the effective config (overwritten during the day)."""
    os.makedirs(SNAPSHOTS_DIR, exist_ok=True)
    today = datetime.date.today().isoformat()
    if sp_data:
        tasks = [{"id": t["id"], "title": t["title"], "done": t["done"], "estimate": t.get("estimate_min", 0),
                  "spent": t.get("spent_min", 0), "tags": t["tags"], "parent": t["parent"],
                  "dueDay": t.get("dueDay")} for t in sp_data["tasks"]]
        with open(os.path.join(SNAPSHOTS_DIR, "sp_%s.json" % today), "w") as f:
            json.dump(tasks, f, ensure_ascii=False)
    keys = {s: cfg.get(s) for s in ("daily_plan", "lists", "detector", "trust", "intervals", "activity_log",
                                    "superproductivity", "music", "punishments")}
    keys["plan_config_app"] = _load_json(os.path.join(BASE, "plan_config.json"))
    with open(os.path.join(SNAPSHOTS_DIR, "config_%s.json" % today), "w") as f:
        json.dump(keys, f, ensure_ascii=False, sort_keys=True)
    # Keep 60 days
    limit = (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
    for path in glob.glob(os.path.join(SNAPSHOTS_DIR, "*.json")):
        if os.path.basename(path).split("_", 1)[1][:10] < limit:
            os.remove(path)


def _load_json(path):
    # Through compat: reads the old Spanish-named file/folder if the new one does not exist, keys upgraded
    return compat.read_json(path, None)


# Display of persisted English enum values (the Spanish UI shows exactly what it showed before)
def _category_text(cat):
    texts = {"study": tr("estudio", "study"), "leisure": tr("ocio", "leisure"), "music": tr("musica", "music"),
             "dead": tr("muerto", "dead"), "other": tr("otro", "other"), "absent": tr("ausente", "absent")}
    return texts.get(cat, cat)


def _verdict_text(verdict):
    texts = {"focused": tr("concentrado", "focused"), "music": tr("musica", "music"),
             "distracted": tr("distraido", "distracted"), "absent": tr("ausente", "absent"),
             "phone": tr("celular", "phone"), "cheat": tr("trampa", "cheat"), "doubtful": tr("dudoso", "doubtful")}
    return texts.get(verdict, verdict)


def honesty_text(honesty):
    """Display text of the persisted honesty verdict ("good", "doubtful", "cheat")."""
    texts = {"good": tr("bien", "good"), "doubtful": tr("dudosa", "doubtful"), "cheat": tr("trampa", "cheat")}
    return texts.get(honesty, honesty)


def _before_text(text):
    """moments[].before is "<category> (<window title>)": only the category word is displayed mapped."""
    head, sep, rest = text.partition(" (")
    return _category_text(head) + sep + rest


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
                        date, t["title"], t["estimate"], t["tags"]))
                else:
                    a = before[i]
                    if t["estimate"] < a["estimate"]:
                        lines.append(tr("%s BAJÓ la estimación de %r: %d -> %d min",
                                        "%s LOWERED the estimate of %r: %d -> %d min") % (
                            date, t["title"], a["estimate"], t["estimate"]))
                    if t["done"] and not a["done"]:
                        lines.append(tr("%s TILDADA como hecha %r (tiempo en SP: %d min)",
                                        "%s TICKED as done %r (time in SP: %d min)") % (
                            date, t["title"], t["spent"]))
                    if a["tags"] != t["tags"]:
                        lines.append(tr("%s cambió etiquetas de %r: %s -> %s",
                                        "%s changed tags of %r: %s -> %s") % (
                            date, t["title"], a["tags"], t["tags"]))
            for i, a in before.items():
                if i not in now:
                    lines.append(tr("%s BORRADA tarea %r (estimado %d, hecha=%s)",
                                    "%s DELETED task %r (estimate %d, done=%s)") % (
                        date, a["title"], a["estimate"], a["done"]))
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
        "grade": {"type": "number", "minimum": 1, "maximum": 10},
        "honesty": {"type": "string", "enum": ["good", "doubtful", "cheat"]},
        "summary": {"type": "string"},
        "cheats": {"type": "array", "items": {"type": "object", "properties": {
            "what": {"type": "string"}, "evidence": {"type": "string"}}, "required": ["what", "evidence"]}},
        "daily_floor_min": {"type": "integer", "minimum": 0, "maximum": 480},
        "floor_reason": {"type": "string"},
        "message": {"type": "string"},
        "recommendations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["grade", "honesty", "summary", "cheats", "daily_floor_min", "floor_reason", "message",
                 "recommendations"],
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

daily_floor_min: los minutos de estudio verificado por día hábil que, con sentido común, necesita para llegar \
bien a sus fechas (no lo que él configuró). El sistema va a exigir como mínimo ese piso. Sé realista: ni \
regalado ni imposible.

message: para él, directo, en español rioplatense, sin vueltas (podés ser duro si corresponde). \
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

daily_floor_min: the minutes of verified study per working day that, with common sense, he needs to reach his \
dates well (not what he configured). The system will demand at least that floor. Be realistic: neither \
a giveaway nor impossible.

message: for him, direct, in plain English, no beating around the bush (you may be harsh if warranted). \
Answer only with the requested JSON.""")


def evaluate(cfg, days=3, model=None):
    """Run the evaluation over the last `days` days. Returns (result_dict_or_None, info)."""
    today = datetime.date.today()
    dates = [(today - datetime.timedelta(days=i)).isoformat() for i in range(days, -1, -1)]
    # Only days since the plan started (earlier days were setup and tests)
    since = cfg.get("daily_plan", {}).get("since", "2000-01-01")
    dates = [f for f in dates if f >= since] or [today.isoformat()]
    # Activity log daily totals
    log_lines = []
    for f in dates:
        r = _load_json(os.path.join(BASE, "activity_log", "days", f + ".json"))
        if r:
            totals = {_category_text(k): v for k, v in r["totals_min"].items()}
            log_lines.append(tr("%s %s · momentos: %s", "%s %s · moments: %s") % (
                f, json.dumps(totals),
                "; ".join(tr("%s %s %d min (antes: %s)", "%s %s %d min (before: %s)") % (
                    m["time"], _category_text(m["cat"]), m["min"], _before_text(m["before"]))
                    for m in r["moments"][:6])))
    from .daily_plan import result_text
    plan = _load_json(os.path.join(BASE, "daily_plan.json")) or {"days": {}}
    plan_text = [tr("%s objetivo %d, hecho %d, %s, deuda->%d, racha %d",
                    "%s target %d, done %d, %s, debt->%d, streak %d") % (
        f, d["target"], d["done"], result_text(d["result"]), d["debt_out"], d["streak"])
        for f, d in sorted(plan["days"].items()) if f in dates]
    # Session reports: grades and tampering
    sessions = []
    # Sessions live in the configured folder and/or the old "sesiones" (old sessions are never moved)
    folders = []
    for base in cfgmod.sessions_dirs(cfg):
        folders = folders + glob.glob(os.path.join(base, "*"))
    for folder in sorted(folders, key=os.path.basename):
        name = os.path.basename(folder)
        if name[:10] in dates and "Prueba" not in name:
            stats = _load_json(os.path.join(folder, "stats.json")) or {}
            ev = _load_json(os.path.join(folder, "quiz_result.json")) or {}
            verdicts = stats.get("verdicts")
            if isinstance(verdicts, dict):
                verdicts = {_verdict_text(k): v for k, v in verdicts.items()}
            sessions.append(tr("%s: concentrado %s, trampas %s, plan %s, nota %s",
                               "%s: focused %s, cheats %s, plan %s, grade %s") % (
                name[:40], verdicts, stats.get("cheats", 0), stats.get("plan_summary", "-"),
                ev.get("grade", "-")))
    guardian = []
    if os.path.exists(GUARDIAN_LOG):
        with open(GUARDIAN_LOG) as f:
            guardian = [l.strip() for l in f if l[:10] in dates and "TRAMPA" in l]
    personal = cfg.get("personal", {})
    text = "\n".join([
        tr("Período evaluado: %s a %s.", "Evaluated period: %s to %s.") % (dates[0], dates[-1]),
        tr("Él: %s. Objetivos: %s. Próximas fechas: %s.", "Him: %s. Goals: %s. Upcoming dates: %s.") % (
            personal.get("who", ""), "; ".join(personal.get("goals", [])),
            "; ".join(personal.get("next_dates", [])) or tr("(no cargadas)", "(not loaded)")),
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
            (_load_json(LATEST_FILE) or {}).get("daily_floor_min", tr("ninguno", "none"))),
    ])
    m = cfg["models"]
    if model is None:
        model = m.get("periodic_evaluation", "opus")
    res, info = claude_cli.ask(model, SYSTEM_PROMPT, text, [], SCHEMA, m.get("timeout_seconds", 90) * 4,
                               m.get("effort_periodic_evaluation", "high"))
    if res is None:
        return None, info
    res["date"] = today.isoformat()
    res["period"] = [dates[0], dates[-1]]
    res["model"] = model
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
                r["date"], r["period"][0], r["period"][1], r["model"]),
             "", tr("**Nota: %s / 10 · Honestidad: %s**", "**Grade: %s / 10 · Honesty: %s**") % (
                 r["grade"], honesty_text(r["honesty"])), "", r["summary"], "",
             tr("**Piso de estudio verificado que exige Claude: %d min por día hábil.** %s",
                "**Verified-study floor that Claude demands: %d min per working day.** %s") % (
                 r["daily_floor_min"], r["floor_reason"]), ""]
    if r["cheats"]:
        lines.append(tr("## Trampas detectadas", "## Detected cheats"))
        lines.append("")
        for t in r["cheats"]:
            lines.append("- **%s**: %s" % (t["what"], t["evidence"]))
        lines.append("")
    lines.append(tr("## Mensaje", "## Message"))
    lines.append("")
    lines.append(r["message"])
    lines.append("")
    if r["recommendations"]:
        lines.append(tr("## Recomendaciones", "## Recommendations"))
        lines.append("")
        for x in r["recommendations"]:
            lines.append("- " + x)
    return "\n".join(lines) + "\n"


def current_floor():
    """Claude's floor of daily minutes (0 if none). Used by the daily plan on weekdays."""
    latest = _load_json(LATEST_FILE)
    if not latest:
        return 0
    return int(latest.get("daily_floor_min", 0))


def due_time(cfg, plan_history):
    """When the next evaluation is due (datetime), or None if there are not enough closed days yet.
    - after an evaluation: that date + every_days, at `time`;
    - the first one: the day after the every_days-th closed plan day, at `time`.
    If the PC is off at that moment it runs as soon as it is on again (now >= due)."""
    ecfg = cfg.get("periodic_evaluation", {})
    every = ecfg.get("every_days", 3)
    h, m = ecfg.get("time", "21:00").split(":")
    latest = _load_json(LATEST_FILE)
    if latest and latest.get("date"):
        day = datetime.date.fromisoformat(latest["date"]) + datetime.timedelta(days=every)
    else:
        closed = sorted(f for f, d in plan_history.get("days", {}).items()
                        if d.get("closed") and d.get("result") != "free")
        if len(closed) < every:
            return None
        day = datetime.date.fromisoformat(closed[every - 1]) + datetime.timedelta(days=1)
    return datetime.datetime.combine(day, datetime.time(int(h), int(m)))


def is_due(every_days):
    latest = _load_json(LATEST_FILE)
    if not latest:
        return True
    try:
        last = datetime.date.fromisoformat(latest["date"])
    except (KeyError, ValueError):
        return True
    return (datetime.date.today() - last).days >= every_days


if __name__ == "__main__":
    import sys
    cfg = cfgmod.load()
    model = sys.argv[1] if len(sys.argv) > 1 else None
    r, info = evaluate(cfg, cfg.get("periodic_evaluation", {}).get("days", 3), model)
    if r is None:
        print(tr("falló:", "failed:"), info.get("error"))
    else:
        print(markdown(r))
        print(tr("tokens: %d de entrada, %d de salida", "tokens: %d in, %d out") % (info["tokens_in"], info["tokens_out"]))
