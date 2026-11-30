"""Level 3 (Sonnet): class topic summary, final quiz and its correction.

- actualizar_tema: every ~15 min, with the new class captures, updates the
  topic summary that Haiku receives as context.
- generar_evaluacion: at the end, 5-8 questions about the real content,
  weighted towards the moments when he was distracted.
- corregir: grades the answers, explains mistakes, gives a 1-10 grade and a
  comment about his distraction patterns.
"""

import logging
import os

from . import claude_cli

log = logging.getLogger("sintesis")

SISTEMA_TEMA = """Sos un asistente que sigue una clase virtual universitaria (Ingeniería en \
Computación) mirando capturas de la ventana de la clase (Meet, diapositivas, pizarras, código). \
Mantenés un resumen breve y fiel de lo que se vio. No inventes contenido que no esté en las \
capturas. Respondé solo con el JSON pedido."""

ESQUEMA_TEMA = {
    "type": "object",
    "properties": {
        "tema": {"type": "string"},
        "puntos_clave": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["tema", "puntos_clave"],
}

SISTEMA_EVAL = """Sos el profesor que toma una mini evaluación al final de una clase virtual \
universitaria (Ingeniería en Computación). Las preguntas tienen que ser sobre el contenido REAL \
que aparece en las capturas y en el resumen, no sobre conocimiento general. Escribí en español \
rioplatense, claro. Respondé solo con el JSON pedido."""

ESQUEMA_EVAL = {
    "type": "object",
    "properties": {
        "preguntas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tipo": {"type": "string", "enum": ["multiple", "desarrollo"]},
                    "enunciado": {"type": "string"},
                    "opciones": {"type": "array", "items": {"type": "string"}},
                    "correcta": {"type": "integer"},
                    "respuesta_esperada": {"type": "string"},
                    "momento_distraido": {"type": "boolean"},
                    "subtema": {"type": "string"},
                },
                "required": ["tipo", "enunciado", "opciones", "correcta", "respuesta_esperada",
                             "momento_distraido", "subtema"],
            },
        },
    },
    "required": ["preguntas"],
}

ESQUEMA_CORRECCION = {
    "type": "object",
    "properties": {
        "resultados": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "puntaje": {"type": "number", "minimum": 0, "maximum": 1},
                    "explicacion": {"type": "string"},
                },
                "required": ["puntaje", "explicacion"],
            },
        },
        "nota": {"type": "number", "minimum": 1, "maximum": 10},
        "comentario_nota": {"type": "string"},
        "comentario_patrones": {"type": "string"},
        "distracciones_tipicas": {"type": "string"},
    },
    "required": ["resultados", "nota", "comentario_nota", "comentario_patrones", "distracciones_tipicas"],
}


def _etiqueta(ruta):
    # Capture files are named HHMMSS.jpg
    nombre = os.path.basename(ruta).split(".")[0]
    if len(nombre) == 6 and nombre.isdigit():
        return "Captura de la clase a las %s:%s:" % (nombre[0:2], nombre[2:4])
    return "Captura de la clase:"


def elegir(rutas, maximo):
    """Pick up to `maximo` captures spread evenly over the list."""
    if len(rutas) <= maximo:
        return list(rutas)
    elegidas = []
    i = 0
    while i < maximo:
        elegidas.append(rutas[int(i * len(rutas) / maximo)])
        i = i + 1
    return elegidas


def actualizar_tema(cfg, clase, tema, puntos, capturas):
    """Returns (dict_or_None, info)."""
    m = cfg["modelos"]
    texto = "Materia: %s. %s\n" % (clase["materia"], clase.get("descripcion", ""))
    if tema:
        texto = texto + "Resumen hasta ahora: %s\nPuntos clave hasta ahora: %s\n" % (tema, "; ".join(puntos))
    texto = texto + ("Actualizá el resumen con las capturas nuevas. 'tema': máximo 80 palabras. "
                     "'puntos_clave': lista acumulada de conceptos concretos vistos (máximo 12).")
    imgs = []
    for r in capturas:
        imgs.append((_etiqueta(r), r))
    res, info = claude_cli.consultar(m["sintesis"], SISTEMA_TEMA, texto, imgs, ESQUEMA_TEMA,
                                     m.get("timeout_segundos", 90) * 2, m.get("effort_sintesis", ""))
    info["nivel"] = 3
    return res, info


def generar_evaluacion(cfg, clase, tema, puntos, capturas, distracciones, transcripcion, n_preguntas,
                       subtemas=None):
    """distracciones: list of 'HH:MM what' strings. Returns (dict_or_None, info)."""
    m = cfg["modelos"]
    modelo = clase.get("modelo_evaluacion", m["evaluacion"])
    texto = "Materia: %s. %s\n" % (clase["materia"], clase.get("descripcion", ""))
    texto = texto + "Resumen de la clase: %s\nPuntos clave: %s\n" % (tema or "(sin resumen)", "; ".join(puntos))
    if transcripcion:
        texto = texto + "Transcripción (parcial):\n%s\n" % transcripcion[:6000]
    if distracciones:
        texto = texto + "Momentos en que estuvo distraído: %s\n" % "; ".join(distracciones)
    texto = texto + (
        "Generá %d preguntas: mezclá opción múltiple (4 opciones, 'correcta' = índice desde 0) y "
        "desarrollo corto ('opciones' vacía, 'correcta' = -1, 'respuesta_esperada' = la respuesta "
        "modelo). Poné más preguntas sobre lo que se vio en los momentos en que estuvo distraído "
        "(marcalas con momento_distraido=true). Las capturas tienen la hora en la etiqueta. "
        "'subtema': a qué parte del tema corresponde cada pregunta." % n_preguntas)
    if subtemas:
        texto = texto + (" Usá como 'subtema' uno de estos (las subtareas de lo que estudió): %s. "
                         "Repartí las preguntas entre los subtemas que realmente estudió." % "; ".join(subtemas))
    imgs = []
    for r in capturas:
        imgs.append((_etiqueta(r), r))
    res, info = claude_cli.consultar(modelo, SISTEMA_EVAL, texto, imgs, ESQUEMA_EVAL,
                                     m.get("timeout_segundos", 90) * 3, m.get("effort_evaluacion", ""))
    info["nivel"] = 3
    return res, info


def corregir(cfg, clase, preguntas, respuestas, resumen_distracciones, tipicas_anteriores):
    """respuestas: list of strings (for multiple choice, the chosen option text or '')."""
    m = cfg["modelos"]
    modelo = clase.get("modelo_evaluacion", m["evaluacion"])
    lineas = ["Materia: %s." % clase["materia"], "Corregí la evaluación:"]
    i = 0
    while i < len(preguntas):
        p = preguntas[i]
        lineas.append("\nPregunta %d (%s): %s" % (i + 1, p["tipo"], p["enunciado"]))
        if p["tipo"] == "multiple":
            correcta = ""
            if 0 <= p["correcta"] < len(p["opciones"]):
                correcta = p["opciones"][p["correcta"]]
            lineas.append("Opciones: %s" % " | ".join(p["opciones"]))
            lineas.append("Correcta: %s" % correcta)
        else:
            lineas.append("Respuesta esperada: %s" % p["respuesta_esperada"])
        r = ""
        if i < len(respuestas):
            r = respuestas[i]
        lineas.append("Respuesta del alumno: %s" % (r if r else "(sin responder)"))
        i = i + 1
    lineas.append("\nPara cada pregunta, en orden: puntaje 0-1 y una explicación breve (si está mal, "
                  "explicá el error y cuál es la respuesta correcta). 'nota': 1 a 10. "
                  "'comentario_nota': 1-2 oraciones.")
    lineas.append("Además, con su comportamiento en esta clase: %s" % resumen_distracciones)
    if tipicas_anteriores:
        lineas.append("Distracciones típicas de clases anteriores: %s" % tipicas_anteriores)
    lineas.append("'comentario_patrones': qué patrones de distracción ves y cómo mejorar (directo, "
                  "máximo 4 oraciones). 'distracciones_tipicas': resumen actualizado y corto (máximo "
                  "40 palabras) de sus distracciones típicas, para usar en las próximas clases.")
    res, info = claude_cli.consultar(modelo, SISTEMA_EVAL, "\n".join(lineas), [], ESQUEMA_CORRECCION,
                                     m.get("timeout_segundos", 90) * 2, m.get("effort_evaluacion", ""))
    info["nivel"] = 3
    return res, info


ESQUEMA_REPARTO = {
    "type": "object",
    "properties": {
        "reparto": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"subtarea": {"type": "string"}, "minutos": {"type": "number", "minimum": 0}},
                "required": ["subtarea", "minutos"],
            },
        },
        "explicacion": {"type": "string"},
    },
    "required": ["reparto", "explicacion"],
}


def repartir_tiempo(cfg, tarea_madre, subtareas, minutos, linea_de_tiempo, tema):
    """Split the study minutes (tracked on "General") among the subtasks.

    linea_de_tiempo: list of "HH:MM what the screen showed". Returns (dict_or_None, info).
    """
    m = cfg["modelos"]
    texto = ("Estudió %d minutos la tarea %r (registrados en su subtarea 'General').\n"
             "Subtareas: %s\n"
             "Resumen de lo que estudió: %s\n"
             "Lo que se veía en la pantalla en cada revisión:\n%s\n\n"
             "Repartí los minutos entre las subtareas según lo que realmente estudió en cada momento. "
             "Lo que no encaje en ninguna dejalo sin asignar (queda en 'General'). La suma no puede pasar "
             "de %d. Usá los nombres de subtarea exactos. 'explicacion': una oración." % (
                 minutos, tarea_madre, "; ".join(subtareas), tema or "(sin resumen)",
                 "\n".join(linea_de_tiempo) or "(sin revisiones)", minutos))
    res, info = claude_cli.consultar(m["sintesis"], SISTEMA_TEMA, texto, [], ESQUEMA_REPARTO,
                                     m.get("timeout_segundos", 90), m.get("effort_sintesis", ""))
    info["nivel"] = 3
    return res, info
