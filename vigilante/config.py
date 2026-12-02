"""Config loading and class schedule helpers."""

import datetime
import os
import tomllib

from . import compat
from . import i18n
from .i18n import tr

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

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
        cfg = compat.upgrade_config(tomllib.load(f))
    # Personal/local values (not in git) override the public config, section by section
    # (both files are upgraded first, so a Spanish-keyed file can override an English-keyed one)
    local = os.path.join(os.path.dirname(path), "config.local.toml")
    if os.path.exists(local):
        with open(local, "rb") as f:
            for section, values in compat.upgrade_config(tomllib.load(f)).items():
                if isinstance(values, dict) and isinstance(cfg.get(section), dict):
                    cfg[section].update(values)
                else:
                    cfg[section] = values
    cfg["_path"] = path
    # Tweaks made by the end-of-session audit (kept apart, can be undone by deleting the file)
    from .audit import apply_adjustments
    cfg = apply_adjustments(cfg)
    # Language of everything the user sees (already loaded here, so no need to read the files again)
    i18n.set_language(cfg)
    return cfg


def sessions_dirs(cfg):
    """Folders that hold session folders: the configured one first (new sessions go there), then the
    other known names ("sessions" / "sesiones"). Only the ones that exist, except the configured one."""
    base = cfg.get("general", {}).get("sessions_folder", "sessions")
    if not os.path.isabs(base):
        base = os.path.join(ROOT, base)
    dirs = [base]
    for name in ("sessions", "sesiones"):
        other = os.path.join(ROOT, name)
        if other not in dirs and os.path.isdir(other):
            dirs.append(other)
    return dirs


def _parse_time(text):
    h, m = text.split(":")
    return datetime.time(int(h), int(m))


def current_lesson(cfg, now=None):
    """Return the [[lessons]] entry happening now, or None."""
    if now is None:
        now = datetime.datetime.now()
    day = WEEKDAYS[now.weekday()]
    time_of_day = now.time()
    for c in cfg.get("lessons", []):
        if c["day"] == day and _parse_time(c["start"]) <= time_of_day < _parse_time(c["end"]):
            return c
    return None


def test_lesson(minutes=5):
    """Fake class used by --test: starts now and lasts N minutes."""
    now = datetime.datetime.now()
    end = now + datetime.timedelta(minutes=minutes)
    return {
        "day": WEEKDAYS[now.weekday()],
        "start": now.strftime("%H:%M"),
        "end": end.strftime("%H:%M"),
        "end_dt": end,
        "subject": "Prueba",
        "description": tr("Clase simulada para probar el vigilante. El usuario debería estar "
                          "mirando material de estudio o este proyecto.",
                          "Simulated class to test the watcher. The user should be "
                          "looking at study material or this project."),
    }


def lesson_end(lesson):
    """datetime when the class ends (today)."""
    if "end_dt" in lesson:
        return lesson["end_dt"]
    today = datetime.date.today()
    return datetime.datetime.combine(today, _parse_time(lesson["end"]))
