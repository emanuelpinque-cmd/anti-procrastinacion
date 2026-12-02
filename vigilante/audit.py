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

from . import learning
from . import claude_cli
from .i18n import tr

log = logging.getLogger("audit")

STATE_DIR = os.path.expanduser("~/.local/state/vigilante")
ADJUSTMENTS_FILE = os.path.join(STATE_DIR, "ajustes.json")
HISTORY_FILE = os.path.join(STATE_DIR, "ajustes_historial.jsonl")

# Parameters the audit may change: "section.key" -> (min, max, is_integer)
ALLOWED_PARAMS = {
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

SYSTEM_PROMPT = tr("""Sos el auditor técnico de un sistema anti-procrastinación. Un estudiante usa un \
vigilante: un detector local (YOLOX) dispara revisiones; Haiku juzga pantalla + cámara; Sonnet \
confirma casos dudosos; un filtro local aprende "celular en uso" con las etiquetas de Claude. \
Tu trabajo: revisar la sesión completa, encontrar errores (falsos positivos, etiquetas mal puestas, \
castigos injustos, cosas que se escaparon, revisiones que gastaron tokens sin necesidad) y proponer \
correcciones concretas. Sé conservador: cambiá parámetros solo si la sesión da evidencia clara. \
Mirá las fotos con cuidado: confundir una mano, una lapicera o la cara con un celular es un error \
común. Respondé solo con el JSON pedido, en español.""",
"""You are the technical auditor of an anti-procrastination system. A student uses a \
watcher: a local detector (YOLOX) triggers reviews; Haiku judges screen + camera; Sonnet \
confirms doubtful cases; a local filter learns "phone in use" from Claude's labels. \
Your job: review the whole session, find errors (false positives, wrongly set labels, \
unfair punishments, things that slipped through, reviews that spent tokens needlessly) and propose \
concrete fixes. Be conservative: change parameters only if the session gives clear evidence. \
Look at the photos carefully: mistaking a hand, a pen or the face for a phone is a common \
error. Answer only with the requested JSON, in English.""")

SCHEMA = {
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


def read_adjustments():
    try:
        with open(ADJUSTMENTS_FILE) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def apply_adjustments(cfg):
    """Overlay the audit tweaks on the loaded config (called by config.load)."""
    for key, value in read_adjustments().items():
        if key in ALLOWED_PARAMS:
            section, name = key.split(".")
            cfg.setdefault(section, {})[name] = value
    return cfg


def _param_value(cfg, key):
    section, name = key.split(".")
    return cfg.get(section, {}).get(name)


def build_timeline(events):
    lines = []
    for e in events:
        t = e["tipo"]
        if t == "revision":
            lines.append(tr("%s REVISIÓN motivo=%s modelo=%s%s veredicto=%s (%.2f) celular_en_mano=%s | "
                            "pantalla: %s | cámara: %s",
                            "%s REVIEW reason=%s model=%s%s verdict=%s (%.2f) phone_in_hand=%s | "
                            "screen: %s | camera: %s") % (
                              e["hora"], e.get("motivo", ""), e["modelo"],
                              tr(" (Haiku había dicho %s)", " (Haiku had said %s)") % e["haiku"] if e.get("haiku") else "",
                              e["veredicto"], e["confianza"], e.get("celular_en_mano"),
                              e.get("pantalla_ve", ""), e.get("camara_ve", "")))
        elif t == "accion":
            lines.append(tr("%s CASTIGO #%s (%s): %s", "%s PUNISHMENT #%s (%s): %s") % (
                e["hora"], e.get("reincidencia"), e.get("origen"), e.get("accion")))
        elif t in ("local", "trampa", "plan", "sistema", "evaluacion", "reparto"):
            data = {k: v for k, v in e.items() if k not in ("hora", "tipo", "mensaje")}
            lines.append("%s %s %s" % (e["hora"], t.upper(), json.dumps(data, ensure_ascii=False)[:200]))
    return "\n".join(lines)


def audit(cfg, session, stats, captures_folder, use_opus):
    """Run the audit and apply its corrections. Returns (report_text, call_info)."""
    events = session.read_events()
    if not any(e["tipo"] == "revision" for e in events):
        return "", None

    # Examples learned in this session, with the photo they came from (to re-check them)
    examples = []
    if os.path.exists(learning.EXAMPLES_FILE):
        with open(learning.EXAMPLES_FILE) as f:
            for line in f:
                d = json.loads(line)
                if d.get("fuente") == "claude" and d.get("ts", 0) >= session.start.timestamp():
                    examples.append(d)
    images = []
    examples_text = []
    for d in examples:
        ref = d.get("ref", "")
        examples_text.append(tr("ref=%s etiqueta_actual=%s features(celular_max=%.2f)",
                                "ref=%s current_label=%s features(phone_max=%.2f)") % (
            ref, tr("celular", "phone") if d["y"] == 1 else tr("sin celular", "no phone"), d["f"][0]))
        path = os.path.join(captures_folder, ref) if captures_folder and ref else ""
        # Photos to re-check: every phone label, plus false alarms (max 8 images)
        if path and os.path.exists(path) and len(images) < 8 and (d["y"] == 1 or d["f"][0] >= 0.3):
            images.append((tr("Foto ref=%s (etiqueta actual: %s):", "Photo ref=%s (current label: %s):") % (
                ref, tr("celular", "phone") if d["y"] == 1 else tr("sin celular", "no phone")), path))

    params = {key: _param_value(cfg, key) for key in ALLOWED_PARAMS}
    text = tr(
        "Materia/tarea: %s\n\nLínea de tiempo de la sesión:\n%s\n\n"
        "Ejemplos que el filtro de celular aprendió en esta sesión (podés corregir su etiqueta por ref):\n%s\n\n"
        "Parámetros actuales (podés proponer cambios SOLO de estos, con límites %s):\n%s\n\n"
        "Estadísticas: %s\n\n"
        "Devolvé: resumen (2-3 oraciones), problemas encontrados, etiquetas_corregir (solo si la foto "
        "muestra claramente lo contrario), ajustes (solo con evidencia clara) y recomendaciones.",
        "Subject/task: %s\n\nSession timeline:\n%s\n\n"
        "Examples the phone filter learned in this session (you can correct their label by ref):\n%s\n\n"
        "Current parameters (you may propose changes ONLY to these, with limits %s):\n%s\n\n"
        "Statistics: %s\n\n"
        "Return: resumen (2-3 sentences), problemas found, etiquetas_corregir (only if the photo "
        "clearly shows the opposite), ajustes (only with clear evidence) and recomendaciones.") % (
            session.lesson["materia"], build_timeline(events),
            "\n".join(examples_text) or tr("(ninguno)", "(none)"),
            json.dumps({k: [v[0], v[1]] for k, v in ALLOWED_PARAMS.items()}),
            json.dumps(params), json.dumps(stats, ensure_ascii=False)[:1500])

    m = cfg["modelos"]
    model = m.get("auditoria_opus", "opus") if use_opus else m.get("auditoria", "sonnet")
    res, info = claude_cli.ask(model, SYSTEM_PROMPT, text, images, SCHEMA,
                               m.get("timeout_segundos", 90) * 4, m.get("effort_auditoria", ""))
    info["nivel"] = 4
    if res is None:
        log.warning(tr("La auditoría falló: %s", "The audit failed: %s"), info["error"])
        return "", info

    output = [tr("**Auditoría (%s):** %s", "**Audit (%s):** %s") % (model, res["resumen"])]
    for p in res["problemas"]:
        output.append(tr("- Problema: ", "- Problem: ") + p)

    # 1) Fix labels and retrain the filter
    fixes = {c["ref"]: c for c in res["etiquetas_corregir"]}
    if fixes and os.path.exists(learning.EXAMPLES_FILE):
        with open(learning.EXAMPLES_FILE) as f:
            lines = f.readlines()
        new_lines = []
        changed = 0
        for line in lines:
            d = json.loads(line)
            c = fixes.get(d.get("ref", ""))
            if c is not None and d.get("fuente") == "claude":
                new_label = 1 if c["celular_en_mano"] else 0
                if new_label != d["y"]:
                    d["y"] = new_label
                    d["corregido_por"] = model
                    changed = changed + 1
                    output.append(tr("- Etiqueta corregida (%s): %s → %s. %s", "- Label corrected (%s): %s → %s. %s") % (
                        d["ref"], tr("celular", "phone") if not new_label else tr("sin celular", "no phone"),
                        tr("celular", "phone") if new_label else tr("sin celular", "no phone"), c["motivo"]))
            new_lines.append(json.dumps(d) + "\n")
        if changed:
            with open(learning.EXAMPLES_FILE, "w") as f:
                f.writelines(new_lines)
            learning.train()

    # 2) Parameter tweaks: whitelist + bounds, saved apart from config.toml, with history
    adjustments = read_adjustments()
    for a in res["ajustes"]:
        key = a["parametro"]
        if key not in ALLOWED_PARAMS:
            continue
        minimum, maximum, is_integer = ALLOWED_PARAMS[key]
        value = min(maximum, max(minimum, a["valor"]))
        if is_integer:
            value = int(round(value))
        previous = _param_value(cfg, key)
        if previous == value:
            continue
        adjustments[key] = value
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(HISTORY_FILE, "a") as f:
            f.write(json.dumps({"ts": int(time.time()), "modelo": model, "parametro": key,
                                "antes": previous, "despues": value, "motivo": a["motivo"]},
                               ensure_ascii=False) + "\n")
        output.append(tr("- Ajuste: %s %s → %s. %s", "- Adjustment: %s %s → %s. %s") % (key, previous, value, a["motivo"]))
    if res["ajustes"]:
        with open(ADJUSTMENTS_FILE, "w") as f:
            json.dump(adjustments, f, indent=1)

    for r in res["recomendaciones"]:
        output.append(tr("- Recomendación: ", "- Recommendation: ") + r)
    final_text = "\n".join(output)
    log.info(tr("Auditoría: %s", "Audit: %s"), res["resumen"])
    return final_text, info
