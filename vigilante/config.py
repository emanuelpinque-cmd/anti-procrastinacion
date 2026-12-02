"""Config loading and class schedule helpers."""

import datetime
import os
import tomllib

from . import i18n
from .i18n import tr

WEEKDAYS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]

# Project root (folder that contains vigilante/)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_config_path():
    # Production path first (root owned), then the dev copy in the project
    if os.path.exists("/etc/anti-procrastinacion/config.toml"):
        return "/etc/anti-procrastinacion/config.toml"
    return os.path.join(ROOT, "config.toml")


def load(path=None):
    if path is None:
        path = default_config_path()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    # Personal/local values (not in git) override the public config, section by section
    local = os.path.join(os.path.dirname(path), "config.local.toml")
    if os.path.exists(local):
        with open(local, "rb") as f:
            for section, values in tomllib.load(f).items():
                if isinstance(values, dict) and isinstance(cfg.get(section), dict):
                    cfg[section].update(values)
                else:
                    cfg[section] = values
    cfg["_ruta"] = path
    # Tweaks made by the end-of-session audit (kept apart, can be undone by deleting the file)
    from .audit import apply_adjustments
    cfg = apply_adjustments(cfg)
    # Language of everything the user sees (already loaded here, so no need to read the files again)
    i18n.set_language(cfg)
    return cfg


def _parse_time(text):
    h, m = text.split(":")
    return datetime.time(int(h), int(m))


def current_lesson(cfg, now=None):
    """Return the [[clases]] entry happening now, or None."""
    if now is None:
        now = datetime.datetime.now()
    day = WEEKDAYS[now.weekday()]
    time_of_day = now.time()
    for c in cfg.get("clases", []):
        if c["dia"] == day and _parse_time(c["inicio"]) <= time_of_day < _parse_time(c["fin"]):
            return c
    return None


def test_lesson(minutes=5):
    """Fake class used by --test: starts now and lasts N minutes."""
    now = datetime.datetime.now()
    end = now + datetime.timedelta(minutes=minutes)
    return {
        "dia": WEEKDAYS[now.weekday()],
        "inicio": now.strftime("%H:%M"),
        "fin": end.strftime("%H:%M"),
        "fin_dt": end,
        "materia": "Prueba",
        "descripcion": tr("Clase simulada para probar el vigilante. El usuario debería estar "
                          "mirando material de estudio o este proyecto.",
                          "Simulated class to test the watcher. The user should be "
                          "looking at study material or this project."),
    }


def lesson_end(lesson):
    """datetime when the class ends (today)."""
    if "fin_dt" in lesson:
        return lesson["fin_dt"]
    today = datetime.date.today()
    return datetime.datetime.combine(today, _parse_time(lesson["fin"]))
