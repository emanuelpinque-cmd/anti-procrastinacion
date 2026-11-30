"""End-of-session audit ("debug"): a big model reviews the whole session and tunes the system.

Opus if the app switch is on, otherwise Sonnet. It receives the session timeline (reviews,
local triggers, verdicts), the camera photos used to label the phone filter (to re-check
them by eye) and the current parameters. It returns:
  - labels to fix  -> applied to the learned examples, the filter is retrained
  - parameter tweaks (only from a whitelist, clamped to safe bounds) -> saved in
    ~/.local/state/vigilante/ajustes.json (applied over config.toml), with history
  - problems and recommendations -> go to the report

Undo all tweaks: delete ~/.local/state/vigilante/ajustes.json
"""

import json
import logging
import os
import time

from . import aprendizaje
from . import claude_cli

log = logging.getLogger("auditoria")

ESTADO_DIR = os.path.expanduser("~/.local/state/vigilante")
AJUSTES = os.path.join(ESTADO_DIR, "ajustes.json")
HISTORIAL = os.path.join(ESTADO_DIR, "ajustes_historial.jsonl")

# Parameters the audit may change: "section.key" -> (min, max, is_integer)
PERMITIDOS = {
    "detector.umbral_celular": (0.2, 0.7, False),
    "detector.umbral_prob": (0.4, 0.9, False),
    "detector.muestras_celular": (1, 4, True),
    "detector.segundos_ausente": (20, 180, True),
    "disparadores.camara_umbral": (0.2, 1.0, False),
    "confianza.baja_falta": (0.2, 1.0, False),
    "confianza.recupera": (0.1, 0.5, False),
    "confianza.gracia_segundos": (20, 90, True),
    "intervalos.revision_min": (180, 900, True),
    "intervalos.revision_max": (300, 1200, True),
    "umbrales.confianza_minima": (0.5, 0.9, False),
}

SISTEMA = """Sos el auditor técnico de un sistema anti-procrastinación. Un estudiante usa un \
vigilante: un detector local (YOLOX) dispara revisiones; Haiku juzga pantalla + cámara; Sonnet \
confirma casos dudosos; un filtro local aprende "celular en uso" con las etiquetas de Claude. \
Tu trabajo: revisar la sesión completa, encontrar errores (falsos positivos, etiquetas mal puestas, \
castigos injustos, cosas que se escaparon, revisiones que gastaron tokens sin necesidad) y proponer \
correcciones concretas. Sé conservador: cambiá parámetros solo si la sesión da evidencia clara. \
Mirá las fotos con cuidado: confundir una mano, una lapicera o la cara con un celular es un error \
común. Respondé solo con el JSON pedido, en español."""

ESQUEMA = {
    "type": "object",
    "properties": {
        "resumen": {"type": "string"},
        "problemas": {"type": "array", "items": {"type": "string"}},
        "etiquetas_corregir": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"ref": {"type": "string"}, "celular_en_mano": {"type": "boolean"},
                               "motivo": {"type": "string"}},
                "required": ["ref", "celular_en_mano", "motivo"],
            },
        },
        "ajustes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"parametro": {"type": "string"}, "valor": {"type": "number"},
                               "motivo": {"type": "string"}},
                "required": ["parametro", "valor", "motivo"],
            },
        },
        "recomendaciones": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["resumen", "problemas", "etiquetas_corregir", "ajustes", "recomendaciones"],
}


def leer_ajustes():
    try:
        with open(AJUSTES) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def aplicar_ajustes(cfg):
    """Overlay the audit tweaks on the loaded config (called by config.cargar)."""
    for clave, valor in leer_ajustes().items():
        if clave in PERMITIDOS:
            seccion, nombre = clave.split(".")
            cfg.setdefault(seccion, {})[nombre] = valor
    return cfg


def _valor(cfg, clave):
    seccion, nombre = clave.split(".")
    return cfg.get(seccion, {}).get(nombre)


def linea_de_tiempo(eventos):
    lineas = []
    for e in eventos:
        t = e["tipo"]
        if t == "revision":
            lineas.append("%s REVISIÓN motivo=%s modelo=%s%s veredicto=%s (%.2f) celular_en_mano=%s | "
                          "pantalla: %s | cámara: %s" % (
                              e["hora"], e.get("motivo", ""), e["modelo"],
                              " (Haiku había dicho %s)" % e["haiku"] if e.get("haiku") else "",
                              e["veredicto"], e["confianza"], e.get("celular_en_mano"),
                              e.get("pantalla_ve", ""), e.get("camara_ve", "")))
        elif t == "accion":
            lineas.append("%s CASTIGO #%s (%s): %s" % (e["hora"], e.get("reincidencia"), e.get("origen"),
                                                       e.get("accion")))
        elif t in ("local", "trampa", "plan", "sistema", "evaluacion", "reparto"):
            datos = {k: v for k, v in e.items() if k not in ("hora", "tipo", "mensaje")}
            lineas.append("%s %s %s" % (e["hora"], t.upper(), json.dumps(datos, ensure_ascii=False)[:200]))
    return "\n".join(lineas)


def auditar(cfg, sesion, stats, carpeta_capturas, usar_opus):
    """Run the audit and apply its corrections. Returns (texto_para_el_reporte, llamada_info)."""
    eventos = sesion.eventos()
    if not any(e["tipo"] == "revision" for e in eventos):
        return "", None

    # Examples learned in this session, with the photo they came from (to re-check them)
    ejemplos = []
    if os.path.exists(aprendizaje.EJEMPLOS):
        with open(aprendizaje.EJEMPLOS) as f:
            for linea in f:
                d = json.loads(linea)
                if d.get("fuente") == "claude" and d.get("ts", 0) >= sesion.inicio.timestamp():
                    ejemplos.append(d)
    imagenes = []
    texto_ej = []
    for d in ejemplos:
        ref = d.get("ref", "")
        texto_ej.append("ref=%s etiqueta_actual=%s features(celular_max=%.2f)" % (
            ref, "celular" if d["y"] == 1 else "sin celular", d["f"][0]))
        ruta = os.path.join(carpeta_capturas, ref) if carpeta_capturas and ref else ""
        # Photos to re-check: every phone label, plus false alarms (max 8 images)
        if ruta and os.path.exists(ruta) and len(imagenes) < 8 and (d["y"] == 1 or d["f"][0] >= 0.3):
            imagenes.append(("Foto ref=%s (etiqueta actual: %s):" % (ref, "celular" if d["y"] == 1 else "sin celular"),
                             ruta))

    parametros = {clave: _valor(cfg, clave) for clave in PERMITIDOS}
    texto = (
        "Materia/tarea: %s\n\nLínea de tiempo de la sesión:\n%s\n\n"
        "Ejemplos que el filtro de celular aprendió en esta sesión (podés corregir su etiqueta por ref):\n%s\n\n"
        "Parámetros actuales (podés proponer cambios SOLO de estos, con límites %s):\n%s\n\n"
        "Estadísticas: %s\n\n"
        "Devolvé: resumen (2-3 oraciones), problemas encontrados, etiquetas_corregir (solo si la foto "
        "muestra claramente lo contrario), ajustes (solo con evidencia clara) y recomendaciones." % (
            sesion.clase["materia"], linea_de_tiempo(eventos), "\n".join(texto_ej) or "(ninguno)",
            json.dumps({k: [v[0], v[1]] for k, v in PERMITIDOS.items()}),
            json.dumps(parametros), json.dumps(stats, ensure_ascii=False)[:1500]))

    m = cfg["modelos"]
    modelo = m.get("auditoria_opus", "opus") if usar_opus else m.get("auditoria", "sonnet")
    res, info = claude_cli.consultar(modelo, SISTEMA, texto, imagenes, ESQUEMA,
                                     m.get("timeout_segundos", 90) * 4, m.get("effort_auditoria", ""))
    info["nivel"] = 4
    if res is None:
        log.warning("La auditoría falló: %s", info["error"])
        return "", info

    salida = ["**Auditoría (%s):** %s" % (modelo, res["resumen"])]
    for p in res["problemas"]:
        salida.append("- Problema: " + p)

    # 1) Fix labels and retrain the filter
    arreglos = {c["ref"]: c for c in res["etiquetas_corregir"]}
    if arreglos and os.path.exists(aprendizaje.EJEMPLOS):
        with open(aprendizaje.EJEMPLOS) as f:
            lineas = f.readlines()
        nuevas = []
        cambiadas = 0
        for linea in lineas:
            d = json.loads(linea)
            c = arreglos.get(d.get("ref", ""))
            if c is not None and d.get("fuente") == "claude":
                nuevo = 1 if c["celular_en_mano"] else 0
                if nuevo != d["y"]:
                    d["y"] = nuevo
                    d["corregido_por"] = modelo
                    cambiadas = cambiadas + 1
                    salida.append("- Etiqueta corregida (%s): %s → %s. %s" % (
                        d["ref"], "celular" if not nuevo else "sin celular",
                        "celular" if nuevo else "sin celular", c["motivo"]))
            nuevas.append(json.dumps(d) + "\n")
        if cambiadas:
            with open(aprendizaje.EJEMPLOS, "w") as f:
                f.writelines(nuevas)
            aprendizaje.entrenar()

    # 2) Parameter tweaks: whitelist + bounds, saved apart from config.toml, with history
    ajustes = leer_ajustes()
    for a in res["ajustes"]:
        clave = a["parametro"]
        if clave not in PERMITIDOS:
            continue
        minimo, maximo, entero = PERMITIDOS[clave]
        valor = min(maximo, max(minimo, a["valor"]))
        if entero:
            valor = int(round(valor))
        anterior = _valor(cfg, clave)
        if anterior == valor:
            continue
        ajustes[clave] = valor
        os.makedirs(ESTADO_DIR, exist_ok=True)
        with open(HISTORIAL, "a") as f:
            f.write(json.dumps({"ts": int(time.time()), "modelo": modelo, "parametro": clave,
                                "antes": anterior, "despues": valor, "motivo": a["motivo"]},
                               ensure_ascii=False) + "\n")
        salida.append("- Ajuste: %s %s → %s. %s" % (clave, anterior, valor, a["motivo"]))
    if res["ajustes"]:
        with open(AJUSTES, "w") as f:
            json.dump(ajustes, f, indent=1)

    for r in res["recomendaciones"]:
        salida.append("- Recomendación: " + r)
    texto_final = "\n".join(salida)
    log.info("Auditoría: %s", res["resumen"])
    return texto_final, info
