"""Markdown report per class (later also sent by Telegram)."""

import os

from .i18n import tr


# Persisted English values shown as the words the report always used (Spanish: byte-identical)
_VERDICT_NAMES = {"focused": tr("concentrado", "focused"), "music": tr("musica", "music"),
                  "distracted": tr("distraido", "distracted"), "absent": tr("ausente", "absent"),
                  "phone": tr("celular", "phone"), "cheat": tr("trampa", "cheat"),
                  "doubtful": tr("dudoso", "doubtful")}
_ORIGIN_NAMES = {"level0": tr("nivel0", "level0"), "schedule": tr("horario", "schedule")}
_ACTION_NAMES = {"popup (protected app)": tr("popup (app protegida)", "popup (protected app)"),
                 "close tab": tr("cerrar pestaña", "close tab"),
                 "close window": tr("cerrar ventana", "close window"),
                 "kill process": tr("matar proceso", "kill process"),
                 "notification": tr("notificación", "notification"),
                 "did not close: the window no longer exists": tr("no cerré: la ventana ya no existe", "did not close: the window no longer exists"),
                 "did not close: protected tab": tr("no cerré: pestaña protegida", "did not close: protected tab"),
                 "did not close: the tab changed": tr("no cerré: cambió de pestaña", "did not close: the tab changed")}


def _verdict_text(v):
    return _VERDICT_NAMES.get(v, v)


def _origin_text(o):
    return _ORIGIN_NAMES.get(o, o)


def _action_text(text):
    prefix = "simulated: "
    if text.startswith(prefix):
        return tr("simulado: ", "simulated: ") + _action_text(text[len(prefix):])
    if text.startswith("music warning (time ") and text.endswith(")") and text[20:-1].isdigit():
        return tr("advertencia música (%sa vez)", "music warning (time %s)") % text[20:-1]
    return _ACTION_NAMES.get(text, text)


def focus_percent(stats):
    total = stats["reviews"] + stats["skips"]
    focused = stats["verdicts"].get("focused", 0) + stats["skips"]
    if total == 0:
        return None
    return round(100 * focused / total)


def focus_percent_text(stats):
    p = focus_percent(stats)
    if p is None:
        return tr("sin datos (no hubo revisiones)", "no data (there were no reviews)")
    return tr("~%d%% del tiempo", "~%d%% of the time") % p


def generate(session, stats, topic, points, quiz, grading, answers):
    """Write report.md in the session folder. Returns its path."""
    events = session.read_events()
    c = session.lesson
    L = []
    L.append("# %s — %s" % (c["subject"], session.start.strftime("%Y-%m-%d %H:%M")))
    L.append("")
    L.append(tr("## Resumen", "## Summary"))
    L.append("")
    L.append(tr("- **Concentrado:** ", "- **Focused:** ") + focus_percent_text(stats))
    if grading:
        L.append(tr("- **Nota de la evaluación:** %s / 10", "- **Quiz grade:** %s / 10") % grading["grade"])
    else:
        L.append(tr("- **Nota de la evaluación:** sin evaluación", "- **Quiz grade:** no quiz"))
    L.append(tr("- **Distracciones:** %d · **intentos de trampa:** %d", "- **Distractions:** %d · **cheating attempts:** %d") % (
        len([e for e in events if e["type"] == "action"]), stats["cheats"]))
    if c.get("origin") == "superproductivity":
        L.append(tr("- **Sesión de estudio (Super Productivity):** %s", "- **Study session (Super Productivity):** %s") % (stats.get("sp_end") or tr("terminó", "finished")))
        L.append(tr("- **Descansos que se pasaron del tiempo:** %d", "- **Breaks that ran over time:** %d") % stats.get("extended_breaks", 0))
        if stats.get("allocation"):
            L.append("- **%s**" % stats["allocation"])
        if stats.get("plan"):
            state = tr("cumplido", "done") if stats.get("plan_done") else tr("NO cumplido (cortó antes)", "NOT done (stopped early)")
            L.append(tr("- **Plan:** %s → %s: %s", "- **Plan:** %s → %s: %s") % (stats["plan"], state, stats.get("plan_summary", "")))
    L.append("")

    L.append(tr("## Tema de la clase", "## Lesson topic"))
    L.append("")
    L.append(topic or tr("(sin resumen)", "(no summary)"))
    L.append("")
    for p in points:
        L.append("- " + p)
    L.append("")

    L.append(tr("## Distracciones", "## Distractions"))
    L.append("")
    L.append(tr("| Hora | Origen | Castigo | Ventana | Mensaje |", "| Time | Source | Punishment | Window | Message |"))
    L.append("|---|---|---|---|---|")
    for e in events:
        if e["type"] == "action":
            L.append("| %s | %s | %s | %s | %s |" % (e["time"], _origin_text(e["origin"]), _action_text(e["action"]),
                                                    (e.get("title") or "")[:50].replace("|", "/"),
                                                    (e.get("message") or "")[:160].replace("|", "/")))
    L.append("")

    cheats = [e for e in events if e["type"] == "cheat"]
    if cheats:
        L.append(tr("## Intentos de trampa", "## Cheating attempts"))
        L.append("")
        for e in cheats:
            L.append("- %s: %s" % (e["time"], e["reason"]))
        L.append("")

    L.append(tr("## Revisiones de Claude", "## Claude reviews"))
    L.append("")
    L.append(tr("| Hora | Motivo | Modelo | Veredicto | Pantalla | Cámara | Capturas |", "| Time | Reason | Model | Verdict | Screen | Camera | Captures |"))
    L.append("|---|---|---|---|---|---|---|")
    for e in events:
        if e["type"] == "review":
            model = e["model"]
            if e.get("haiku"):
                model = "haiku → " + model
            links = " ".join("[%s](%s)" % ("🖥" if "pantalla" in c or "screen" in c else "📷", c) for c in e.get("captures", []))
            L.append("| %s | %s | %s | %s (%.0f%%) | %s | %s | %s |" % (
                e["time"], e.get("reason", ""), model, _verdict_text(e["verdict"]), e["confidence"] * 100,
                (e.get("screen_sees") or "").replace("|", "/"), (e.get("camera_sees") or "").replace("|", "/"), links))
    L.append("")

    if quiz:
        L.append(tr("## Evaluación", "## Quiz"))
        L.append("")
        i = 0
        while i < len(quiz):
            p = quiz[i]
            sub = " · _%s_" % p["subtopic"] if p.get("subtopic") else ""
            L.append("**%d. %s**%s%s" % (i + 1, p["statement"], sub,
                                         tr(" _(momento distraído)_", " _(distracted moment)_") if p.get("distracted_moment") else ""))
            L.append("")
            if p["type"] == "multiple":
                for o in p["options"]:
                    L.append("- " + o)
                L.append("")
            r = ""
            if i < len(answers):
                r = answers[i]
            L.append(tr("- Tu respuesta: %s", "- Your answer: %s") % (r or tr("(sin responder)", "(not answered)")))
            if grading and i < len(grading["results"]):
                cr = grading["results"][i]
                L.append(tr("- Puntaje: %.1f — %s", "- Score: %.1f — %s") % (cr["score"], cr["explanation"]))
            L.append("")
            i = i + 1
        if grading:
            L.append(tr("**Nota: %s / 10.** %s", "**Grade: %s / 10.** %s") % (grading["grade"], grading["grade_comment"]))
            L.append("")

    if grading:
        L.append(tr("## Patrones y cómo mejorar", "## Patterns and how to improve"))
        L.append("")
        L.append(grading["patterns_comment"])
        L.append("")

    if stats.get("audit"):
        L.append(tr("## Auditoría de la sesión", "## Session audit"))
        L.append("")
        L.append(stats["audit"])
        L.append("")

    L.append(tr("## Consumo", "## Usage"))
    L.append("")
    for m, n in stats["calls"].items():
        L.append(tr("- %s: %d llamadas", "- %s: %d calls") % (m, n))
    L.append(tr("- Tokens: %d de entrada, %d de salida", "- Tokens: %d in, %d out") % (stats["tokens_in"], stats["tokens_out"]))
    L.append(tr("- Revisiones salteadas por el nivel 0 (pantalla sin cambios): %d", "- Reviews skipped by level 0 (screen unchanged): %d") % stats["skips"])
    L.append(tr("- Motivo de las revisiones: %s", "- Reason for the reviews: %s") % ", ".join("%s %d" % (k, v) for k, v in stats.get("reasons", {}).items()))
    L.append(tr("- Fallas de Claude (siguió solo en local): %d", "- Claude failures (kept going locally only): %d") % stats["failures"])
    L.append("")

    path = os.path.join(session.folder, "report.md")
    with open(path, "w") as f:
        f.write("\n".join(L))
    return path
