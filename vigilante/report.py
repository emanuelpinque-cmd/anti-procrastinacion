"""Markdown report per class (later also sent by Telegram)."""

import os

from .i18n import tr


def focus_percent(stats):
    total = stats["revisiones"] + stats["salteos"]
    focused = stats["veredictos"].get("concentrado", 0) + stats["salteos"]
    if total == 0:
        return None
    return round(100 * focused / total)


def focus_percent_text(stats):
    p = focus_percent(stats)
    if p is None:
        return tr("sin datos (no hubo revisiones)", "no data (there were no reviews)")
    return tr("~%d%% del tiempo", "~%d%% of the time") % p


def generate(session, stats, topic, points, quiz, grading, answers):
    """Write reporte.md in the session folder. Returns its path."""
    events = session.read_events()
    c = session.lesson
    L = []
    L.append("# %s — %s" % (c["materia"], session.start.strftime("%Y-%m-%d %H:%M")))
    L.append("")
    L.append(tr("## Resumen", "## Summary"))
    L.append("")
    L.append(tr("- **Concentrado:** ", "- **Focused:** ") + focus_percent_text(stats))
    if grading:
        L.append(tr("- **Nota de la evaluación:** %s / 10", "- **Quiz grade:** %s / 10") % grading["nota"])
    else:
        L.append(tr("- **Nota de la evaluación:** sin evaluación", "- **Quiz grade:** no quiz"))
    L.append(tr("- **Distracciones:** %d · **intentos de trampa:** %d", "- **Distractions:** %d · **cheating attempts:** %d") % (
        len([e for e in events if e["tipo"] == "accion"]), stats["trampas"]))
    if c.get("origen") == "superproductivity":
        L.append(tr("- **Sesión de estudio (Super Productivity):** %s", "- **Study session (Super Productivity):** %s") % (stats.get("fin_sp") or tr("terminó", "finished")))
        L.append(tr("- **Descansos que se pasaron del tiempo:** %d", "- **Breaks that ran over time:** %d") % stats.get("descansos_extendidos", 0))
        if stats.get("reparto"):
            L.append("- **%s**" % stats["reparto"])
        if stats.get("plan"):
            state = tr("cumplido", "done") if stats.get("plan_cumplido") else tr("NO cumplido (cortó antes)", "NOT done (stopped early)")
            L.append(tr("- **Plan:** %s → %s: %s", "- **Plan:** %s → %s: %s") % (stats["plan"], state, stats.get("plan_resumen", "")))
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
        if e["tipo"] == "accion":
            L.append("| %s | %s | %s | %s | %s |" % (e["hora"], e["origen"], e["accion"],
                                                    (e.get("titulo") or "")[:50].replace("|", "/"),
                                                    (e.get("mensaje") or "")[:160].replace("|", "/")))
    L.append("")

    cheats = [e for e in events if e["tipo"] == "trampa"]
    if cheats:
        L.append(tr("## Intentos de trampa", "## Cheating attempts"))
        L.append("")
        for e in cheats:
            L.append("- %s: %s" % (e["hora"], e["motivo"]))
        L.append("")

    L.append(tr("## Revisiones de Claude", "## Claude reviews"))
    L.append("")
    L.append(tr("| Hora | Motivo | Modelo | Veredicto | Pantalla | Cámara | Capturas |", "| Time | Reason | Model | Verdict | Screen | Camera | Captures |"))
    L.append("|---|---|---|---|---|---|---|")
    for e in events:
        if e["tipo"] == "revision":
            model = e["modelo"]
            if e.get("haiku"):
                model = "haiku → " + model
            links = " ".join("[%s](%s)" % ("🖥" if "pantalla" in c else "📷", c) for c in e.get("capturas", []))
            L.append("| %s | %s | %s | %s (%.0f%%) | %s | %s | %s |" % (
                e["hora"], e.get("motivo", ""), model, e["veredicto"], e["confianza"] * 100,
                (e.get("pantalla_ve") or "").replace("|", "/"), (e.get("camara_ve") or "").replace("|", "/"), links))
    L.append("")

    if quiz:
        L.append(tr("## Evaluación", "## Quiz"))
        L.append("")
        i = 0
        while i < len(quiz):
            p = quiz[i]
            sub = " · _%s_" % p["subtema"] if p.get("subtema") else ""
            L.append("**%d. %s**%s%s" % (i + 1, p["enunciado"], sub,
                                         tr(" _(momento distraído)_", " _(distracted moment)_") if p.get("momento_distraido") else ""))
            L.append("")
            if p["tipo"] == "multiple":
                for o in p["opciones"]:
                    L.append("- " + o)
                L.append("")
            r = ""
            if i < len(answers):
                r = answers[i]
            L.append(tr("- Tu respuesta: %s", "- Your answer: %s") % (r or tr("(sin responder)", "(not answered)")))
            if grading and i < len(grading["resultados"]):
                cr = grading["resultados"][i]
                L.append(tr("- Puntaje: %.1f — %s", "- Score: %.1f — %s") % (cr["puntaje"], cr["explicacion"]))
            L.append("")
            i = i + 1
        if grading:
            L.append(tr("**Nota: %s / 10.** %s", "**Grade: %s / 10.** %s") % (grading["nota"], grading["comentario_nota"]))
            L.append("")

    if grading:
        L.append(tr("## Patrones y cómo mejorar", "## Patterns and how to improve"))
        L.append("")
        L.append(grading["comentario_patrones"])
        L.append("")

    if stats.get("auditoria"):
        L.append(tr("## Auditoría de la sesión", "## Session audit"))
        L.append("")
        L.append(stats["auditoria"])
        L.append("")

    L.append(tr("## Consumo", "## Usage"))
    L.append("")
    for m, n in stats["llamadas"].items():
        L.append(tr("- %s: %d llamadas", "- %s: %d calls") % (m, n))
    L.append(tr("- Tokens: %d de entrada, %d de salida", "- Tokens: %d in, %d out") % (stats["tokens_in"], stats["tokens_out"]))
    L.append(tr("- Revisiones salteadas por el nivel 0 (pantalla sin cambios): %d", "- Reviews skipped by level 0 (screen unchanged): %d") % stats["salteos"])
    L.append(tr("- Motivo de las revisiones: %s", "- Reason for the reviews: %s") % ", ".join("%s %d" % (k, v) for k, v in stats.get("motivos", {}).items()))
    L.append(tr("- Fallas de Claude (siguió solo en local): %d", "- Claude failures (kept going locally only): %d") % stats["fallas"])
    L.append("")

    path = os.path.join(session.folder, "reporte.md")
    with open(path, "w") as f:
        f.write("\n".join(L))
    return path
