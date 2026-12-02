"""End-of-session audit ("debug"): a big model reviews the whole session and tunes the system.

Opus if the app switch is on, otherwise Sonnet. It receives the session timeline (reviews,
local triggers, verdicts), the camera photos used to label the phone filter (to re-check
them by eye) and the current parameters. It returns:
  - labels to fix  -> applied to the learned examples, the filter is retrained
  - parameter tweaks (only from a whitelist, clamped to safe bounds) -> saved in
    ~/.local/state/vigilante/adjustments.json (applied over config.toml), with history
  - problems and recommendations -> go to the report

Undo all tweaks: delete ~/.local/state/vigilante/adjustments.json (and the old ajustes.json, which is
still read when the new file does not exist)
"""

import json
import logging
import os
import time

from . import learning
from . import claude_cli
from . import compat
from .report import _action_text, _origin_text
from .i18n import tr

log = logging.getLogger("audit")

STATE_DIR = os.path.expanduser("~/.local/state/vigilante")
ADJUSTMENTS_FILE = os.path.join(STATE_DIR, "adjustments.json")
HISTORY_FILE = os.path.join(STATE_DIR, "adjustments_history.jsonl")

# Parameters the audit may change: "section.key" -> (min, max, is_integer)
ALLOWED_PARAMS = {
    "detector.phone_threshold": (0.2, 0.7, False),
    "detector.prob_threshold": (0.4, 0.9, False),
    "detector.phone_samples": (1, 4, True),
    "detector.absent_seconds": (20, 180, True),
    "triggers.camera_threshold": (0.2, 1.0, False),
    "trust.drop_per_miss": (0.2, 1.0, False),
    "trust.recovery": (0.1, 0.5, False),
    "trust.grace_seconds": (20, 90, True),
    "intervals.review_min": (180, 900, True),
    "intervals.review_max": (300, 1200, True),
    "thresholds.min_confidence": (0.5, 0.9, False),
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
        "summary": {"type": "string"},
        "problems": {"type": "array", "items": {"type": "string"}},
        "labels_to_fix": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"ref": {"type": "string"}, "phone_in_hand": {"type": "boolean"},
                               "reason": {"type": "string"}},
                "required": ["ref", "phone_in_hand", "reason"],
            },
        },
        "adjustments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"parameter": {"type": "string"}, "value": {"type": "number"},
                               "reason": {"type": "string"}},
                "required": ["parameter", "value", "reason"],
            },
        },
        "recommendations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "problems", "labels_to_fix", "adjustments", "recommendations"],
}


def read_adjustments():
    # Through compat: old ajustes.json if the new file does not exist; dotted config paths come back in English
    data = compat.read_json(ADJUSTMENTS_FILE, {})
    if not isinstance(data, dict):
        return {}
    return data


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


def _verdict_text(verdict):
    """Display text of a persisted English verdict (the Spanish prompt keeps the Spanish words)."""
    texts = {"focused": tr("concentrado", "focused"), "music": tr("musica", "music"),
             "distracted": tr("distraido", "distracted"), "absent": tr("ausente", "absent"),
             "phone": tr("celular", "phone"), "cheat": tr("trampa", "cheat"), "doubtful": tr("dudoso", "doubtful")}
    return texts.get(verdict, verdict)


def _type_text(event_type):
    """Display text of an event type in the timeline (upper case)."""
    texts = {"cheat": tr("trampa", "cheat"), "quiz": tr("evaluacion", "quiz"),
             "allocation": tr("reparto", "allocation"), "system": tr("sistema", "system")}
    return texts.get(event_type, event_type).upper()


def build_timeline(events):
    lines = []
    for e in events:
        t = e["type"]
        if t == "review":
            lines.append(tr("%s REVISIÓN motivo=%s modelo=%s%s veredicto=%s (%.2f) celular_en_mano=%s | "
                            "pantalla: %s | cámara: %s",
                            "%s REVIEW reason=%s model=%s%s verdict=%s (%.2f) phone_in_hand=%s | "
                            "screen: %s | camera: %s") % (
                              e["time"], e.get("reason", ""), e["model"],
                              tr(" (Haiku había dicho %s)", " (Haiku had said %s)") % _verdict_text(e["haiku"]) if e.get("haiku") else "",
                              _verdict_text(e["verdict"]), e["confidence"], e.get("phone_in_hand"),
                              e.get("screen_sees", ""), e.get("camera_sees", "")))
        elif t == "action":
            lines.append(tr("%s CASTIGO #%s (%s): %s", "%s PUNISHMENT #%s (%s): %s") % (
                e["time"], e.get("strike"), _origin_text(e.get("origin")), _action_text(e.get("action", ""))))
        elif t in ("local", "cheat", "plan", "system", "quiz", "allocation"):
            data = {k: v for k, v in e.items() if k not in ("time", "type", "message")}
            lines.append("%s %s %s" % (e["time"], _type_text(t), json.dumps(data, ensure_ascii=False)[:200]))
    return "\n".join(lines)


def audit(cfg, session, stats, captures_folder, use_opus):
    """Run the audit and apply its corrections. Returns (report_text, call_info)."""
    events = session.read_events()
    if not any(e["type"] == "review" for e in events):
        return "", None

    # Examples learned in this session, with the photo they came from (to re-check them)
    examples = []
    for d in learning.read_examples():
        if d.get("source") == "claude" and d.get("ts", 0) >= session.start.timestamp():
            examples.append(d)
    images = []
    examples_text = []
    for d in examples:
        ref = d.get("ref", "")
        examples_text.append(tr("ref=%s etiqueta_actual=%s features(celular_max=%.2f)",
                                "ref=%s current_label=%s features(phone_max=%.2f)") % (
            ref, tr("celular", "phone") if d["y"] == 1 else tr("sin celular", "no phone"), d["f"][0]))
        path = learning.photo_path(session.folder, ref) if captures_folder and ref else ""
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
        "Devolvé: summary (2-3 oraciones), problems encontrados, labels_to_fix (solo si la foto "
        "muestra claramente lo contrario), adjustments (solo con evidencia clara) y recommendations.",
        "Subject/task: %s\n\nSession timeline:\n%s\n\n"
        "Examples the phone filter learned in this session (you can correct their label by ref):\n%s\n\n"
        "Current parameters (you may propose changes ONLY to these, with limits %s):\n%s\n\n"
        "Statistics: %s\n\n"
        "Return: summary (2-3 sentences), problems found, labels_to_fix (only if the photo "
        "clearly shows the opposite), adjustments (only with clear evidence) and recommendations.") % (
            session.lesson["subject"], build_timeline(events),
            "\n".join(examples_text) or tr("(ninguno)", "(none)"),
            json.dumps({k: [v[0], v[1]] for k, v in ALLOWED_PARAMS.items()}),
            json.dumps(params), json.dumps(stats, ensure_ascii=False)[:1500])

    m = cfg["models"]
    model = m.get("audit_opus", "opus") if use_opus else m.get("audit", "sonnet")
    res, info = claude_cli.ask(model, SYSTEM_PROMPT, text, images, SCHEMA,
                               m.get("timeout_seconds", 90) * 4, m.get("effort_audit", ""))
    info["level"] = 4
    if res is None:
        log.warning(tr("La auditoría falló: %s", "The audit failed: %s"), info["error"])
        return "", info

    output = [tr("**Auditoría (%s):** %s", "**Audit (%s):** %s") % (model, res["summary"])]
    for p in res["problems"]:
        output.append(tr("- Problema: ", "- Problem: ") + p)

    # 1) Fix labels and retrain the filter
    fixes = {c["ref"]: c for c in res["labels_to_fix"]}
    all_examples = learning.read_examples()
    if fixes and all_examples:
        changed = 0
        for d in all_examples:
            c = fixes.get(d.get("ref", ""))
            if c is not None and d.get("source") == "claude":
                new_label = 1 if c["phone_in_hand"] else 0
                if new_label != d["y"]:
                    d["y"] = new_label
                    d["corrected_by"] = model
                    changed = changed + 1
                    output.append(tr("- Etiqueta corregida (%s): %s → %s. %s", "- Label corrected (%s): %s → %s. %s") % (
                        d["ref"], tr("celular", "phone") if not new_label else tr("sin celular", "no phone"),
                        tr("celular", "phone") if new_label else tr("sin celular", "no phone"), c["reason"]))
        if changed:
            # Writes the NEW file only (the old examples file stays untouched as backup)
            learning.rewrite_examples(all_examples)
            learning.train()

    # 2) Parameter tweaks: whitelist + bounds, saved apart from config.toml, with history
    adjustments = read_adjustments()
    for a in res["adjustments"]:
        key = compat.upgrade_setting_path(a["parameter"])
        if key not in ALLOWED_PARAMS:
            continue
        minimum, maximum, is_integer = ALLOWED_PARAMS[key]
        value = min(maximum, max(minimum, a["value"]))
        if is_integer:
            value = int(round(value))
        previous = _param_value(cfg, key)
        if previous == value:
            continue
        adjustments[key] = value
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(HISTORY_FILE, "a") as f:
            f.write(json.dumps({"ts": int(time.time()), "model": model, "parameter": key,
                                "before": previous, "after": value, "reason": a["reason"]},
                               ensure_ascii=False) + "\n")
        output.append(tr("- Ajuste: %s %s → %s. %s", "- Adjustment: %s %s → %s. %s") % (key, previous, value, a["reason"]))
    if res["adjustments"]:
        with open(ADJUSTMENTS_FILE, "w") as f:
            json.dump(adjustments, f, indent=1)

    for r in res["recommendations"]:
        output.append(tr("- Recomendación: ", "- Recommendation: ") + r)
    final_text = "\n".join(output)
    log.info(tr("Auditoría: %s", "Audit: %s"), res["summary"])
    return final_text, info
