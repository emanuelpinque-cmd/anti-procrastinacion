"""Markdown report per class (later also sent by Telegram)."""

import os


def porcentaje_concentrado(stats):
    total = stats["revisiones"] + stats["salteos"]
    conc = stats["veredictos"].get("concentrado", 0) + stats["salteos"]
    if total == 0:
        return None
    return round(100 * conc / total)


def texto_porcentaje(stats):
    p = porcentaje_concentrado(stats)
    if p is None:
        return "sin datos (no hubo revisiones)"
    return "~%d%% del tiempo" % p


def generar(sesion, stats, tema, puntos, evaluacion, correccion, respuestas):
    """Write reporte.md in the session folder. Returns its path."""
    eventos = sesion.eventos()
    c = sesion.clase
    L = []
    L.append("# %s — %s" % (c["materia"], sesion.inicio.strftime("%Y-%m-%d %H:%M")))
    L.append("")
    L.append("## Resumen")
    L.append("")
    L.append("- **Concentrado:** " + texto_porcentaje(stats))
    if correccion:
        L.append("- **Nota de la evaluación:** %s / 10" % correccion["nota"])
    else:
        L.append("- **Nota de la evaluación:** sin evaluación")
    L.append("- **Distracciones:** %d · **intentos de trampa:** %d" % (
        len([e for e in eventos if e["tipo"] == "accion"]), stats["trampas"]))
    if c.get("origen") == "superproductivity":
        L.append("- **Sesión de estudio (Super Productivity):** %s" % (stats.get("fin_sp") or "terminó"))
        L.append("- **Descansos que se pasaron del tiempo:** %d" % stats.get("descansos_extendidos", 0))
        if stats.get("reparto"):
            L.append("- **%s**" % stats["reparto"])
        if stats.get("plan"):
            estado = "cumplido" if stats.get("plan_cumplido") else "NO cumplido (cortó antes)"
            L.append("- **Plan:** %s → %s: %s" % (stats["plan"], estado, stats.get("plan_resumen", "")))
    L.append("")

    L.append("## Tema de la clase")
    L.append("")
    L.append(tema or "(sin resumen)")
    L.append("")
    for p in puntos:
        L.append("- " + p)
    L.append("")

    L.append("## Distracciones")
    L.append("")
    L.append("| Hora | Origen | Castigo | Ventana | Mensaje |")
    L.append("|---|---|---|---|---|")
    for e in eventos:
        if e["tipo"] == "accion":
            L.append("| %s | %s | %s | %s | %s |" % (e["hora"], e["origen"], e["accion"],
                                                    (e.get("titulo") or "")[:50].replace("|", "/"),
                                                    (e.get("mensaje") or "")[:160].replace("|", "/")))
    L.append("")

    trampas = [e for e in eventos if e["tipo"] == "trampa"]
    if trampas:
        L.append("## Intentos de trampa")
        L.append("")
        for e in trampas:
            L.append("- %s: %s" % (e["hora"], e["motivo"]))
        L.append("")

    L.append("## Revisiones de Claude")
    L.append("")
    L.append("| Hora | Motivo | Modelo | Veredicto | Pantalla | Cámara | Capturas |")
    L.append("|---|---|---|---|---|---|---|")
    for e in eventos:
        if e["tipo"] == "revision":
            modelo = e["modelo"]
            if e.get("haiku"):
                modelo = "haiku → " + modelo
            links = " ".join("[%s](%s)" % ("🖥" if "pantalla" in c else "📷", c) for c in e.get("capturas", []))
            L.append("| %s | %s | %s | %s (%.0f%%) | %s | %s | %s |" % (
                e["hora"], e.get("motivo", ""), modelo, e["veredicto"], e["confianza"] * 100,
                (e.get("pantalla_ve") or "").replace("|", "/"), (e.get("camara_ve") or "").replace("|", "/"), links))
    L.append("")

    if evaluacion:
        L.append("## Evaluación")
        L.append("")
        i = 0
        while i < len(evaluacion):
            p = evaluacion[i]
            sub = " · _%s_" % p["subtema"] if p.get("subtema") else ""
            L.append("**%d. %s**%s%s" % (i + 1, p["enunciado"], sub,
                                         " _(momento distraído)_" if p.get("momento_distraido") else ""))
            L.append("")
            if p["tipo"] == "multiple":
                for o in p["opciones"]:
                    L.append("- " + o)
                L.append("")
            r = ""
            if i < len(respuestas):
                r = respuestas[i]
            L.append("- Tu respuesta: %s" % (r or "(sin responder)"))
            if correccion and i < len(correccion["resultados"]):
                cr = correccion["resultados"][i]
                L.append("- Puntaje: %.1f — %s" % (cr["puntaje"], cr["explicacion"]))
            L.append("")
            i = i + 1
        if correccion:
            L.append("**Nota: %s / 10.** %s" % (correccion["nota"], correccion["comentario_nota"]))
            L.append("")

    if correccion:
        L.append("## Patrones y cómo mejorar")
        L.append("")
        L.append(correccion["comentario_patrones"])
        L.append("")

    if stats.get("auditoria"):
        L.append("## Auditoría de la sesión")
        L.append("")
        L.append(stats["auditoria"])
        L.append("")

    L.append("## Consumo")
    L.append("")
    for m, n in stats["llamadas"].items():
        L.append("- %s: %d llamadas" % (m, n))
    L.append("- Tokens: %d de entrada, %d de salida" % (stats["tokens_in"], stats["tokens_out"]))
    L.append("- Revisiones salteadas por el nivel 0 (pantalla sin cambios): %d" % stats["salteos"])
    L.append("- Motivo de las revisiones: %s" % ", ".join("%s %d" % (k, v) for k, v in stats.get("motivos", {}).items()))
    L.append("- Fallas de Claude (siguió solo en local): %d" % stats["fallas"])
    L.append("")

    ruta = os.path.join(sesion.carpeta, "reporte.md")
    with open(ruta, "w") as f:
        f.write("\n".join(L))
    return ruta
