"""Language of everything the user sees (popups, app, reports) and of the prompts sent to Claude.

Set it in config.toml / config.local.toml:

    [general]
    language = "en"   # "en" (default) or "es"

Usage: every user-facing text is written in both languages, side by side:

    from .i18n import tr
    popup(tr("Volvé a estudiar", "Back to studying"))
    msg = tr("Van %d min", "%d min so far") % minutes
"""

LANGUAGES = ["en", "es"]
DEFAULT = "en"

_state = {"language": None}


def set_language(cfg):
    """Take the language from an already loaded config (avoids loading it twice)."""
    language = cfg.get("general", {}).get("language", DEFAULT)
    if language not in LANGUAGES:
        language = DEFAULT
    _state["language"] = language


def _read_language():
    """Read [general] language straight from the TOML files (stdlib only), so the Tk GUIs that
    run with the system python can use this module without importing the rest of the package.
    Same order as config.py: the public config, then config.local.toml next to it overrides it."""
    import os
    import tomllib
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = "/etc/anti-procrastinacion/config.toml"
    if not os.path.exists(path):
        path = os.path.join(root, "config.toml")
    language = DEFAULT
    for p in [path, os.path.join(os.path.dirname(path), "config.local.toml")]:
        if os.path.exists(p):
            try:
                with open(p, "rb") as f:
                    language = tomllib.load(f).get("general", {}).get("language", language)
            except (OSError, tomllib.TOMLDecodeError):
                pass
    if language not in LANGUAGES:
        language = DEFAULT
    return language


def language():
    """Current language. Reads the config files the first time if nobody set it yet."""
    if _state["language"] is None:
        _state["language"] = _read_language()
    return _state["language"]


def tr(es, en):
    """Return the Spanish or the English text, depending on the configured language."""
    if language() == "es":
        return es
    return en
