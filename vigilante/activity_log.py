"""Activity log (bitácora) for the whole day (local, free: no camera, no Claude).

Runs always (systemd user service), separate from the watcher. Every 5 s it writes the
active window and whether you are touching the PC (keyboard/mouse activity, never WHAT
you type). Each day is summarized into blocks:

    study         study apps/pages, or a watcher session running
    leisure       YouTube (not music), social media... in the active window
    music         a music tab in the active window (nightcore, YouTube Music)
    dead          "dead time": jumping between windows without staying anywhere
    absent        no keyboard/mouse for 5+ min (PC left on), unless watching a video
    other         everything else (terminal, file manager, settings...)

Files (not in git): ~/.local/share/vigilante/activity_log/
    raw/YYYY-MM-DD.jsonl     raw samples (deleted after 7 days)
    days/YYYY-MM-DD.json     daily summary (kept)
    days/YYYY-MM-DD.md       readable daily summary
(older data lives in bitacora/crudo and bitacora/dias: it is read through compat and never touched)

    uv run python -m vigilante.activity_log            # run the logger
    uv run python -m vigilante.activity_log today      # summary of today so far
    uv run python -m vigilante.activity_log summary 2026-11-30
    uv run python -m vigilante.activity_log classify [min]

The old Spanish verbs (registrar, hoy, resumen, clasificar) still work as aliases, and
`python -m vigilante.bitacora` is a shim that calls main() here (the installed systemd unit uses it).
"""

import datetime
import glob
import json
import os
import select
import struct
import subprocess
import sys
import threading
import time

from . import compat
from . import config as cfgmod
from . import daily_plan
from .i18n import tr

BASE = os.path.expanduser("~/.local/share/vigilante/activity_log")
RAW_DIR = os.path.join(BASE, "raw")
DAYS_DIR = os.path.join(BASE, "days")
OLD_BASE = os.path.expanduser("~/.local/share/vigilante/bitacora")      # before the migration (read only)
OLD_RAW_DIR = os.path.join(OLD_BASE, "crudo")
OLD_DAYS_DIR = os.path.join(OLD_BASE, "dias")
WATCHER_STATE_FILE = os.path.expanduser("~/.local/state/vigilante/watcher_state.json")
LEARNED_FILE = os.path.join(BASE, "classifications.json")   # patterns Haiku already classified

SAMPLE_SECONDS = 5
CATEGORIES = ["study", "leisure", "music", "dead", "other", "absent"]


# ---------------------------------------------------------------------- input activity
class InputActivity:
    """Last time the keyboard or mouse was used. Reads raw evdev events (only their
    existence, never the keys) from the keyboard/mouse devices. User is in group 'input'."""

    def __init__(self):
        self.last = time.time()
        self.fds = {}
        thread = threading.Thread(target=self._loop, daemon=True)
        thread.start()

    def _open_devices(self):
        paths = glob.glob("/dev/input/by-id/*-event-kbd") + glob.glob("/dev/input/by-id/*-event-mouse")
        for path in paths:
            real = os.path.realpath(path)
            if real not in self.fds:
                try:
                    self.fds[real] = os.open(real, os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    pass

    def _loop(self):
        last_scan = 0.0
        while True:
            # Re-scan now and then (USB devices can be plugged in later)
            if time.time() - last_scan > 60:
                self._open_devices()
                last_scan = time.time()
            if not self.fds:
                time.sleep(5)
            else:
                ready, _, _ = select.select(list(self.fds.values()), [], [], 5)
                for fd in ready:
                    try:
                        data = os.read(fd, 24 * 64)
                    except OSError:
                        data = b""
                    if data:
                        self.last = time.time()
                    else:
                        # Device gone: forget it
                        for path, f in list(self.fds.items()):
                            if f == fd:
                                os.close(fd)
                                del self.fds[path]

    def idle_seconds(self):
        return int(time.time() - self.last)


# ---------------------------------------------------------------------- hyprland
def setup_hyprland_env():
    """A service does not inherit HYPRLAND_INSTANCE_SIGNATURE: find the live instance.
    Called again whenever hyprctl fails (Hyprland started later, or was restarted)."""
    base = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid()), "hypr")
    current = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if current and os.path.exists(os.path.join(base, current, ".socket.sock")):
        return
    candidates = []
    for name in os.listdir(base) if os.path.isdir(base) else []:
        socket = os.path.join(base, name, ".socket.sock")
        if os.path.exists(socket):
            candidates.append((os.path.getmtime(os.path.join(base, name)), name))
    if candidates:
        candidates.sort()
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = candidates[-1][1]


def active_window():
    try:
        d = json.loads(subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True,
                                      timeout=5).stdout)
        return d.get("class", "") or "", d.get("title", "") or "", bool(d.get("fullscreen"))
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return "", "", False


def watcher_session():
    """(subject, state) of the watcher session running now, or ('', '')."""
    # compat.read_json upgrades the data and falls back to the old estado_vigilante.json
    d = compat.read_json(WATCHER_STATE_FILE, {})
    if isinstance(d, dict):
        if d.get("subject") and d.get("state") in ("watching", "pause", "break") \
                and time.time() - d.get("ts", 0) < 60:
            return d["subject"], d["state"]
    return "", ""


# ---------------------------------------------------------------------- logger
def summarize_pending():
    """Days with raw data but no summary (PC was off at midnight): summarize them now."""
    today = datetime.date.today().isoformat()
    for date_text in raw_dates():
        # a summary in the old folder (dias/) also counts: it is read through compat
        if date_text < today and not has_summary(date_text):
            summarize_day(date_text)


def raw_dates():
    """Dates (YYYY-MM-DD) that have raw samples, in the new or in the old folder."""
    dates = set()
    for folder in (RAW_DIR, OLD_RAW_DIR):
        for path in glob.glob(os.path.join(folder, "*.jsonl")):
            dates.add(os.path.basename(path)[:10])
    return sorted(dates)


def has_raw(date_text):
    return os.path.exists(os.path.join(RAW_DIR, date_text + ".jsonl")) \
        or os.path.exists(os.path.join(OLD_RAW_DIR, date_text + ".jsonl"))


def has_summary(date_text):
    return os.path.exists(os.path.join(DAYS_DIR, date_text + ".json")) \
        or os.path.exists(os.path.join(OLD_DAYS_DIR, date_text + ".json"))


def run():
    setup_hyprland_env()
    os.makedirs(RAW_DIR, exist_ok=True)
    summarize_pending()
    clean_old_raw()
    try:
        closed = daily_plan.close_pending_days(cfgmod.load(), load_samples)
        if closed:
            print(tr("plan: días cerrados al arrancar:", "plan: days closed at startup:"), closed, flush=True)
    except Exception as e:
        print(tr("cerrar pendientes falló:", "closing pending days failed:"), e, flush=True)
    activity = InputActivity()
    last_day = datetime.date.today()
    last_classification = time.time()
    supervisor = daily_plan.Supervisor()
    last_plan_check = 0.0
    today_samples = load_samples(datetime.date.today().isoformat())
    while True:
        # Daily plan: every minute, nag if behind (popups) and close the day at the deadline
        if time.time() - last_plan_check > 60:
            last_plan_check = time.time()
            try:
                cfg = cfgmod.load()
                cat = classify_sample(today_samples[-1], cfg) if today_samples else "other"
                supervisor.check(cfg, today_samples, SAMPLE_SECONDS, cat, activity.idle_seconds())
            except Exception as e:
                print(tr("plan diario falló:", "daily plan failed:"), e, flush=True)
        # A few times a day (every `classify_every_hours`): ask Haiku about unknown windows that already
        # add up to 10+ minutes today. Only calls Claude if there is something new.
        every = cfgmod.load().get("activity_log", {}).get("classify_every_hours", 4) * 3600
        if time.time() - last_classification > every:
            last_classification = time.time()
            try:
                cfg = cfgmod.load()
                learn_unknown(datetime.date.today().isoformat(), cfg,
                                      cfg.get("activity_log", {}).get("classify_min_min", 10))
            except Exception as e:  # never let the logger die because of this
                print(tr("clasificar falló:", "classify failed:"), e, flush=True)
        today = datetime.date.today()
        if today != last_day:
            # Close yesterday (and any older pending day) if the 22:00 check did not run
            try:
                daily_plan.close_pending_days(cfgmod.load(), load_samples)
            except Exception as e:
                print(tr("cerrar plan falló:", "closing the plan failed:"), e, flush=True)
            today_samples = []
            # New day: classify yesterday's long unknown windows, summarize it and clean old raw files
            try:
                cfg = cfgmod.load()
                learn_unknown(last_day.isoformat(), cfg,
                                      cfg.get("activity_log", {}).get("classify_min_min", 10))
            except Exception as e:
                print(tr("clasificar falló:", "classify failed:"), e, flush=True)
            summarize_day(last_day.isoformat())
            clean_old_raw()
            last_day = today
        window_class, title, fullscreen = active_window()
        if not window_class and not title:
            # hyprctl failed or no window focused: maybe Hyprland is (re)starting
            setup_hyprland_env()
        sample = {"t": int(time.time()), "c": window_class, "w": title[:160], "i": activity.idle_seconds()}
        if fullscreen:
            sample["fs"] = 1
        session, session_state = watcher_session()
        if session:
            sample["s"] = session[:80]
            sample["e"] = session_state
        with open(os.path.join(RAW_DIR, today.isoformat() + ".jsonl"), "a") as f:
            f.write(json.dumps(sample, ensure_ascii=False) + "\n")
        today_samples.append(sample)
        time.sleep(SAMPLE_SECONDS)


def load_samples(date_text):
    """Raw samples of a day: old file first, then the new one (compat upgrades the "e" values)."""
    return compat.read_jsonl_lines(os.path.join(RAW_DIR, date_text + ".jsonl"))


def clean_old_raw(days=7):
    """Raw samples older than N days are deleted (the daily summary stays). Only the new folder:
    the old files are never deleted."""
    limit = datetime.date.today() - datetime.timedelta(days=days)
    for path in glob.glob(os.path.join(RAW_DIR, "*.jsonl")):
        try:
            date_text = datetime.date.fromisoformat(os.path.basename(path)[:10])
        except ValueError:
            continue
        summary = os.path.join(DAYS_DIR, date_text.isoformat() + ".json")
        if date_text < limit and (os.path.exists(summary) or has_summary(date_text.isoformat())):
            os.remove(path)


# ---------------------------------------------------------------------- classification
def _contains(text, items):
    text = text.lower()
    for x in items:
        if x.lower() in text:
            return True
    return False


def _strip_browser(title):
    """'Page - Google Chrome' -> 'Page' (the browser name is not useful to classify)."""
    for suffix in (" - Google Chrome", " — Mozilla Firefox", " - Mozilla Firefox", " - Chromium"):
        if title.endswith(suffix):
            return title[:-len(suffix)]
    return title


def load_learned():
    data = compat.read_json(LEARNED_FILE, None)
    if not isinstance(data, dict):
        data = {}
    data.setdefault("patterns", {})
    data.setdefault("titles", {})
    return data


_LEARNED_CACHE = {"data": None, "ts": 0}


def learned():
    """Cached for 60 s (the file changes only when Haiku classifies something new)."""
    if _LEARNED_CACHE["data"] is None or time.time() - _LEARNED_CACHE["ts"] > 60:
        _LEARNED_CACHE["data"] = load_learned()
        _LEARNED_CACHE["ts"] = time.time()
    return _LEARNED_CACHE["data"]


def classify_sample(m, cfg):
    """Category of one sample (before the dead-time pass)."""
    b = cfg.get("activity_log", {})
    lists = cfg.get("lists", {})
    watching_video = m.get("fs") and _contains(m["w"], ["youtube", "netflix", "twitch", "prime video", "disney"])
    if m["i"] >= b.get("absent_s", 300) and not watching_video:
        return "absent"
    if m.get("s"):
        return "study"
    if _contains(m["w"], lists.get("music_titles", [])) or "music.youtube" in m["w"].lower() \
            or "youtube music" in m["w"].lower():
        return "music"
    if _contains(m["w"], b.get("leisure_titles", [])) or _contains(m["c"], b.get("leisure_apps", [])):
        return "leisure"
    if _contains(m["w"], b.get("study_titles", [])) or _contains(m["c"], b.get("study_apps", [])):
        return "study"
    # Learned by Haiku: exact title first, then general patterns
    ap = learned()
    key = m["c"] + "|" + _strip_browser(m["w"])
    if key in ap["titles"]:
        return ap["titles"][key]
    for pattern, cat in ap["patterns"].items():
        if pattern.lower() in m["w"].lower() or pattern.lower() == m["c"].lower():
            return cat
    return "other"


CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "category": {"type": "string", "enum": ["study", "leisure", "music", "other"]},
                    "pattern": {"type": "string"},
                },
                "required": ["n", "category", "pattern"],
            },
        },
    },
    "required": ["items"],
}


def learn_unknown(date_text, cfg, min_minutes=10):
    """Windows still 'other' that add up to `min_minutes` minutes today -> ask Haiku (text only, no
    screenshots) whether they are study or leisure, and remember the answer for good."""
    from . import claude_cli
    if not has_raw(date_text):
        return 0
    seconds_by_key = {}
    for m in load_samples(date_text):
        if m.get("w") and classify_sample(m, cfg) == "other":
            key = m["c"] + "|" + _strip_browser(m["w"])
            seconds_by_key[key] = seconds_by_key.get(key, 0) + SAMPLE_SECONDS
    ap = load_learned()
    pending = [k for k, s in sorted(seconds_by_key.items(), key=lambda x: -x[1])
                  if s >= min_minutes * 60 and k not in ap["titles"] and k not in ap.get("reviewed", {})][:15]
    if not pending:
        return 0
    per = cfg.get("personal", {})
    subjects = [c["subject"] for c in cfg.get("lessons", [])]
    lines = [tr("%d. app=%s | título=%s | %d min hoy", "%d. app=%s | title=%s | %d min today") % (i, k.split("|", 1)[0], k.split("|", 1)[1][:120],
                                                       seconds_by_key[k] // 60) for i, k in enumerate(pending)]
    text = tr("Clasificá estas ventanas en las que un estudiante pasó tiempo hoy.\n"
              "Él: %s. Materias/temas: %s. Objetivos: %s.\n"
              "Categorías: study (material de la facultad, programar sus proyectos, documentación, trámites "
              "de la carrera), leisure (entretenimiento, redes, videos que no son de estudio, compras, juegos), "
              "music (reproducir música), other (herramientas del sistema, configuración, cosas neutras).\n"
              "'pattern': un texto corto y general que identifique al sitio o app para clasificar futuras "
              "ventanas parecidas (ej. el dominio o el nombre de la app). Vacío si el título es demasiado "
              "específico o ambiguo.\n\n%s",
              "Classify these windows a student spent time on today.\n"
              "Student: %s. Subjects/topics: %s. Goals: %s.\n"
              "Categories: study (university material, programming their own projects, documentation, "
              "paperwork for the degree), leisure (entertainment, social media, non-study videos, shopping, "
              "games), music (playing music), other (system tools, settings, neutral things).\n"
              "'pattern': a short, general text that identifies the site or app, to classify similar windows "
              "in the future (e.g. the domain or the app name). Empty if the title is too specific or "
              "ambiguous.\n\n%s") % (
                  per.get("who", tr("estudiante", "student")), ", ".join(subjects) or tr("sus materias", "their subjects"),
                  "; ".join(per.get("goals", [])), "\n".join(lines))
    m = cfg["models"]
    res, info = claude_cli.ask(m["routine"], tr("Clasificás actividad de una PC. Respondé solo el JSON pedido.",
                                              "You classify activity on a PC. Answer only with the requested JSON."),
                               text, [], CLASSIFY_SCHEMA, m.get("timeout_seconds", 90))
    if res is None:
        return 0
    ap.setdefault("reviewed", {})
    new_count = 0
    for it in res["items"]:
        if 0 <= it["n"] < len(pending):
            key = pending[it["n"]]
            ap["titles"][key] = it["category"]
            ap["reviewed"][key] = date_text
            pattern = it["pattern"].strip()
            # Only reasonably specific patterns (avoid things like "a" or "google")
            if len(pattern) >= 5 and pattern.lower() not in ("google", "chrome", "google chrome", "firefox"):
                ap["patterns"][pattern] = it["category"]
            new_count = new_count + 1
    os.makedirs(BASE, exist_ok=True)
    with open(LEARNED_FILE, "w") as f:
        json.dump(ap, f, ensure_ascii=False, indent=1)
    _LEARNED_CACHE["data"] = None
    with open(os.path.join(BASE, "usage.jsonl"), "a") as f:
        f.write(json.dumps({"ts": int(time.time()), "usage": "classify", "tokens_in": info["tokens_in"],
                            "tokens_out": info["tokens_out"], "items": new_count}) + "\n")
    return new_count


def _mark_dead_time(samples, cats, cfg):
    """Dead time: windows of 3+ minutes jumping between windows (many switches, no study)."""
    b = cfg.get("activity_log", {})
    window_s = b.get("dead_window_s", 180)
    min_switches = b.get("dead_changes", 6)
    n = len(samples)
    i = 0
    while i < n:
        # Count window switches in the next `ventana` seconds
        j = i
        switches = 0
        has_study = False
        while j + 1 < n and samples[j + 1]["t"] - samples[i]["t"] <= window_s:
            if (samples[j + 1]["c"], samples[j + 1]["w"]) != (samples[j]["c"], samples[j]["w"]):
                switches = switches + 1
            if cats[j] == "study":
                has_study = True
            j = j + 1
        if switches >= min_switches and not has_study:
            k = i
            while k <= j:
                if cats[k] in ("other", "leisure"):
                    cats[k] = "dead"
                k = k + 1
        i = i + 1
    return cats


def _blocks(samples, cats, min_seconds=120):
    """Consecutive samples of the same category -> blocks; tiny blocks are merged into neighbors."""
    blocks = []
    for m, c in zip(samples, cats):
        if blocks and blocks[-1]["cat"] == c and m["t"] - blocks[-1]["end"] <= 3 * SAMPLE_SECONDS:
            blocks[-1]["end"] = m["t"]
            blocks[-1]["windows"][m["w"] or m["c"]] = blocks[-1]["windows"].get(m["w"] or m["c"], 0) + 1
        else:
            blocks.append({"cat": c, "start": m["t"], "end": m["t"], "windows": {m["w"] or m["c"]: 1}})
    # Merge blocks shorter than `min_seconds` into the previous one
    clean = []
    for bl in blocks:
        if clean and bl["end"] - bl["start"] < min_seconds:
            clean[-1]["end"] = bl["end"]
            for w, k in bl["windows"].items():
                clean[-1]["windows"][w] = clean[-1]["windows"].get(w, 0) + k
        elif clean and clean[-1]["cat"] == bl["cat"]:
            clean[-1]["end"] = bl["end"]
            for w, k in bl["windows"].items():
                clean[-1]["windows"][w] = clean[-1]["windows"].get(w, 0) + k
        else:
            clean.append(bl)
    for bl in clean:
        top = sorted(bl["windows"].items(), key=lambda x: -x[1])[:3]
        bl["main"] = [w for w, _ in top]
        bl["min"] = round((bl["end"] - bl["start"] + SAMPLE_SECONDS) / 60)
        del bl["windows"]
    return clean


def summarize_day(date_text, cfg=None):
    """Build the daily summary (json + md). Returns the summary dict or None."""
    if cfg is None:
        cfg = cfgmod.load()
    samples = load_samples(date_text)
    if not samples:
        return None
    cats = [classify_sample(m, cfg) for m in samples]
    cats = _mark_dead_time(samples, cats, cfg)
    totals = {c: 0 for c in CATEGORIES}
    for c in cats:
        totals[c] = totals[c] + SAMPLE_SECONDS
    totals_min = {c: round(s / 60) for c, s in totals.items()}
    blocks = _blocks(samples, cats)

    # Dead time and leisure moments, with what came right before (patterns)
    moments = []
    i = 0
    while i < len(blocks):
        bl = blocks[i]
        if bl["cat"] in ("dead", "leisure") and bl["min"] >= 5:
            before = blocks[i - 1] if i > 0 else None
            moments.append({
                "time": datetime.datetime.fromtimestamp(bl["start"]).strftime("%H:%M"),
                "cat": bl["cat"], "min": bl["min"], "what": bl["main"][:2],
                "before": "%s (%s)" % (before["cat"], (before["main"] or [""])[0][:50]) if before else "",
            })
        i = i + 1

    summary = {"date": date_text, "totals_min": totals_min, "blocks": [
        {"start": datetime.datetime.fromtimestamp(b["start"]).strftime("%H:%M"),
         "end": datetime.datetime.fromtimestamp(b["end"]).strftime("%H:%M"),
         "cat": b["cat"], "min": b["min"], "main": b["main"]} for b in blocks],
        "moments": moments}
    os.makedirs(DAYS_DIR, exist_ok=True)
    with open(os.path.join(DAYS_DIR, date_text + ".json"), "w") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DAYS_DIR, date_text + ".md"), "w") as f:
        f.write(markdown(summary))
    return summary


ICONS = {"study": "📚", "leisure": "📺", "music": "🎵", "dead": "🌀", "other": "💻", "absent": "💤"}


def _category_label(cat):
    """Category name as shown in the markdown (the persisted values are English)."""
    labels = {"study": tr("estudio", "study"), "leisure": tr("ocio", "leisure"), "music": tr("musica", "music"),
              "dead": tr("muerto", "dead time"), "other": tr("otro", "other"), "absent": tr("ausente", "away")}
    return labels.get(cat, cat)


def _before_label(text):
    """moments[].before is "<category> (<window title>)": only the category word is translated."""
    head, sep, rest = text.partition(" (")
    return _category_label(head) + sep + rest


def markdown(r):
    t = r["totals_min"]
    active = sum(v for k, v in t.items() if k != "absent")
    L = [tr("# Bitácora — %s", "# Activity log — %s") % r["date"], ""]
    L.append(tr("| | Minutos | % del tiempo activo |", "| | Minutes | % of active time |"))
    L.append("|---|---|---|")
    for c in ["study", "leisure", "music", "dead", "other"]:
        L.append("| %s %s | %d | %d%% |" % (ICONS[c], _category_label(c), t[c], round(100 * t[c] / active) if active else 0))
    L.append(tr("| %s ausente (PC prendida sin uso) | %d | — |", "| %s away (PC on but unused) | %d | — |") % (ICONS["absent"], t["absent"]))
    L.append("")
    if r["moments"]:
        L.append(tr("## Ocio y tiempo muerto (5 min o más)", "## Leisure and dead time (5 min or more)"))
        L.append("")
        for m in r["moments"]:
            L.append(tr("- **%s** %s %s %d min: %s — antes: %s", "- **%s** %s %s %d min: %s — before: %s") % (
                m["time"], ICONS[m["cat"]], _category_label(m["cat"]), m["min"],
                " / ".join(x[:60] for x in m["what"]), _before_label(m["before"])))
        L.append("")
    L.append(tr("## El día", "## The day"))
    L.append("")
    L.append("```")
    for b in r["blocks"]:
        L.append("%s-%s  %s %-8s %4d min  %s" % (b["start"], b["end"], ICONS[b["cat"]], _category_label(b["cat"]), b["min"],
                                                 (b["main"] or [""])[0][:70]))
    L.append("```")
    return "\n".join(L) + "\n"


def main(argv=None):
    """CLI. English verbs plus the old Spanish ones as aliases (the systemd unit calls `registrar`)."""
    if argv is None:
        argv = sys.argv[1:]
    command = argv[0] if len(argv) > 0 else "run"
    if command in ("run", "registrar"):
        run()
    elif command in ("today", "hoy"):
        r = summarize_day(datetime.date.today().isoformat())
        print(daily_plan.status_text())
        print()
        print(markdown(r) if r else tr("Todavía no hay datos de hoy.", "There is no data for today yet."))
    elif command in ("classify", "clasificar"):
        n = learn_unknown(datetime.date.today().isoformat(), cfgmod.load(),
                          int(argv[1]) if len(argv) > 1 else 10)
        print(tr("clasificadas:", "classified:"), n)
        print(json.dumps(load_learned(), ensure_ascii=False, indent=1)[:1500])
    elif command in ("summary", "resumen"):
        r = summarize_day(argv[1])
        print(markdown(r) if r else tr("No hay datos de ese día.", "There is no data for that day."))


if __name__ == "__main__":
    main()
