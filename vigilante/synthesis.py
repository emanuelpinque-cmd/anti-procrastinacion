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
        "topic": {"type": "string"},
        "key_points": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["topic", "key_points"],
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
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["multiple", "open"]},
                    "statement": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                    "correct": {"type": "integer"},
                    "expected_answer": {"type": "string"},
                    "distracted_moment": {"type": "boolean"},
                    "subtopic": {"type": "string"},
                },
                "required": ["type", "statement", "options", "correct", "expected_answer",
                             "distracted_moment", "subtopic"],
            },
        },
    },
    "required": ["questions"],
}

GRADING_SCHEMA = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "score": {"type": "number", "minimum": 0, "maximum": 1},
                    "explanation": {"type": "string"},
                },
                "required": ["score", "explanation"],
            },
        },
        "grade": {"type": "number", "minimum": 1, "maximum": 10},
        "grade_comment": {"type": "string"},
        "patterns_comment": {"type": "string"},
        "typical_distractions": {"type": "string"},
    },
    "required": ["results", "grade", "grade_comment", "patterns_comment", "typical_distractions"],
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
    m = cfg["models"]
    text = tr("Materia: %s. %s\n", "Subject: %s. %s\n") % (lesson["subject"], lesson.get("description", ""))
    if topic:
        text = text + tr("Resumen hasta ahora: %s\nPuntos clave hasta ahora: %s\n",
                         "Summary so far: %s\nKey points so far: %s\n") % (topic, "; ".join(points))
    text = text + tr("Actualizá el resumen con las capturas nuevas. 'topic': máximo 80 palabras. "
                     "'key_points': lista acumulada de conceptos concretos vistos (máximo 12).",
                     "Update the summary with the new captures. 'topic': at most 80 words. "
                     "'key_points': cumulative list of concrete concepts seen (at most 12).")
    imgs = []
    for r in captures:
        imgs.append((_label(r), r))
    res, info = claude_cli.ask(m["synthesis"], TOPIC_PROMPT, text, imgs, TOPIC_SCHEMA,
                               m.get("timeout_seconds", 90) * 2, m.get("effort_synthesis", ""))
    info["level"] = 3
    return res, info


def generate_quiz(cfg, lesson, topic, points, captures, distractions, transcript, n_questions,
                  subtopics=None):
    """distractions: list of 'HH:MM what' strings. Returns (dict_or_None, info)."""
    m = cfg["models"]
    model = lesson.get("quiz_model", m["quiz"])
    text = tr("Materia: %s. %s\n", "Subject: %s. %s\n") % (lesson["subject"], lesson.get("description", ""))
    text = text + tr("Resumen de la clase: %s\nPuntos clave: %s\n", "Class summary: %s\nKey points: %s\n") % (
        topic or tr("(sin resumen)", "(no summary)"), "; ".join(points))
    if transcript:
        text = text + tr("Transcripción (parcial):\n%s\n", "Transcript (partial):\n%s\n") % transcript[:6000]
    if distractions:
        text = text + tr("Momentos en que estuvo distraído: %s\n",
                         "Moments when he was distracted: %s\n") % "; ".join(distractions)
    text = text + tr(
        "Generá %d preguntas: mezclá opción múltiple (4 opciones, 'correct' = índice desde 0) y "
        "desarrollo corto ('options' vacía, 'correct' = -1, 'expected_answer' = la respuesta "
        "modelo). Poné más preguntas sobre lo que se vio en los momentos en que estuvo distraído "
        "(marcalas con distracted_moment=true). Las capturas tienen la hora en la etiqueta. "
        "'subtopic': a qué parte del tema corresponde cada pregunta.",
        "Generate %d questions: mix multiple choice (4 options, 'correct' = index from 0) and "
        "short development ('options' empty, 'correct' = -1, 'expected_answer' = the model "
        "answer). Put more questions on what was shown during the moments when he was distracted "
        "(mark them with distracted_moment=true). The captures have the time in the label. "
        "'subtopic': which part of the topic each question corresponds to.") % n_questions
    if subtopics:
        text = text + tr(" Usá como 'subtopic' uno de estos (las subtareas de lo que estudió): %s. "
                         "Repartí las preguntas entre los subtemas que realmente estudió.",
                         " Use one of these as 'subtopic' (the subtasks of what he studied): %s. "
                         "Spread the questions among the subtopics he actually studied.") % "; ".join(subtopics)
    imgs = []
    for r in captures:
        imgs.append((_label(r), r))
    res, info = claude_cli.ask(model, QUIZ_PROMPT, text, imgs, QUIZ_SCHEMA,
                               m.get("timeout_seconds", 90) * 3, m.get("effort_quiz", ""))
    info["level"] = 3
    return res, info


def kind_text(kind):
    """Display text of a persisted question kind ("multiple" / "open")."""
    if kind == "open":
        return tr("desarrollo", "open")
    return kind


def grade(cfg, lesson, questions, answers, distraction_summary, previous_typical):
    """answers: list of strings (for multiple choice, the chosen option text or '')."""
    m = cfg["models"]
    model = lesson.get("quiz_model", m["quiz"])
    lines = [tr("Materia: %s.", "Subject: %s.") % lesson["subject"],
             tr("Corregí la evaluación:", "Grade the quiz:")]
    i = 0
    while i < len(questions):
        p = questions[i]
        lines.append(tr("\nPregunta %d (%s): %s", "\nQuestion %d (%s): %s") % (i + 1, kind_text(p["type"]), p["statement"]))
        if p["type"] == "multiple":
            correct = ""
            if 0 <= p["correct"] < len(p["options"]):
                correct = p["options"][p["correct"]]
            lines.append(tr("Opciones: %s", "Options: %s") % " | ".join(p["options"]))
            lines.append(tr("Correcta: %s", "Correct: %s") % correct)
        else:
            lines.append(tr("Respuesta esperada: %s", "Expected answer: %s") % p["expected_answer"])
        r = ""
        if i < len(answers):
            r = answers[i]
        lines.append(tr("Respuesta del alumno: %s", "Student's answer: %s") % (
            r if r else tr("(sin responder)", "(unanswered)")))
        i = i + 1
    lines.append(tr("\nPara cada pregunta, en orden: puntaje 0-1 y una explicación breve (si está mal, "
                    "explicá el error y cuál es la respuesta correcta). 'grade': 1 a 10. "
                    "'grade_comment': 1-2 oraciones.",
                    "\nFor each question, in order: score 0-1 and a short explanation (if it is wrong, "
                    "explain the mistake and what the correct answer is). 'grade': 1 to 10. "
                    "'grade_comment': 1-2 sentences."))
    lines.append(tr("Además, con su comportamiento en esta clase: %s",
                    "Also, with his behavior in this class: %s") % distraction_summary)
    if previous_typical:
        lines.append(tr("Distracciones típicas de clases anteriores: %s",
                        "Typical distractions from previous classes: %s") % previous_typical)
    lines.append(tr("'patterns_comment': qué patrones de distracción ves y cómo mejorar (directo, "
                    "máximo 4 oraciones). 'typical_distractions': resumen actualizado y corto (máximo "
                    "40 palabras) de sus distracciones típicas, para usar en las próximas clases.",
                    "'patterns_comment': which distraction patterns you see and how to improve (direct, "
                    "at most 4 sentences). 'typical_distractions': updated, short summary (at most "
                    "40 words) of his typical distractions, to use in the next classes."))
    res, info = claude_cli.ask(model, QUIZ_PROMPT, "\n".join(lines), [], GRADING_SCHEMA,
                               m.get("timeout_seconds", 90) * 2, m.get("effort_quiz", ""))
    info["level"] = 3
    return res, info


SPLIT_SCHEMA = {
    "type": "object",
    "properties": {
        "allocation": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"subtask": {"type": "string"}, "minutes": {"type": "number", "minimum": 0}},
                "required": ["subtask", "minutes"],
            },
        },
        "explanation": {"type": "string"},
    },
    "required": ["allocation", "explanation"],
}


def split_time(cfg, parent_task, subtasks, minutes, timeline, topic):
    """Split the study minutes (tracked on "General") among the subtasks.

    timeline: list of "HH:MM what the screen showed". Returns (dict_or_None, info).
    """
    m = cfg["models"]
    text = tr("Estudió %d minutos la tarea %r (registrados en su subtarea 'General').\n"
              "Subtareas: %s\n"
              "Resumen de lo que estudió: %s\n"
              "Lo que se veía en la pantalla en cada revisión:\n%s\n\n"
              "Repartí los minutos entre las subtareas según lo que realmente estudió en cada momento. "
              "Lo que no encaje en ninguna dejalo sin asignar (queda en 'General'). La suma no puede pasar "
              "de %d. Usá los nombres de subtarea exactos. 'explanation': una oración.",
              "He studied %d minutes on the task %r (logged in its 'General' subtask).\n"
              "Subtasks: %s\n"
              "Summary of what he studied: %s\n"
              "What the screen showed at each review:\n%s\n\n"
              "Split the minutes among the subtasks according to what he actually studied at each moment. "
              "Leave whatever does not fit any of them unassigned (it stays in 'General'). The sum cannot exceed "
              "%d. Use the exact subtask names. 'explanation': one sentence.") % (
                 minutes, parent_task, "; ".join(subtasks), topic or tr("(sin resumen)", "(no summary)"),
                 "\n".join(timeline) or tr("(sin revisiones)", "(no reviews)"), minutes)
    res, info = claude_cli.ask(m["synthesis"], TOPIC_PROMPT, text, [], SPLIT_SCHEMA,
                               m.get("timeout_seconds", 90), m.get("effort_synthesis", ""))
    info["level"] = 3
    return res, info
