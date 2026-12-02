"""Level 3 (Sonnet): class topic summary, final quiz and its grading.

- update_topic: every ~15 min, with the new class captures, updates the
  topic summary that Haiku receives as context.
- generate_quiz: at the end, 5-8 questions about the real content,
  weighted towards the moments when he was distracted.
- grade: grades the answers, explains mistakes, gives a 1-10 grade and a
  comment about his distraction patterns.
"""

import logging
import os

from . import claude_cli
from .i18n import tr

log = logging.getLogger("synthesis")

TOPIC_PROMPT = tr("""Sos un asistente que sigue una clase virtual universitaria (Ingeniería en \
Computación) mirando capturas de la ventana de la clase (Meet, diapositivas, pizarras, código). \
Mantenés un resumen breve y fiel de lo que se vio. No inventes contenido que no esté en las \
capturas. Respondé solo con el JSON pedido.""",
                  """You are an assistant that follows a virtual university class (Computer Engineering) \
by looking at captures of the class window (Meet, slides, whiteboards, code). \
You keep a short and faithful summary of what was shown. Do not invent content that is not in the \
captures. Answer only with the requested JSON.""")

TOPIC_SCHEMA = {
    "type": "object",
    "properties": {
        "tema": {"type": "string"},
        "puntos_clave": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["tema", "puntos_clave"],
}

QUIZ_PROMPT = tr("""Sos el profesor que toma una mini evaluación al final de una clase virtual \
universitaria (Ingeniería en Computación). Las preguntas tienen que ser sobre el contenido REAL \
que aparece en las capturas y en el resumen, no sobre conocimiento general. Escribí en español \
rioplatense, claro. Respondé solo con el JSON pedido.""",
                 """You are the professor giving a mini quiz at the end of a virtual university \
class (Computer Engineering). The questions must be about the REAL content that appears in the \
captures and in the summary, not about general knowledge. Write in clear English. \
Answer only with the requested JSON.""")

QUIZ_SCHEMA = {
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

GRADING_SCHEMA = {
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


def _label(path):
    # Capture files are named HHMMSS.jpg
    name = os.path.basename(path).split(".")[0]
    if len(name) == 6 and name.isdigit():
        return tr("Captura de la clase a las %s:%s:", "Class capture at %s:%s:") % (name[0:2], name[2:4])
    return tr("Captura de la clase:", "Class capture:")


def pick_evenly(paths, maximum):
    """Pick up to `maximum` captures spread evenly over the list."""
    if len(paths) <= maximum:
        return list(paths)
    picked = []
    i = 0
    while i < maximum:
        picked.append(paths[int(i * len(paths) / maximum)])
        i = i + 1
    return picked


def update_topic(cfg, lesson, topic, points, captures):
    """Returns (dict_or_None, info)."""
    m = cfg["modelos"]
    text = tr("Materia: %s. %s\n", "Subject: %s. %s\n") % (lesson["materia"], lesson.get("descripcion", ""))
    if topic:
        text = text + tr("Resumen hasta ahora: %s\nPuntos clave hasta ahora: %s\n",
                         "Summary so far: %s\nKey points so far: %s\n") % (topic, "; ".join(points))
    text = text + tr("Actualizá el resumen con las capturas nuevas. 'tema': máximo 80 palabras. "
                     "'puntos_clave': lista acumulada de conceptos concretos vistos (máximo 12).",
                     "Update the summary with the new captures. 'tema': at most 80 words. "
                     "'puntos_clave': cumulative list of concrete concepts seen (at most 12).")
    imgs = []
    for r in captures:
        imgs.append((_label(r), r))
    res, info = claude_cli.ask(m["sintesis"], TOPIC_PROMPT, text, imgs, TOPIC_SCHEMA,
                               m.get("timeout_segundos", 90) * 2, m.get("effort_sintesis", ""))
    info["nivel"] = 3
    return res, info


def generate_quiz(cfg, lesson, topic, points, captures, distractions, transcript, n_questions,
                  subtopics=None):
    """distractions: list of 'HH:MM what' strings. Returns (dict_or_None, info)."""
    m = cfg["modelos"]
    model = lesson.get("modelo_evaluacion", m["evaluacion"])
    text = tr("Materia: %s. %s\n", "Subject: %s. %s\n") % (lesson["materia"], lesson.get("descripcion", ""))
    text = text + tr("Resumen de la clase: %s\nPuntos clave: %s\n", "Class summary: %s\nKey points: %s\n") % (
        topic or tr("(sin resumen)", "(no summary)"), "; ".join(points))
    if transcript:
        text = text + tr("Transcripción (parcial):\n%s\n", "Transcript (partial):\n%s\n") % transcript[:6000]
    if distractions:
        text = text + tr("Momentos en que estuvo distraído: %s\n",
                         "Moments when he was distracted: %s\n") % "; ".join(distractions)
    text = text + tr(
        "Generá %d preguntas: mezclá opción múltiple (4 opciones, 'correcta' = índice desde 0) y "
        "desarrollo corto ('opciones' vacía, 'correcta' = -1, 'respuesta_esperada' = la respuesta "
        "modelo). Poné más preguntas sobre lo que se vio en los momentos en que estuvo distraído "
        "(marcalas con momento_distraido=true). Las capturas tienen la hora en la etiqueta. "
        "'subtema': a qué parte del tema corresponde cada pregunta.",
        "Generate %d questions: mix multiple choice (4 options, 'correcta' = index from 0) and "
        "short development ('opciones' empty, 'correcta' = -1, 'respuesta_esperada' = the model "
        "answer). Put more questions on what was shown during the moments when he was distracted "
        "(mark them with momento_distraido=true). The captures have the time in the label. "
        "'subtema': which part of the topic each question corresponds to.") % n_questions
    if subtopics:
        text = text + tr(" Usá como 'subtema' uno de estos (las subtareas de lo que estudió): %s. "
                         "Repartí las preguntas entre los subtemas que realmente estudió.",
                         " Use one of these as 'subtema' (the subtasks of what he studied): %s. "
                         "Spread the questions among the subtopics he actually studied.") % "; ".join(subtopics)
    imgs = []
    for r in captures:
        imgs.append((_label(r), r))
    res, info = claude_cli.ask(model, QUIZ_PROMPT, text, imgs, QUIZ_SCHEMA,
                               m.get("timeout_segundos", 90) * 3, m.get("effort_evaluacion", ""))
    info["nivel"] = 3
    return res, info


def grade(cfg, lesson, questions, answers, distraction_summary, previous_typical):
    """answers: list of strings (for multiple choice, the chosen option text or '')."""
    m = cfg["modelos"]
    model = lesson.get("modelo_evaluacion", m["evaluacion"])
    lines = [tr("Materia: %s.", "Subject: %s.") % lesson["materia"],
             tr("Corregí la evaluación:", "Grade the quiz:")]
    i = 0
    while i < len(questions):
        p = questions[i]
        lines.append(tr("\nPregunta %d (%s): %s", "\nQuestion %d (%s): %s") % (i + 1, p["tipo"], p["enunciado"]))
        if p["tipo"] == "multiple":
            correct = ""
            if 0 <= p["correcta"] < len(p["opciones"]):
                correct = p["opciones"][p["correcta"]]
            lines.append(tr("Opciones: %s", "Options: %s") % " | ".join(p["opciones"]))
            lines.append(tr("Correcta: %s", "Correct: %s") % correct)
        else:
            lines.append(tr("Respuesta esperada: %s", "Expected answer: %s") % p["respuesta_esperada"])
        r = ""
        if i < len(answers):
            r = answers[i]
        lines.append(tr("Respuesta del alumno: %s", "Student's answer: %s") % (
            r if r else tr("(sin responder)", "(unanswered)")))
        i = i + 1
    lines.append(tr("\nPara cada pregunta, en orden: puntaje 0-1 y una explicación breve (si está mal, "
                    "explicá el error y cuál es la respuesta correcta). 'nota': 1 a 10. "
                    "'comentario_nota': 1-2 oraciones.",
                    "\nFor each question, in order: score 0-1 and a short explanation (if it is wrong, "
                    "explain the mistake and what the correct answer is). 'nota': 1 to 10. "
                    "'comentario_nota': 1-2 sentences."))
    lines.append(tr("Además, con su comportamiento en esta clase: %s",
                    "Also, with his behavior in this class: %s") % distraction_summary)
    if previous_typical:
        lines.append(tr("Distracciones típicas de clases anteriores: %s",
                        "Typical distractions from previous classes: %s") % previous_typical)
    lines.append(tr("'comentario_patrones': qué patrones de distracción ves y cómo mejorar (directo, "
                    "máximo 4 oraciones). 'distracciones_tipicas': resumen actualizado y corto (máximo "
                    "40 palabras) de sus distracciones típicas, para usar en las próximas clases.",
                    "'comentario_patrones': which distraction patterns you see and how to improve (direct, "
                    "at most 4 sentences). 'distracciones_tipicas': updated, short summary (at most "
                    "40 words) of his typical distractions, to use in the next classes."))
    res, info = claude_cli.ask(model, QUIZ_PROMPT, "\n".join(lines), [], GRADING_SCHEMA,
                               m.get("timeout_segundos", 90) * 2, m.get("effort_evaluacion", ""))
    info["nivel"] = 3
    return res, info


SPLIT_SCHEMA = {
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


def split_time(cfg, parent_task, subtasks, minutes, timeline, topic):
    """Split the study minutes (tracked on "General") among the subtasks.

    timeline: list of "HH:MM what the screen showed". Returns (dict_or_None, info).
    """
    m = cfg["modelos"]
    text = tr("Estudió %d minutos la tarea %r (registrados en su subtarea 'General').\n"
              "Subtareas: %s\n"
              "Resumen de lo que estudió: %s\n"
              "Lo que se veía en la pantalla en cada revisión:\n%s\n\n"
              "Repartí los minutos entre las subtareas según lo que realmente estudió en cada momento. "
              "Lo que no encaje en ninguna dejalo sin asignar (queda en 'General'). La suma no puede pasar "
              "de %d. Usá los nombres de subtarea exactos. 'explicacion': una oración.",
              "He studied %d minutes on the task %r (logged in its 'General' subtask).\n"
              "Subtasks: %s\n"
              "Summary of what he studied: %s\n"
              "What the screen showed at each review:\n%s\n\n"
              "Split the minutes among the subtasks according to what he actually studied at each moment. "
              "Leave whatever does not fit any of them unassigned (it stays in 'General'). The sum cannot exceed "
              "%d. Use the exact subtask names. 'explicacion': one sentence.") % (
                 minutes, parent_task, "; ".join(subtasks), topic or tr("(sin resumen)", "(no summary)"),
                 "\n".join(timeline) or tr("(sin revisiones)", "(no reviews)"), minutes)
    res, info = claude_cli.ask(m["sintesis"], TOPIC_PROMPT, text, [], SPLIT_SCHEMA,
                               m.get("timeout_segundos", 90), m.get("effort_sintesis", ""))
    info["nivel"] = 3
    return res, info
