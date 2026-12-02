"""Daily study plan: X verified minutes per day, enforced with nagging popups.

Runs inside the activity log service (always on). Only VERIFIED study counts: minutes in
which the watcher was really watching (study sessions or classes, state "watching").

During the day (from start_time to deadline_time), if you are behind the expected pace,
not in a session and at the PC, it nags with popups. They get more frequent and harder
as the deadline approaches, and harder if you are in leisure (YouTube, Instagram...).
The popup also opens the Vigilante app so you can start right away.

At deadline_time the day is closed: what is missing becomes debt (+interest) for tomorrow.

Files: ~/.local/share/vigilante/daily_plan.json    (history + current debt)
       ~/.local/state/vigilante/plan_today.json    (today's progress, read by the app)
The old Spanish-named files (plan_diario.json, plan_hoy.json) are still read (compat) but never written.
"""

import datetime
import json
import os
import subprocess
import time

from . import compat
from .i18n import tr

BASE = os.path.expanduser("~/.local/share/vigilante")
HISTORY_FILE = os.path.join(BASE, "daily_plan.json")
PLAN_CONFIG_FILE = os.path.join(BASE, "plan_config.json")   # targets raised from the app (never lower than config)
TODAY_FILE = os.path.expanduser("~/.local/state/vigilante/plan_today.json")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POPUP = os.path.join(ROOT, "vigilante", "popup.py")
APP = os.path.join(ROOT, "vigilante", "app.py")
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DEBT_TITLE = "Deuda de estudio"


def _result_text(result):
    """Display text of a persisted day result ("met", "partial", "not_met", "free", "in_progress")."""
    if result == "met":
        return tr("cumplido", "achieved")
    if result == "partial":
        return tr("parcial", "partial")
    if result == "not_met":
        return tr("no cumplido", "not achieved")
    if result == "free":
        return tr("libre", "free")
    if result == "in_progress":
        return tr("en curso", "in progress")
    return result


result_text = _result_text   # public name (used by periodic_evaluation)


# Persisted sample state / category values: English, but old Spanish ones are still accepted
def _is_watching(sample):
    return sample.get("e", "watching") in ("watching", "vigilando")


def _is_leisure_or_dead(category):
    return category in ("leisure", "dead", "ocio", "muerto")


# ---------------------------------------------------------------------- Super Productivity
def _sp_is_open():
    r = subprocess.run(["pgrep", "-f", "[s]uper-productivity"], capture_output=True)
    return r.returncode == 0


class SPData:
    """Today's study tasks from Super Productivity (via the plugin), refreshed every 10 min."""

    def __init__(self):
        self.data = None
        self.ts = 0.0

    def get(self, force=False):
        if not force and time.time() - self.ts < 600:
            return self.data
        self.ts = time.time()
        if not _sp_is_open():
            return self.data
        try:
            from . import sp_cmd
            before = os.path.getmtime(sp_cmd.EXPORT_FILE) if os.path.exists(sp_cmd.EXPORT_FILE) else 0
            r = sp_cmd.send([{"op": "export"}], wait_seconds=10)
            if r is not None and os.path.exists(sp_cmd.EXPORT_FILE) and os.path.getmtime(sp_cmd.EXPORT_FILE) > before:
                self.data = compat.read_json(sp_cmd.EXPORT_FILE, self.data)
        except (OSError, json.JSONDecodeError):
            pass
        return self.data


def todays_tasks(cfg, data):
    """Study tasks planned for today in SP (parent tasks with dueDay today or the 'Today' tag)."""
    if not data:
        return []
    today = datetime.date.today().isoformat()
    tags = [e.lower() for e in cfg.get("superproductivity", {}).get("study_tags", ["estudio"])]
    result = []
    for t in data["tasks"]:
        if t["done"] or t["parent"]:
            continue
        is_today = t.get("dueDay") == today or "Today" in t["tags"]
        is_study = any(e.lower() in tags for e in t["tags"])
        if is_today and is_study:
            result.append({"id": t["id"], "title": t["title"], "estimate": t.get("estimate_min", 0)})
    return result


def minutes_per_task(samples, sample_seconds):
    """Verified minutes per task title (the watcher writes 'Parent > Subtask'; we group by parent)."""
    per = {}
    for m in samples:
        if m.get("s") and _is_watching(m):
            title = m["s"].split(" > ")[0]
            per[title] = per.get(title, 0) + sample_seconds
    return {t: round(s / 60) for t, s in per.items()}


def update_debt_in_sp(debt_min, origin_date):
    """Debt as a task in SP for tomorrow (or mark it done when paid)."""
    try:
        from . import sp_cmd
        if not _sp_is_open():
            return False
        data = sp_cmd.export()
        if data is None:
            return False
        data = compat.upgrade(data, "sp_export")
        open_tasks = [t for t in data["tasks"] if t["title"].startswith(DEBT_TITLE) and not t["done"]]
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        commands = []
        if debt_min > 0:
            title = "%s: %d min" % (DEBT_TITLE, debt_min)
            notes = tr("Lo que faltó del plan diario del %s (+interés). Se paga con estudio verificado.",
                       "What was missing from the daily plan of %s (+interest). It is paid with verified study.") % origin_date
            if open_tasks:
                commands.append({"op": "updateTask", "taskId": open_tasks[0]["id"],
                                 "changes": {"title": title, "timeEstimate": debt_min * 60000,
                                             "dueDay": tomorrow, "notes": notes}})
            else:
                commands.append({"op": "addTask", "title": title, "tags": ["estudio"],
                                 "estimate_min": debt_min, "dueDay": tomorrow, "notes": notes})
        else:
            for t in open_tasks:
                commands.append({"op": "updateTask", "taskId": t["id"], "changes": {"isDone": True}})
        if commands:
            sp_cmd.send(commands, wait_seconds=15)
        return True
    except (OSError, json.JSONDecodeError):
        return False


def _time_on(text, date):
    h, m = text.split(":")
    return datetime.datetime.combine(date, datetime.time(int(h), int(m)))


def load_history():
    # Through compat: old plan_diario.json if daily_plan.json does not exist yet (keys and values upgraded)
    return compat.read_json(HISTORY_FILE, {"debt_min": 0, "days": {}})


def save_history(data):
    os.makedirs(BASE, exist_ok=True)
    with open(HISTORY_FILE, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def daily_target(cfg, date, data, sp_tasks=None):
    """Base minutes for that weekday + debt carried from previous days.
    With target_from_sp: the base is the sum of today's SP study estimates (between base and 2x base)."""
    pcfg = cfg.get("daily_plan", {})
    base = pcfg.get("target_min", {}).get(WEEKDAYS[date.weekday()], 0)
    # Targets set in the app: they can only raise the config value
    app_cfg = compat.read_json(PLAN_CONFIG_FILE, None)
    if app_cfg is not None:
        try:
            base = max(base, int(app_cfg.get("target_min", {}).get(WEEKDAYS[date.weekday()], 0)))
        except ValueError:
            pass
    # Claude's own floor (periodic evaluation): on weekdays the target never goes below it,
    # whatever the config or SP say
    if date.weekday() < 5:
        from .periodic_evaluation import current_floor
        base = max(base, current_floor())
    if pcfg.get("target_from_sp", False) and sp_tasks and base > 0:
        total = sum(t["estimate"] for t in sp_tasks if not t["title"].startswith(DEBT_TITLE))
        if total > 0:
            base = min(2 * base, max(base, total))
    day = data["days"].get(date.isoformat())
    if day is not None:
        return day["target"], day["debt_in"]
    return base + data.get("debt_min", 0), data.get("debt_min", 0)


def verified_minutes(samples, sample_seconds):
    """Samples taken while the watcher was really watching (state 'watching')."""
    n = 0
    for m in samples:
        if m.get("s") and _is_watching(m):
            n = n + 1
    return round(n * sample_seconds / 60)


def close_day(cfg, date, done):
    """End of the day: what is missing becomes debt (with interest) for tomorrow."""
    pcfg = cfg.get("daily_plan", {})
    data = load_history()
    if date.isoformat() in data["days"] and data["days"][date.isoformat()].get("closed"):
        return data["days"][date.isoformat()]
    # Days before the plan started are free: no target, no debt (bug fixed 2026-12-01: the midnight
    # close did not check `since` and charged 120 min of debt for a free day)
    if date.isoformat() < pcfg.get("since", "2000-01-01"):
        data["days"][date.isoformat()] = {"target": 0, "debt_in": 0, "done": done, "result": "free",
                                          "debt_out": 0, "streak": 0, "closed": True}
        save_history(data)
        return data["days"][date.isoformat()]
    target, debt_in = daily_target(cfg, date, data)
    missing = max(0, target - done)
    if missing > 0:
        debt = min(pcfg.get("max_debt_min", 120), round(missing * (1 + pcfg.get("interest", 0.25))))
        result = "not_met" if done < target * 0.5 else "partial"
    else:
        debt = 0
        result = "met"
    streak = 0
    if result == "met":
        previous = data["days"].get((date - datetime.timedelta(days=1)).isoformat())
        streak = (previous or {}).get("streak", 0) + 1
    data["days"][date.isoformat()] = {"target": target, "debt_in": debt_in, "done": done,
                                      "result": result, "debt_out": debt, "streak": streak,
                                      "closed": True}
    data["debt_min"] = debt
    save_history(data)
    return data["days"][date.isoformat()]


def close_pending_days(cfg, samples_of):
    """Close every unclosed day from the plan start up to yesterday (PC was off at 22:00 or at midnight).
    Turning the PC off no longer skips the debt. samples_of(date) -> raw activity log samples of that day."""
    pcfg = cfg.get("daily_plan", {})
    since = pcfg.get("since", "")
    if not since:
        return []
    data = load_history()
    date = datetime.date.fromisoformat(since)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    closed = []
    last = None
    while date <= yesterday:
        if not data["days"].get(date.isoformat(), {}).get("closed"):
            done = verified_minutes(samples_of(date.isoformat()), 5)
            last = close_day(cfg, date, done)
            closed.append(date.isoformat())
            data = load_history()
        date = date + datetime.timedelta(days=1)
    if last is not None and pcfg.get("debt_in_sp", True):
        update_debt_in_sp(last["debt_out"], closed[-1])
    return closed


def _graphical_env():
    """Display variables as the user session has them NOW (the service may predate Hyprland)."""
    env = dict(os.environ)
    try:
        out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True,
                             timeout=5).stdout
        for line in out.splitlines():
            key, _, value = line.partition("=")
            if key in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE",
                       "XDG_RUNTIME_DIR"):
                env[key] = value
    except (subprocess.SubprocessError, OSError):
        pass
    return env


def _app_is_open():
    r = subprocess.run(["pgrep", "-f", "^/usr/bin/python3 " + APP], capture_output=True)
    return r.returncode == 0


class Supervisor:
    """Checked every minute by the activity log service."""

    def __init__(self):
        self.sp = SPData()
        self.last_warning = 0.0
        self.warnings = 0
        self.congratulated = ""
        self.popup = None

    def check(self, cfg, today_samples, sample_seconds, current_category, idle_seconds):
        pcfg = cfg.get("daily_plan", {})
        if not pcfg.get("enabled", True):
            return None
        today = datetime.date.today()
        now = datetime.datetime.now()
        data = load_history()
        sp_data = self.sp.get()
        sp_tasks = todays_tasks(cfg, sp_data)
        self.snapshots_and_evaluation(cfg, sp_data)
        target, debt = daily_target(cfg, today, data, sp_tasks)
        if today.isoformat() < pcfg.get("since", "2000-01-01"):
            target = 0   # the plan has not started yet: the day is free
            debt = 0
        done = verified_minutes(today_samples, sample_seconds)
        start_time = _time_on(pcfg.get("start_time", "10:00"), today)
        deadline = _time_on(pcfg.get("deadline_time", "22:00"), today)
        fraction = 0.0
        if now > start_time:
            fraction = min(1.0, (now - start_time).total_seconds() / max(1, (deadline - start_time).total_seconds()))
        expected = round(target * fraction * pcfg.get("pace_tolerance", 0.8))
        in_session = bool(today_samples) and bool(today_samples[-1].get("s")) \
            and time.time() - today_samples[-1]["t"] < 30
        per_task = minutes_per_task(today_samples, sample_seconds)
        tasks = [{"title": t["title"], "estimate": t["estimate"], "done": per_task.get(t["title"], 0)}
                 for t in sp_tasks]
        state = {"date": today.isoformat(), "target": target, "debt": debt, "done": done, "tasks": tasks,
                 "expected": expected, "limit": pcfg.get("deadline_time", "22:00"), "ts": int(time.time()),
                 "streak": (data["days"].get((today - datetime.timedelta(days=1)).isoformat()) or {}).get("streak", 0)}
        os.makedirs(os.path.dirname(TODAY_FILE), exist_ok=True)
        with open(TODAY_FILE, "w") as f:
            json.dump(state, f)

        # The plan starts on the configured date (no nagging or debt before that)
        if today.isoformat() < pcfg.get("since", "2000-01-01"):
            return state

        # Close the day at the deadline
        if now >= deadline:
            if not data["days"].get(today.isoformat(), {}).get("closed"):
                r = close_day(cfg, today, done)
                if cfg.get("daily_plan", {}).get("debt_in_sp", True):
                    update_debt_in_sp(r["debt_out"], today.isoformat())
                self._popup(1 if r["result"] == "met" else 2,
                            tr("PLAN DE HOY: ", "TODAY'S PLAN: ") + result_text(r["result"]).upper(),
                            tr("Hiciste %d de %d min verificados. %s",
                               "You did %d of %d verified min. %s") % (
                                done, target, tr("¡Racha de %d días!", "%d-day streak!") % r["streak"] if r["streak"] else
                                tr("Mañana arrancás con %d min de deuda.",
                                   "Tomorrow you start with %d min of debt.") % r["debt_out"]))
            return state
        if target <= 0 or now < start_time:
            return state
        if done >= target:
            if self.congratulated != today.isoformat():
                self.congratulated = today.isoformat()
                self._popup(1, tr("¡PLAN CUMPLIDO!", "PLAN ACHIEVED!"),
                            tr("Hiciste %d de %d min. El resto del día es tuyo, sin culpa.",
                               "You did %d of %d min. The rest of the day is yours, guilt-free.") % (done, target))
            return state
        # Not nagging: in a session, away from the PC, or on pace
        if in_session or idle_seconds >= cfg.get("activity_log", {}).get("absent_s", 300) or done >= expected:
            self.warnings = 0
            return state

        # Behind: nag. More often as the deadline approaches, and twice as often in leisure.
        remaining_min = max(1, (deadline - now).total_seconds() / 60)
        missing = target - done
        every = max(pcfg.get("remind_minimum_min", 10),
                    pcfg.get("remind_every_min", 30) * min(1.0, remaining_min / (missing * 2)))
        if _is_leisure_or_dead(current_category):
            every = every / 2
        if time.time() - self.last_warning < every * 60:
            return state
        self.last_warning = time.time()
        self.warnings = self.warnings + 1
        level = 1
        if self.warnings >= 2 or _is_leisure_or_dead(current_category):
            level = 2
        if remaining_min < missing * 1.5 or self.warnings >= 4:
            level = 3
        where = ""
        if current_category in ("leisure", "ocio"):
            where = tr(" Y en este momento estás en ocio.", " And right now you are in leisure.")
        elif current_category in ("dead", "muerto"):
            where = tr(" Y en este momento estás saltando entre ventanas sin hacer nada.",
                       " And right now you are jumping between windows doing nothing.")
        suggested = ""
        pending = [t for t in tasks if t["estimate"] > t["done"]]
        if pending:
            t = max(pending, key=lambda x: x["estimate"] - x["done"])
            suggested = tr(" Te toca: %s (%d de %d min).", " Up next: %s (%d of %d min).") % (
                t["title"], t["done"], t["estimate"])
        text = tr("Llevás %d de %d min de estudio verificado (deuda incluida: %d). Te faltan %d y quedan %d min "
                  "hasta las %s.%s%s Abrí Vigilante y arrancá un pomodoro.",
                  "You have %d of %d min of verified study (debt included: %d). You are missing %d and there are %d min "
                  "left until %s.%s%s Open Vigilante and start a pomodoro.") % (
                     done, target, debt, missing, remaining_min, pcfg.get("deadline_time", "22:00"), where, suggested)
        self._popup(level, tr("ESTUDIÁ", "STUDY") if level < 3 else tr("NO LLEGÁS", "YOU WON'T MAKE IT"), text)
        if not _app_is_open():
            subprocess.Popen(["/usr/bin/python3", APP], env=_graphical_env(), stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        return state

    def snapshots_and_evaluation(self, cfg, sp_data):
        """Daily snapshot of SP + config (every 10 min, overwritten) and, every N days in the evening,
        Claude's periodic evaluation."""
        from . import periodic_evaluation as ep
        if time.time() - getattr(self, "last_snapshot", 0) > 600:
            self.last_snapshot = time.time()
            ep.save_daily_snapshot(cfg, sp_data)
        ecfg = cfg.get("periodic_evaluation", {})
        due = ep.due_time(cfg, load_history())
        if ecfg.get("enabled", True) and due is not None and datetime.datetime.now() >= due \
                and time.time() - getattr(self, "last_eval_attempt", 0) > 3600:
            self.last_eval_attempt = time.time()
            r, info = ep.evaluate(cfg, ecfg.get("every_days", 3))
            if r is not None:
                late = ""
                if (datetime.datetime.now() - due).total_seconds() > 2 * 3600:
                    late = tr(" (Atrasada: le tocaba el %s, la PC estaba apagada.)",
                              " (Late: it was due on %s, the PC was off.)") % due.strftime("%d/%m %H:%M")
                level = 1 if r["honesty"] == "good" and r["grade"] >= 7 else (3 if r["honesty"] == "cheat" else 2)
                self._popup(level, tr("EVALUACIÓN DE CLAUDE: %s/10", "CLAUDE'S EVALUATION: %s/10") % r["grade"],
                            tr("%s Piso desde ahora: %d min por día hábil.%s",
                               "%s Floor from now on: %d min per working day.%s") % (
                                r["message"][:400], r["daily_floor_min"], late))

    def _popup(self, level, title, text):
        if self.popup is not None and self.popup.poll() is None:
            self.popup.terminate()
        env = _graphical_env()
        self.popup = subprocess.Popen(["/usr/bin/python3", POPUP, str(level), title, text], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        subprocess.Popen(["notify-send", "-a", "Vigilante", "-u", "critical" if level >= 2 else "normal",
                          title, text], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def status_text():
    """Readable status: today + last 7 days (used by `python -m vigilante.daily_plan` and 'Mi día')."""
    lines = []
    h = compat.read_json(TODAY_FILE, None)
    if h is None or h.get("date") != datetime.date.today().isoformat():
        lines.append(tr("Plan de hoy: sin datos (¿está corriendo la bitácora?)",
                        "Today's plan: no data (is the activity log running?)"))
    elif h["target"] <= 0:
        lines.append(tr("Plan de hoy: libre", "Today's plan: free"))
    else:
        status = tr("cumplido ✅", "achieved ✅") if h["done"] >= h["target"] else (
            tr("al día", "on pace") if h["done"] >= h["expected"] else tr("ATRASADO ⚠", "BEHIND ⚠"))
        lines.append(tr("Plan de hoy: %d / %d min de estudio verificado (%s)",
                        "Today's plan: %d / %d min of verified study (%s)") % (h["done"], h["target"], status))
        lines.append(tr("  deuda incluida: %d min · a esta hora deberías llevar ~%d · límite %s · racha %d",
                        "  debt included: %d min · by now you should have ~%d · deadline %s · streak %d") % (
            h["debt"], h["expected"], h["limit"], h.get("streak", 0)))
    if h and h.get("tasks"):
        lines.append("")
        lines.append(tr("Tareas de estudio de hoy (Super Productivity):", "Today's study tasks (Super Productivity):"))
        for t in h["tasks"]:
            mark = "✅" if t["estimate"] and t["done"] >= t["estimate"] else "  "
            lines.append("  %s %-50s %3d / %3d min" % (mark, t["title"][:50], t["done"], t["estimate"]))
    data = load_history()
    days = sorted(data["days"].items())[-7:]
    if days:
        lines.append("")
        lines.append(tr("Últimos días:", "Last days:"))
        for date, d in days:
            lines.append(tr("  %s  %3d / %3d min  %-12s deuda→%d  racha %d",
                            "  %s  %3d / %3d min  %-12s debt→%d  streak %d") % (
                date, d["done"], d["target"], result_text(d["result"]), d["debt_out"], d["streak"]))
    lines.append("")
    lines.append(tr("Deuda actual para el próximo día: %d min", "Current debt for the next day: %d min") % data.get("debt_min", 0))
    from .periodic_evaluation import honesty_text
    u = compat.read_json(os.path.join(BASE, "evaluations", "last.json"), None)
    try:
        if u is None:
            raise OSError("no evaluation yet")
        lines.append(tr("Última evaluación de Claude (%s): %s/10, honestidad %s · piso %d min/día hábil",
                        "Claude's last evaluation (%s): %s/10, honesty %s · floor %d min/working day") % (
            u["date"], u["grade"], honesty_text(u["honesty"]), u["daily_floor_min"]))
    except (OSError, json.JSONDecodeError, KeyError):
        lines.append(tr("Evaluación de Claude: todavía no hubo (cada 3 días, a la noche)",
                        "Claude's evaluation: none yet (every 3 days, in the evening)"))
    return "\n".join(lines)


if __name__ == "__main__":
    print(status_text())
