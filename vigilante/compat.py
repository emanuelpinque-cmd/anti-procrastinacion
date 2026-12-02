"""Compatibility layer between the OLD Spanish persisted formats and the NEW English ones.

New code writes English names. Old data (written before the migration) is read through this
module and upgraded in memory. Old files are NEVER modified, renamed or deleted: they stay as
backup (some are protected data of the commitment system: debt, plan history, evaluations).

Stdlib only. Run `python -m vigilante.compat` for the self-test (it reads the real data of this
PC, read-only).

Contents:
  KEYS / TYPED_KEYS / OVERRIDES     Spanish key -> English key
  VALUES / DICT_KEY_VALUES / ...    Spanish enum value -> English enum value, per field
  FILES                             old relative file/folder name -> new name
  KEEP                              things that must stay Spanish (external programs read them)
  upgrade, upgrade_config, upgrade_setting_path, upgrade_sp_command
  find, read_json, read_jsonl_lines
  legacy_watcher_state, sp_plugin_is_legacy, sp_files, to_legacy_sp_command
"""

import json
import os
import re
import tomllib


# ---------------------------------------------------------------------------
# 1. KEYS: Spanish key -> English key (context free; exceptions in TYPED_KEYS / OVERRIDES).
# Keys that are already English or language neutral (ts, id, pid, ok, op, error, f, y, t, c, w, i, s, e,
# fs, ms, n, b, p, min, cat, title, notes, ...) stay out of this table.
# ---------------------------------------------------------------------------
KEYS = {
    # --- config.toml: sections ---
    "clases": "lessons",
    "listas": "lists",
    "modelos": "models",
    "intervalos": "intervals",
    "disparadores": "triggers",
    "confianza": "confidence",          # as a SECTION (dict) it becomes "trust": see TYPED_KEYS
    "umbrales": "thresholds",
    "camara": "camera",
    "musica": "music",
    "castigos": "punishments",
    "reportes": "reports",
    "plan_diario": "daily_plan",
    "evaluacion_periodica": "periodic_evaluation",
    "bitacora": "activity_log",
    "_ruta": "_path",
    # --- config.toml: [general] ---
    "carpeta_sesiones": "sessions_folder",
    "tick_segundos": "tick_seconds",
    "saltear_revisiones": "skip_reviews",
    "max_salteos_seguidos": "max_consecutive_skips",
    "auditoria": "audit",
    "guardar_capturas": "save_captures",
    # --- [[clases]] ---
    "dia": "day",
    "inicio": "start",
    "fin": "end",
    "materia": "subject",
    "descripcion": "description",
    "modelo_evaluacion": "quiz_model",
    # --- [listas] ---
    "apps_permitidas": "allowed_apps",
    "titulos_permitidos": "allowed_titles",
    "apps_prohibidas": "forbidden_apps",
    "titulos_prohibidos": "forbidden_titles",
    "titulos_musica": "music_titles",
    "titulos_sospechosos": "suspicious_titles",
    "nunca_matar": "never_kill",
    # --- [modelos] ---
    "rutina": "routine",
    "escalamiento": "escalation",
    "sintesis": "synthesis",
    "evaluacion": "quiz",
    "timeout_segundos": "timeout_seconds",
    "effort_rutina": "effort_routine",
    "effort_escalamiento": "effort_escalation",
    "effort_sintesis": "effort_synthesis",
    "effort_evaluacion": "effort_quiz",
    "auditoria_opus": "audit_opus",
    "effort_evaluacion_periodica": "effort_periodic_evaluation",
    "effort_auditoria": "effort_audit",
    # --- [intervalos] ---
    "revision_min": "review_min",
    "revision_max": "review_max",
    "revision_tope": "review_cap",
    "racha_para_ampliar": "streak_to_widen",
    "ampliar_segundos": "widen_seconds",
    "modo_alerta_minutos": "alert_mode_minutes",
    "alerta_min": "alert_min",
    "alerta_max": "alert_max",
    "sintesis_minutos": "synthesis_minutes",
    "captura_diapositivas_minutos": "slide_capture_minutes",
    "adelanto_sospecha": "suspicion_advance",
    # --- [disparadores] ---
    "activos": "enabled",
    "espera_segundos": "wait_seconds",
    "min_entre_segundos": "min_between_seconds",
    "ventana_nueva": "new_window",
    "camara_umbral": "camera_threshold",
    # --- [detector] ---
    "activo": "enabled",
    "umbral_minimo": "min_threshold",
    "umbral_celular": "phone_threshold",
    "umbral_prob": "prob_threshold",
    "muestras_celular": "phone_samples",
    "segundos_ausente": "absent_seconds",
    "ignorar_minutos": "ignore_minutes",
    # --- [confianza] (section "trust") ---
    "baja_falta": "drop_per_miss",
    "recupera": "recovery",
    "gracia_segundos": "grace_seconds",
    # --- [umbrales] ---
    "confianza_minima": "min_confidence",
    "hash_distancia": "hash_distance",
    # --- [camara] ---
    "habilitada": "enabled",
    "dispositivo": "device",
    "ancho": "width",
    "alto": "height",
    "ancho_claude": "claude_width",
    "brillo_tapada": "covered_brightness",
    "contraste_tapada": "covered_contrast",
    "diff_congelada": "frozen_diff",
    "muestreo_segundos": "sample_seconds",
    "muestreo_segundos_clase": "sample_seconds_lesson",
    "mantener_abierta_estudio": "keep_open_study",
    "segundos_tapada": "covered_seconds",
    "muestras_congelada": "frozen_samples",
    "frames_descarte": "discard_frames",
    # --- [musica] ---
    "tolerancia": "tolerance",
    "olvido_minutos": "forget_minutes",
    # --- [castigos] ---
    "reset_minutos": "reset_minutes",
    "sonido": "sound",
    # --- [personal] ---
    "quien": "who",
    "objetivos": "goals",
    "proximas_fechas": "next_dates",
    "debilidades": "weaknesses",
    # --- [superproductivity] ---
    "etiquetas_estudio": "study_tags",
    "proyectos_estudio": "study_projects",
    "solo_etiquetas": "only_tags",
    "solo_proyectos": "only_projects",
    "descanso_minutos": "break_minutes",
    "pausa_minutos": "pause_minutes",
    "recordar_cada_minutos": "remind_every_minutes",
    "max_pausa_minutos": "max_pause_minutes",
    "preguntas": "questions",
    # --- [plan] ---
    "pomodoro_minutos": "pomodoro_minutes",
    "descanso_largo_minutos": "long_break_minutes",
    # --- [reportes] ---
    "nombre": "name",
    # --- [plan_diario] ---
    "desde": "since",
    "hora_inicio": "start_time",
    "hora_limite": "deadline_time",
    "tolerancia_ritmo": "pace_tolerance",
    "recordar_cada_min": "remind_every_min",
    "recordar_minimo_min": "remind_minimum_min",
    "interes": "interest",
    "deuda_en_sp": "debt_in_sp",
    "objetivo_desde_sp": "target_from_sp",
    "deuda_maxima_min": "max_debt_min",
    "objetivo_min": "target_min",       # {weekday: minutes}; also plan_config.json
    # --- [evaluacion_periodica] ---
    "activa": "enabled",
    "cada_dias": "every_days",
    "dias": "days",                     # config list, and plan_diario.json {date: record}
    # --- [bitacora] ---
    "ausente_s": "absent_s",
    "muerto_ventana_s": "dead_window_s",
    "muerto_cambios": "dead_changes",
    "clasificar_cada_horas": "classify_every_hours",
    "clasificar_minimo_min": "classify_min_min",
    "estudio_apps": "study_apps",
    "estudio_titulos": "study_titles",
    "ocio_titulos": "leisure_titles",
    "ocio_apps": "leisure_apps",
    # --- events (eventos.jsonl) and their fields ---
    "hora": "time",                     # event "HH:MM:SS", moments "HH:MM", config evaluation time
    "tipo": "type",
    "que": "what",
    "ventana": "window",
    "titulo": "title",
    "vez": "nth",
    "modo": "mode",
    "limite": "limit",
    "reincidencia": "strike",
    "reincidencias": "strikes",
    "origen": "origin",
    "accion": "action",
    "mensaje": "message",
    "motivo": "reason",
    "motivos": "reasons",
    "veredicto": "verdict",
    "veredictos": "verdicts",
    "pantalla_ve": "screen_sees",
    "camara_ve": "camera_sees",
    "explicacion": "explanation",
    "modelo": "model",
    "cambio_camara": "camera_change",
    "capturas": "captures",
    "celular_en_mano": "phone_in_hand",
    "culpable": "culprit",
    "ventana_culpable": "culprit_window",
    "minutos": "minutes",
    "bloque": "block",
    "resumen": "summary",
    "tema": "topic",
    "puntos": "points",
    "reparto": "allocation",
    "nota": "grade",                    # under plan_diario "days" it is a free note: see OVERRIDES
    "segundos": "seconds",
    "nivel": "level",
    "fin_sp": "sp_end",
    # --- estado_vigilante.json (watcher state) ---
    "estado": "state",
    "ultimo": "last",
    "proxima_s": "next_s",
    "carpeta": "folder",
    "personas": "people",
    "celular": "phone",
    "p_celular": "phone_prob",
    # --- estadisticas.json (session stats) ---
    "llamadas": "calls",
    "revisiones": "reviews",
    "salteos": "skips",
    "fallas": "failures",
    "trampas": "cheats",                # stats: int, periodic evaluation: list
    "aprendidos": "learned",
    "falsas_alarmas": "false_alarms",
    "detector_muestras": "detector_samples",
    "disparos_celular": "phone_triggers",
    "disparos_ausencia": "absence_triggers",
    "musica_vistas": "music_seen",
    "descansos_extendidos": "extended_breaks",
    "plan_resumen": "plan_summary",
    "plan_cumplido": "plan_done",
    # --- quiz files (evaluacion_preguntas / respuestas / resultado) and synthesis schema ---
    "enunciado": "statement",
    "opciones": "options",
    "correcta": "correct",
    "respuesta_esperada": "expected_answer",
    "momento_distraido": "distracted_moment",
    "subtema": "subtopic",
    "respuesta": "answer",
    "puntaje": "score",
    "detalle": "detail",
    "comentario_nota": "grade_comment",
    "comentario_patrones": "patterns_comment",
    "resultados": "results",            # quiz results[], sp_resultados.json results[]
    "puntos_clave": "key_points",
    "distracciones_tipicas": "typical_distractions",
    "subtarea": "subtask",
    # --- plan_diario.json / plan_hoy.json / plan_pedido.json ---
    "deuda_min": "debt_min",
    "objetivo": "target",
    "deuda_entrada": "debt_in",
    "deuda_salida": "debt_out",
    "hecho": "done",
    "hecha": "done",                    # SP task: same meaning (gender only)
    "resultado": "result",
    "racha": "streak",
    "cerrado": "closed",
    "fecha": "date",
    "deuda": "debt",
    "tareas": "tasks",
    "estimado": "estimate",
    "esperado": "expected",
    "cantidad": "count",
    # --- ajustes_historial.jsonl / audit schema ---
    "antes": "before",
    "despues": "after",
    "parametro": "parameter",
    "valor": "value",
    "problemas": "problems",
    "etiquetas_corregir": "labels_to_fix",
    "ajustes": "adjustments",
    "recomendaciones": "recommendations",
    # --- periodic evaluation ---
    "honestidad": "honesty",
    "evidencia": "evidence",
    "piso_min_diario": "daily_floor_min",
    "piso_motivo": "floor_reason",
    "periodo": "period",
    # --- bitacora (raw/day files, classifications, usage) ---
    "totales_min": "totals_min",
    "bloques": "blocks",
    "momentos": "moments",
    "principal": "main",
    "categoria": "category",
    "patron": "pattern",
    "patrones": "patterns",
    "titulos": "titles",
    "revisados": "reviewed",
    "uso": "usage",
    # --- Super Productivity state / commands / results / export ---
    "evento": "event",
    "foco": "focus",
    "foco_desde": "focus_since",
    "duracion_min": "duration_min",
    "descanso_min": "break_min",
    "trackeando": "tracking",
    "sesiones_completas": "completed_sessions",
    "modo_foco": "focus_mode",
    "trackeando_desde": "tracking_since",
    "tarea": "task",
    "notas": "notes",
    "proyecto": "project",
    "etiquetas": "tags",
    "subtareas": "subtasks",
    "estimado_min": "estimate_min",
    "gastado_min": "spent_min",
    "gastado": "spent",
    "padre": "parent",
    "proyectos": "projects",
    "tiempo_por_dia_min": "time_per_day_min",
    "cambios": "changes",
    "hacia": "to",
    # --- models/aprendizaje: ejemplos.jsonl, filtro_celular.json ---
    "fuente": "source",
    "corregido_por": "corrected_by",
    "media": "mean",
    "desv": "std",
    "positivos": "positives",
    "acierto": "accuracy",
    "acierto_cv": "accuracy_cv",
    "acierto_regla": "rule_accuracy",
    "usar": "use",
    "nombres": "names",
    # --- in-memory dicts (never written to disk): only here so that fixtures / contexts written with the old
    # names (the regression harness feeds them through upgrade) arrive with the names the code uses now ---
    "clase": "window_class",            # window dict (screen.py)
    "direccion": "address",
    "enfocada": "focused",
    "clasificacion": "classification",
    "ventanas": "windows",              # review context
    "camara_nota": "camera_note",
    "historial": "history",
    "eventos_locales": "local_events",
    "tipicas": "typical",
    "fin_dt": "end_dt",                 # lesson dict
    "tarea_id": "task_id",
    "tarea_titulo": "task_title",
}

# Same Spanish key, different English name depending on the TYPE of its value.
# "confianza": a dict is the config section [confianza] (trust); a number is a review confidence.
TYPED_KEYS = {
    "confianza": {dict: "trust"},
}

# Same Spanish key, different English name depending on the enclosing container. The container is the
# English name of the key the dict hangs from; for the top-level dict of a file it is the stem of the
# NEW file name (see upgrade(obj, ctx) and read_json).
OVERRIDES = {
    # plan_diario.json: {"dias": {date: {..., "nota": "free text written by a human"}}}
    "days": {"nota": "note"},
    # estado_vigilante.json: "confianza" is the trust level (a number), not a verdict confidence
    "watcher_state": {"confianza": "trust"},
}

# Containers (English name) whose dict KEYS are user content (window titles, patterns, free text, model
# names, dates). Their keys are never renamed; their values are upgraded normally.
USER_KEYED = {
    "patterns",           # clasificaciones.json patrones: {window class or title pattern: category}
    "titles",             # clasificaciones.json titulos: {window title: category}
    "reviewed",           # clasificaciones.json revisados: {"app|title": date}
    "reasons",            # estadisticas.json motivos: {free text: count}
    "calls",              # estadisticas.json llamadas: {model name: count}
    "time_per_day_min",   # sp_export tareas[].tiempo_por_dia_min: {date: minutes}
    "days",               # plan_diario.json dias: {date: record} (the records ARE upgraded)
}

# Files (stem of the NEW name) whose top-level keys are config paths ("section.key")
PATH_KEYED_FILES = {"adjustments"}

# Fields whose STRING value is a config path (ajustes_historial.jsonl "parametro")
PATH_VALUE_FIELDS = {"parameter"}


# ---------------------------------------------------------------------------
# 2. VALUES: per-field enum value maps. Keyed by the ENGLISH field name (after key renaming).
# Only exact full-string matches of SCALAR strings are mapped (never list items, except LIST_VALUES), so
# free text and user content (tags, projects, task titles, window titles) are never touched.
# ---------------------------------------------------------------------------
_WEEKDAYS = {"lunes": "monday", "martes": "tuesday", "miercoles": "wednesday", "jueves": "thursday",
             "viernes": "friday", "sabado": "saturday", "domingo": "sunday"}

_CATEGORIES = {"estudio": "study", "ocio": "leisure", "musica": "music", "muerto": "dead", "otro": "other",
               "ausente": "absent"}

_VERDICTS = {"concentrado": "focused", "musica": "music", "distraido": "distracted", "ausente": "absent",
             "celular": "phone", "trampa": "cheat", "dudoso": "doubtful"}

VALUES = {
    # event type (eventos.jsonl) + plan kinds + block kinds + quiz question kinds, all keyed "type"
    "type": {
        "inicio": "start", "local": "local", "revision": "review", "escalamiento": "escalation",
        "accion": "action", "trampa": "cheat", "sistema": "system", "plan": "plan", "sintesis": "synthesis",
        "reparto": "allocation", "evaluacion": "quiz", "llamada": "call", "reset": "reset", "fin": "end",
        "terminar": "finish",                       # plan kind (pomodoro / flow stay the same)
        "foco": "focus", "descanso": "break",       # block kinds
        "desarrollo": "open",                       # quiz question kind ("multiple" stays)
    },
    # watcher state. The Spanish values are what the root guardian reads: see KEEP
    "state": {"vigilando": "watching", "pausa": "pause", "descanso": "break", "esperando": "waiting",
              "terminado": "finished"},
    # bitacora raw sample: field "e" (the key stays a single letter)
    "e": {"vigilando": "watching", "pausa": "pause", "descanso": "break"},
    # watcher "mode" (session origin) and the SP break/pause mode inside "local" events
    "mode": {"horario": "schedule", "pausa": "pause", "descanso": "break"},
    "origin": {"nivel0": "level0", "horario": "schedule"},
    "verdict": dict(_VERDICTS),
    "haiku": dict(_VERDICTS),                       # verdict given by the routine model (None if skipped)
    "category": dict(_CATEGORIES),                  # classify schema (study|leisure|music|other)
    "cat": dict(_CATEGORIES),                       # bitacora blocks[] / moments[]
    # action enum of the review schema. The "action" EVENTS carry display strings: the known ones are
    # mapped in _map_action
    "action": {"ninguna": "none", "avisar": "warn", "cerrar_pestana": "close_tab",
               "cerrar_ventana": "close_window", "matar": "kill"},
    # reason codes of "local" and "system" events
    "what": {
        "prohibida": "forbidden", "camara_ocupada": "camera_busy", "camara_libre": "camera_free",
        "falsa_alarma_aprendida": "learned_false_alarm", "claude_fallo": "claude_failed",
        "musica_tolerada": "music_tolerated", "sp_vuelve": "sp_back", "sp_sesion": "sp_session",
        "sp_descanso": "sp_break", "sp_pausa": "sp_pause", "descanso_extendido": "extended_break",
        "plan_descanso": "plan_break", "plan_foco": "plan_focus", "plan_cumplido": "plan_done",
        "detenido_por_usuario": "stopped_by_user",
    },
    "honesty": {"bien": "good", "dudosa": "doubtful", "trampa": "cheat"},
    # plan_diario.json day result
    "result": {"cumplido": "met", "parcial": "partial", "no cumplido": "not_met", "libre": "free",
               "en curso": "in_progress"},
    "day": dict(_WEEKDAYS),                         # [[clases]] day (the moveTime "day" is a date: untouched)
    # Super Productivity focus state written by the plugin
    "focus": {"sesion": "session", "pausa": "pause", "descanso": "break", "inactivo": "idle"},
    # Super Productivity "evento" (the SP action names like "[FocusMode] ..." stay as they are)
    "event": {"inicio": "start", "tarea": "task", "tarea_pausada": "task_paused",
              "tarea_completada": "task_completed", "simulado": "simulated"},
    "usage": {"clasificar": "classify"},            # consumo.jsonl
    "op": {"exportar": "export", "moverTiempo": "moveTime"},   # SP command ops (the others are English)
}

# Dicts whose KEYS are enum values (keyed by the English name of the container)
DICT_KEY_VALUES = {
    "totals_min": dict(_CATEGORIES),                # bitacora day: minutes per category
    "target_min": dict(_WEEKDAYS),                  # minutes per weekday (config and plan_config.json)
    "verdicts": dict(_VERDICTS),                    # estadisticas.json: count per verdict
}

# Dicts whose VALUES are enum values (their keys are user content)
DICT_VALUE_VALUES = {
    "patterns": dict(_CATEGORIES),
    "titles": dict(_CATEGORIES),
}

# Fields holding a LIST of enum values (the only lists that get mapped)
LIST_VALUES = {
    # filtro_celular.json feature names (the order is persisted; only the names change)
    "names": {"celular_max": "phone_max", "celular_suma": "phone_sum", "n_celulares": "n_phones",
              "dentro_persona": "inside_person", "altura_en_persona": "height_in_person",
              "tamano_rel": "rel_size", "persona_max": "person_max"},
}

# Display strings of "action" events (punishments.py / actions.py). Exact matches only.
_ACTION_TEXT = {
    "popup (app protegida)": "popup (protected app)",
    "cerrar pestaña": "close tab",
    "cerrar ventana": "close window",
    "matar proceso": "kill process",
    "notificación": "notification",
    "no cerré: la ventana ya no existe": "did not close: the window no longer exists",
    "no cerré: pestaña protegida": "did not close: protected tab",
    "no cerré: cambió de pestaña": "did not close: the tab changed",
}
_SIMULATED_ES = "simulado: "
_SIMULATED_EN = "simulated: "


# ---------------------------------------------------------------------------
# 3. FILES: old relative name -> new relative name. Every key is relative to its own base folder:
#   state dir  ~/.local/state/vigilante      share dir  ~/.local/share/vigilante
#   project    <project root>                 session    <project>/sesiones/<session folder>
# Folders and files. The last component of each entry is also used to translate nested paths.
# ---------------------------------------------------------------------------
FILES = {
    # ~/.local/state/vigilante
    "estado_vigilante.json": "watcher_state.json",       # KEEP: the old name is still written (guardian)
    "preferencias.json": "preferences.json",
    "plan_pedido.json": "plan_request.json",
    "plan_hoy.json": "plan_today.json",
    "ajustes.json": "adjustments.json",
    "ajustes_historial.jsonl": "adjustments_history.jsonl",
    "sp_comandos.json": "sp_commands.json",              # OLD SP plugin: still sp_comandos.json, see sp_files()
    "sp_comandos.json.procesado": "sp_commands.json.processed",
    "sp_resultados.json": "sp_results.json",             # OLD SP plugin: still sp_resultados.json
    # (names that do not change: superproductivity.json, sp_export.json, plan_config.json, panel.html)
    # ~/.local/share/vigilante
    "plan_diario.json": "daily_plan.json",
    "bitacora": "activity_log",
    "bitacora/crudo": "activity_log/raw",
    "bitacora/dias": "activity_log/days",
    "bitacora/clasificaciones.json": "activity_log/classifications.json",
    "bitacora/consumo.jsonl": "activity_log/usage.jsonl",
    "evaluaciones": "evaluations",
    "evaluaciones/ultima.json": "evaluations/last.json",
    "fotos": "snapshots",
    # project root
    "sesiones": "sessions",
    "sesiones/distracciones_tipicas.txt": "sessions/typical_distractions.txt",
    "sesiones/app_ultimo.log": "sessions/app_last.log",
    "models/aprendizaje": "models/learning",
    "models/aprendizaje/ejemplos.jsonl": "models/learning/examples.jsonl",
    "models/aprendizaje/importadas.txt": "models/learning/imported.txt",
    "models/aprendizaje/filtro_celular.json": "models/learning/phone_filter.json",
    "models/dataset/celular": "models/dataset/phone",
    "models/dataset/sin_celular": "models/dataset/no_phone",
    # inside a session folder
    "eventos.jsonl": "events.jsonl",
    "estadisticas.json": "stats.json",
    "evaluacion_preguntas.json": "quiz_questions.json",
    "evaluacion_respuestas.json": "quiz_answers.json",
    "evaluacion_resultado.json": "quiz_result.json",
    "reporte.md": "report.md",
    "diapositivas": "slides",
    "capturas": "captures",
    # (names that do not change: vigilante.log, tmp/, the bitacora day .md files YYYY-MM-DD.md)
}


# ---------------------------------------------------------------------------
# 4. KEEP: must stay Spanish because external, unchangeable programs read or run them
# ---------------------------------------------------------------------------
KEEP = [
    # Root guardian (instalar/guardian.py, installed root-owned copy)
    "~/.local/state/vigilante/estado_vigilante.json: the guardian reads keys 'pid', 'materia', 'estado' and the "
    "values 'vigilando' | 'pausa' | 'descanso'. The code keeps writing this minimal legacy copy "
    "(legacy_watcher_state) IN ADDITION to the new watcher_state.json.",
    "/var/log/vigilante/guardian.log: written by the guardian; the line parser looks for the word 'TRAMPA'.",
    "systemd: vigilante-bitacora.service runs `python -m vigilante.bitacora registrar`: the shim "
    "vigilante/bitacora.py and the argument 'registrar' stay. Unit names vigilante-bitacora.service, "
    "vigilante-guardian.service and vigilante.desktop do not change.",
    # Old SP plugin (installed copy; manifest version 0.7.0; plugin.js does NOT write any version)
    "Installed (old) SP plugin keeps writing superproductivity.json, sp_export.json, sp_resultados.json with "
    "Spanish keys/values and keeps reading sp_comandos.json with Spanish ops and fields until the user "
    "reinstalls it. The NEW plugin must write `plugin_version` in superproductivity.json; its absence means "
    "legacy (sp_plugin_is_legacy). While legacy, Python writes commands with to_legacy_sp_command to "
    "sp_comandos.json and reads sp_resultados.json (sp_files(True)).",
    "carpeta_sesiones in the production /etc/anti-procrastinacion/config.toml may still say 'sesiones': honour "
    "whatever the config says; find() reads old or new folder.",
    "User content, never translated: the test lesson subject 'Prueba' (session folders end in _Prueba), SP tag "
    "'estudio', project and task names, 'Deuda de estudio', subtask 'General', Hyprland window classes, "
    "notify-send app name, pgrep patterns.",
]


# ---------------------------------------------------------------------------
# upgrade
# ---------------------------------------------------------------------------
def _rename_key(key, value, ctx):
    """English name of one key (Spanish or already English) inside the container named ctx."""
    if not isinstance(key, str):
        return key
    over = OVERRIDES.get(ctx)
    if over is not None and key in over:
        return over[key]
    typed = TYPED_KEYS.get(key)
    if typed is not None and type(value) in typed:
        return typed[type(value)]
    if key in KEYS:
        return KEYS[key]
    return key


def _map_action(text):
    """Known display strings of "action" events (also with the 'simulado: ' prefix)."""
    if text in VALUES["action"]:
        return VALUES["action"][text]
    if text.startswith(_SIMULATED_ES):
        return _SIMULATED_EN + _map_action(text[len(_SIMULATED_ES):])
    if text in _ACTION_TEXT:
        return _ACTION_TEXT[text]
    # "advertencia música (2a vez)" -> "music warning (time 2)"
    m = re.match(r"^advertencia música \((\d+)a vez\)$", text)
    if m:
        return "music warning (time %s)" % m.group(1)
    return text


def _map_before(text):
    """moments[].before is "<category> (<window title>)": only the category word is mapped."""
    head, sep, rest = text.partition(" (")
    if head in _CATEGORIES:
        return _CATEGORIES[head] + sep + rest
    return text


def _map_value(field, value):
    """Map a scalar value of the English-named field."""
    if not isinstance(value, str):
        return value
    if field == "action":
        return _map_action(value)
    if field == "before":
        return _map_before(value)
    if field in PATH_VALUE_FIELDS:
        return upgrade_setting_path(value)
    table = VALUES.get(field)
    if table is not None and value in table:
        return table[value]
    return value


def _record(rec, container):
    """A dict that is one record of a user-keyed container (e.g. one day of plan_diario)."""
    result = {}
    for k, v in rec.items():
        new_k = _rename_key(k, v, container)
        result[new_k] = _walk(v, new_k)
    return result


def _walk(value, field):
    """Upgrade `value`, stored under the English key `field`."""
    if isinstance(value, dict):
        result = {}
        if field in USER_KEYED:
            table = DICT_VALUE_VALUES.get(field)
            for k, v in value.items():
                if isinstance(v, dict):
                    result[k] = _record(v, field)
                elif isinstance(v, str) and table is not None:
                    result[k] = table.get(v, v)
                else:
                    result[k] = _walk(v, "")
        elif field in DICT_KEY_VALUES:
            table = DICT_KEY_VALUES[field]
            for k, v in value.items():
                new_k = k
                if isinstance(k, str):
                    new_k = table.get(k, k)
                result[new_k] = _walk(v, "")
        else:
            for k, v in value.items():
                new_k = _rename_key(k, v, field)
                result[new_k] = _walk(v, new_k)
        return result
    if isinstance(value, (list, tuple)):
        table = LIST_VALUES.get(field)
        items = []
        for x in value:
            if table is not None and isinstance(x, str):
                items.append(table.get(x, x))
            else:
                items.append(_walk(x, field))
        if isinstance(value, tuple):
            return tuple(items)
        return items
    return _map_value(field, value)


def upgrade(obj, ctx=""):
    """Return a NEW object with keys renamed (KEYS) and enum values mapped (VALUES, DICT_KEY_VALUES...).

    Never mutates obj. Idempotent: upgrading English data returns an equal object. Unknown keys and all
    user content are kept as they are. ctx = stem of the NEW file name the data comes from
    ("watcher_state", "adjustments", ...): it enables the per-file exceptions (OVERRIDES, PATH_KEYED_FILES).
    """
    if isinstance(obj, dict):
        result = {}
        for k, v in obj.items():
            if ctx in PATH_KEYED_FILES:
                new_k = upgrade_setting_path(k)
            else:
                new_k = _rename_key(k, v, ctx)
            result[new_k] = _walk(v, new_k)
        return result
    if isinstance(obj, (list, tuple)):
        items = [upgrade(x, ctx) for x in obj]
        if isinstance(obj, tuple):
            return tuple(items)
        return items
    return obj


def upgrade_config(cfg):
    """Upgrade the merged TOML config: sections, keys and the weekday values of [[clases]] (day)."""
    return upgrade(cfg, "config")


def upgrade_setting_path(path):
    """"listas.titulos_prohibidos" -> "lists.forbidden_titles": dotted config path stored as key in
    ajustes.json and as value of "parametro" in ajustes_historial.jsonl. English paths stay."""
    if not isinstance(path, str):
        return path
    parts = path.split(".")
    out = []
    i = 0
    while i < len(parts):
        part = parts[i]
        if i == 0 and part == "confianza":
            out.append("trust")            # section [confianza]
        else:
            out.append(KEYS.get(part, part))
        i = i + 1
    return ".".join(out)


# ---------------------------------------------------------------------------
# Super Productivity command channel (sp_comandos.json items)
# ---------------------------------------------------------------------------
# Fields of the new English command -> the Spanish ones of the OLD plugin. title, notes, ref, taskId, dueDay,
# color and ms are the same in both.
_SP_CMD_DOWN_KEYS = {
    "project": "proyecto", "tags": "etiquetas", "estimate_min": "estimado_min", "parent": "padre",
    "changes": "cambios", "mode": "modo", "minutes": "minutos", "from_task": "desde", "day": "dia",
    "to": "hacia",
}
_SP_CMD_DOWN_OPS = {"export": "exportar", "moveTime": "moverTiempo"}


def upgrade_sp_command(cmd):
    """Spanish SP command (item of an old sp_comandos.json) -> new English command. New dict.
    "desde" of moverTiempo is "from_task" here (the generic KEYS has "desde" = "since" for the config)."""
    result = {}
    for k, v in cmd.items():
        if k == "desde":
            new_k = "from_task"
        elif k in _SP_CMD_DOWN_KEYS:
            new_k = k                                   # already English
        else:
            new_k = KEYS.get(k, k)
        if k == "op" and isinstance(v, str):
            result[new_k] = VALUES["op"].get(v, v)
        elif isinstance(v, list):
            result[new_k] = [dict(x) if isinstance(x, dict) else x for x in v]
        elif isinstance(v, dict):
            result[new_k] = dict(v)                     # "cambios" holds SP API fields: untouched
        else:
            result[new_k] = v
    return result


def to_legacy_sp_command(cmd):
    """New English SP command -> the Spanish one the OLD installed plugin understands. New dict."""
    result = {}
    for k, v in cmd.items():
        new_k = _SP_CMD_DOWN_KEYS.get(k, k)
        if k == "op" and isinstance(v, str):
            result[new_k] = _SP_CMD_DOWN_OPS.get(v, v)
        elif isinstance(v, list):
            result[new_k] = [dict(x) if isinstance(x, dict) else x for x in v]
        elif isinstance(v, dict):
            result[new_k] = dict(v)
        else:
            result[new_k] = v
    return result


def sp_plugin_is_legacy(sp_state):
    """True when the installed SP plugin is the OLD one. plugin.js (manifest 0.7.0) does not report any
    version, so OLD plugin = superproductivity.json WITHOUT `plugin_version` (the new plugin writes it).
    No state at all (None) counts as legacy, because the old plugin is what is installed today."""
    if not isinstance(sp_state, dict):
        return True
    return "plugin_version" not in sp_state


def sp_files(legacy):
    """File names of the SP channel (inside ~/.local/state/vigilante) for the old or the new plugin."""
    if legacy:
        return {"commands": "sp_comandos.json", "results": "sp_resultados.json",
                "export": "sp_export.json", "state": "superproductivity.json"}
    return {"commands": "sp_commands.json", "results": "sp_results.json",
            "export": "sp_export.json", "state": "superproductivity.json"}


# ---------------------------------------------------------------------------
# Legacy copy of the watcher state for the root guardian
# ---------------------------------------------------------------------------
_STATE_TO_LEGACY = {}
for _old, _new in VALUES["state"].items():
    _STATE_TO_LEGACY[_new] = _old


def legacy_watcher_state(state):
    """Minimal estado_vigilante.json for the root guardian: pid, materia, estado (Spanish value).
    `state` is the NEW English state dict (keys pid, subject, state)."""
    english = state.get("state", "")
    return {
        "pid": state.get("pid", 0),
        "materia": state.get("subject", ""),
        "estado": _STATE_TO_LEGACY.get(english, english),
    }


# ---------------------------------------------------------------------------
# File names and reading
# ---------------------------------------------------------------------------
_OLD_TO_NEW_COMP = {}
_NEW_TO_OLD_COMP = {}
for _old, _new in FILES.items():
    _OLD_TO_NEW_COMP[_old.split("/")[-1]] = _new.split("/")[-1]
    _NEW_TO_OLD_COMP[_new.split("/")[-1]] = _old.split("/")[-1]


def old_name(new_rel):
    """Old relative path of a NEW relative path, component by component:
    "activity_log/raw/x.jsonl" -> "bitacora/crudo/x.jsonl". Components without a rename stay."""
    parts = new_rel.split("/")
    return "/".join([_NEW_TO_OLD_COMP.get(p, p) for p in parts])


def new_name(old_rel):
    """New relative path of an OLD relative path (inverse of old_name)."""
    parts = old_rel.split("/")
    return "/".join([_OLD_TO_NEW_COMP.get(p, p) for p in parts])


def find(base_dir, new_name_rel):
    """Path to READ: the new file if it exists, else the old one, else the (missing) new path."""
    new_path = os.path.join(base_dir, new_name_rel)
    if os.path.exists(new_path):
        return new_path
    old_path = os.path.join(base_dir, old_name(new_name_rel))
    if os.path.exists(old_path):
        return old_path
    return new_path


def _old_path_of(path_new):
    """Old absolute path of a new absolute path. Only the last 5 components can be renamed, so a project
    folder that happens to be called "sessions" or "learning" higher up is never touched."""
    parts = path_new.split(os.sep)
    keep = max(0, len(parts) - 5)
    tail = [_NEW_TO_OLD_COMP.get(p, p) for p in parts[keep:]]
    return os.sep.join(parts[:keep] + tail)


def _stem(path):
    return os.path.basename(path).split(".")[0]


def read_json(path_new, default=None):
    """Read a JSON file by its NEW path, or by its OLD path if the new one does not exist. Returns
    upgrade(data). Missing or corrupt files give `default` (like the current code does)."""
    path = path_new
    if not os.path.exists(path):
        path = _old_path_of(path_new)
    if not os.path.exists(path):
        return default
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return default
    return upgrade(data, _stem(path_new))


def _read_lines_of(path, ctx):
    records = []
    if not os.path.exists(path):
        return records
    try:
        f = open(path)
    except OSError:
        return records
    with f:
        for line in f:
            text = line.strip()
            if text != "":
                try:
                    records.append(upgrade(json.loads(text), ctx))
                except ValueError:
                    pass                   # corrupt line (e.g. cut by a crash): skipped
    return records


def read_jsonl_lines(path_new):
    """Upgraded records of the OLD file followed by the NEW file (append-only logs whose name changed
    while they were being written). Either may be missing. Corrupt lines are skipped."""
    ctx = _stem(path_new)
    old_path = _old_path_of(path_new)
    records = []
    if old_path != path_new:
        records = _read_lines_of(old_path, ctx)
    return records + _read_lines_of(path_new, ctx)


# ---------------------------------------------------------------------------
# Self-test: python -m vigilante.compat   (read-only on every real data file)
# ---------------------------------------------------------------------------
def _keys_of(value, field, out):
    """Keys present in an UPGRADED object, skipping user-content keys (for the review lists)."""
    if isinstance(value, dict):
        for k, v in value.items():
            if field in USER_KEYED:
                if isinstance(v, dict):
                    _keys_of(v, "", out)
                else:
                    _keys_of(v, "", out)
            elif field in DICT_KEY_VALUES:
                _keys_of(v, "", out)
            else:
                if isinstance(k, str):
                    out.add(k)
                _keys_of(v, k if isinstance(k, str) else "", out)
    elif isinstance(value, (list, tuple)):
        for x in value:
            _keys_of(x, field, out)


def _real_files():
    """Every real data file of this PC (read-only)."""
    import glob
    home = os.path.expanduser("~")
    project = os.path.join(home, "Projects", "anti-procrastinacion")
    patterns = [
        os.path.join(home, ".local/share/vigilante/**/*.json"),
        os.path.join(home, ".local/share/vigilante/**/*.jsonl"),
        os.path.join(home, ".local/state/vigilante/*.json*"),
        os.path.join(project, "sesiones/*/*.json"),
        os.path.join(project, "sesiones/*/*.jsonl"),
        os.path.join(project, "models/aprendizaje/*.json"),
        os.path.join(project, "models/aprendizaje/*.jsonl"),
    ]
    found = []
    for pattern in patterns:
        for path in sorted(glob.glob(pattern, recursive=True)):
            if path not in found:
                found.append(path)
    return found


def _load_any(path):
    """Raw (not upgraded) records of a json / jsonl file."""
    records = []
    with open(path) as f:
        if path.endswith(".jsonl"):
            for line in f:
                try:
                    records.append(json.loads(line))
                except ValueError:
                    pass
        else:
            try:
                records.append(json.load(f))
            except ValueError:
                pass
    return records


def _self_test():
    import copy
    problems = 0

    # 1. KEYS sanity: an English output must not be a Spanish input (else upgrade is not idempotent)
    chained = []
    for k, v in KEYS.items():
        if v in KEYS and KEYS[v] != v:
            chained.append((k, v))
    print("keys:", len(KEYS), "| typed:", len(TYPED_KEYS), "| overrides:",
          sum(len(x) for x in OVERRIDES.values()))
    print("chained keys (must be empty):", chained)
    problems = problems + len(chained)

    # 2. Collisions: several Spanish keys -> the same English key
    inverse = {}
    for k, v in KEYS.items():
        inverse.setdefault(v, []).append(k)
    print("collisions (gender / section variants are intended):")
    for v in sorted(inverse):
        if len(inverse[v]) > 1:
            print("   %-14s <- %s" % (v, ", ".join(inverse[v])))

    # 3. VALUES sanity: injective per field and idempotent (no English value is also a Spanish value)
    count_values = 0
    all_tables = []
    for field, table in VALUES.items():
        all_tables.append(("VALUES." + field, table))
    for field, table in DICT_KEY_VALUES.items():
        all_tables.append(("DICT_KEY_VALUES." + field, table))
    for field, table in DICT_VALUE_VALUES.items():
        all_tables.append(("DICT_VALUE_VALUES." + field, table))
    for field, table in LIST_VALUES.items():
        all_tables.append(("LIST_VALUES." + field, table))
    for name, table in all_tables:
        count_values = count_values + len(table)
        if len(set(table.values())) != len(table):
            print("not injective:", name)
            problems = problems + 1
        for v_old, v_new in table.items():
            if v_new in table and table[v_new] != v_new:
                print("value chain:", name, v_old, v_new)
                problems = problems + 1
    print("values mapped:", count_values, "in", len(all_tables), "tables (+", len(_ACTION_TEXT),
          "action display strings)")
    conflicts = []
    seen = {}
    for old, new in FILES.items():
        last_old = old.split("/")[-1]
        last_new = new.split("/")[-1]
        if last_new in seen and seen[last_new] != last_old:
            conflicts.append((last_new, seen[last_new], last_old))
        seen[last_new] = last_old
    print("files/folders renamed:", len(FILES), "| component conflicts (must be empty):", conflicts)
    problems = problems + len(conflicts)

    # 4. Real data: no mutation, idempotence, no Spanish key left, unmapped keys
    remaining = {}
    unmapped = {}
    files = _real_files()
    total = 0
    for path in files:
        ctx = _stem(new_name(os.path.basename(path)))
        for raw in _load_any(path):
            total = total + 1
            snapshot = copy.deepcopy(raw)
            once = upgrade(raw, ctx)
            if raw != snapshot:
                print("MUTATED INPUT:", path)
                problems = problems + 1
            if upgrade(once, ctx) != once:
                print("NOT IDEMPOTENT:", path)
                problems = problems + 1
            keys = set()
            _keys_of({"": once} if not isinstance(once, dict) else once, "", keys)
            for k in keys:
                if k in KEYS and KEYS[k] != k:
                    remaining.setdefault(k, set()).add(os.path.basename(path))
                elif k not in KEYS.values() and k != "":
                    unmapped.setdefault(k, set()).add(os.path.basename(path))
    print("real files:", len(files), "| records:", total)
    print("Spanish keys remaining after upgrade (must be empty):", sorted(remaining))
    problems = problems + len(remaining)
    print("unmapped keys (not in KEYS: already English, single letters or user content), for review:")
    for k in sorted(unmapped):
        print("   %-24s %s" % (k, ", ".join(sorted(unmapped[k]))[:70]))

    # 5. Config (the real config.toml + config.local.toml, in Spanish)
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("config.toml", "config.local.toml"):
        path = os.path.join(here, name)
        if os.path.exists(path):
            with open(path, "rb") as f:
                cfg = tomllib.load(f)
            up = upgrade_config(cfg)
            if upgrade_config(up) != up:
                print("CONFIG NOT IDEMPOTENT:", name)
                problems = problems + 1
            keys = set()
            _keys_of(up, "", keys)
            left = sorted(k for k in keys if k in KEYS and KEYS[k] != k)
            odd = sorted(k for k in keys if k not in KEYS.values())
            print(name, "-> sections", sorted(up), "| Spanish left:", left, "| not in KEYS values:", odd)
            problems = problems + len(left)

    # 6. Targeted checks
    cmd_old = {"op": "moverTiempo", "desde": "a", "dia": "2026-12-01", "hacia": [{"taskId": "b", "ms": 5}]}
    cmd_new = upgrade_sp_command(cmd_old)
    add_old = {"op": "addTask", "title": "t", "proyecto": "Subject A", "etiquetas": ["estudio"], "estimado_min": 20,
               "padre": "ref:x", "ref": "y"}
    checks = [
        ("config sample",
         upgrade_config({"clases": [{"dia": "lunes", "materia": "x"}], "confianza": {"recupera": 0.25},
                         "plan_diario": {"objetivo_min": {"lunes": 120}}}),
         {"lessons": [{"day": "monday", "subject": "x"}], "trust": {"recovery": 0.25},
          "daily_plan": {"target_min": {"monday": 120}}}),
        ("setting path", upgrade_setting_path("listas.titulos_prohibidos"), "lists.forbidden_titles"),
        ("setting path trust", upgrade_setting_path("confianza.recupera"), "trust.recovery"),
        ("setting path english", upgrade_setting_path("lists.forbidden_titles"), "lists.forbidden_titles"),
        ("adjustments file", upgrade({"detector.umbral_celular": 0.3}, "adjustments"),
         {"detector.phone_threshold": 0.3}),
        ("history", upgrade({"parametro": "intervalos.revision_min", "antes": 1, "despues": 2}),
         {"parameter": "intervals.review_min", "before": 1, "after": 2}),
        ("watcher state", upgrade({"estado": "vigilando", "confianza": 0.5, "materia": "X"}, "watcher_state"),
         {"state": "watching", "trust": 0.5, "subject": "X"}),
        ("verdict confidence", upgrade({"veredicto": "distraido", "confianza": 0.9}),
         {"verdict": "distracted", "confidence": 0.9}),
        ("day note", upgrade({"dias": {"2026-12-01": {"nota": "x", "resultado": "no cumplido"}}}),
         {"days": {"2026-12-01": {"note": "x", "result": "not_met"}}}),
        ("quiz grade", upgrade({"nota": 9.3}), {"grade": 9.3}),
        ("user keys kept", upgrade({"patrones": {"plan": "estudio", "tarea": "ocio"}}),
         {"patterns": {"plan": "study", "tarea": "leisure"}}),
        ("totals", upgrade({"totales_min": {"estudio": 1, "ausente": 2}}),
         {"totals_min": {"study": 1, "absent": 2}}),
        ("free text kept", upgrade({"titulo": "estudio", "etiquetas": ["estudio"], "que": ["estudio"]}),
         {"title": "estudio", "tags": ["estudio"], "what": ["estudio"]}),
        ("action", upgrade({"tipo": "accion", "accion": "simulado: matar proceso"}),
         {"type": "action", "action": "simulated: kill process"}),
        ("music warning", upgrade({"tipo": "accion", "accion": "advertencia música (2a vez)"}),
         {"type": "action", "action": "music warning (time 2)"}),
        ("before", upgrade({"antes": "estudio (VSCode - x)"}), {"before": "study (VSCode - x)"}),
        ("feature names", upgrade({"nombres": ["celular_max", "persona_max"]}),
         {"names": ["phone_max", "person_max"]}),
        ("sp state", upgrade({"foco": "sesion", "evento": "tarea", "tarea": {"titulo": "a", "hecha": False}}),
         {"focus": "session", "event": "task", "task": {"title": "a", "done": False}}),
        ("sp cmd up", cmd_new, {"op": "moveTime", "from_task": "a", "day": "2026-12-01",
                                "to": [{"taskId": "b", "ms": 5}]}),
        ("sp cmd round trip", to_legacy_sp_command(cmd_new), cmd_old),
        ("sp addTask round trip", to_legacy_sp_command(upgrade_sp_command(add_old)), add_old),
        ("legacy state", legacy_watcher_state({"state": "break", "subject": "S", "pid": 7}),
         {"pid": 7, "materia": "S", "estado": "descanso"}),
        ("legacy detect", [sp_plugin_is_legacy({"foco": "x"}), sp_plugin_is_legacy({"plugin_version": "1"}),
                           sp_plugin_is_legacy(None)], [True, False, True]),
        ("old_name", old_name("activity_log/raw/2026-12-01.jsonl"), "bitacora/crudo/2026-12-01.jsonl"),
        ("old_name session", old_name("sessions/2026-11-30_0728_Prueba/events.jsonl"),
         "sesiones/2026-11-30_0728_Prueba/eventos.jsonl"),
    ]
    failed = 0
    for label, got, want in checks:
        if got != want:
            print("CHECK FAILED:", label, "\n   got ", got, "\n   want", want)
            failed = failed + 1
    print("targeted checks:", len(checks), "| failed:", failed)
    problems = problems + failed

    print("PROBLEMS:", problems)
    return problems


if __name__ == "__main__":
    raise SystemExit(1 if _self_test() > 0 else 0)
