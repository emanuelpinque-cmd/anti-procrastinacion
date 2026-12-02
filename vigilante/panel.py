"""Panel "Mi día" (My day): a visual dashboard (local HTML with inline SVG charts) of today and the history.

It reads only local files (activity log, daily plan, sessions, Claude's evaluations) and writes
~/.local/share/vigilante/panel.html, which opens in the browser. Nothing leaves the PC.

    uv run python -m vigilante.panel            # generate
    uv run python -m vigilante.panel --open     # generate and open (the old --abrir also works)
"""

import datetime
import glob
import html
import json
import os
import subprocess
import sys

from . import compat
from . import config as cfgmod
from .i18n import tr

BASE = os.path.expanduser("~/.local/share/vigilante")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_FILE = os.path.join(BASE, "panel.html")
HISTORY_DAYS = 14


def _load_json(path):
    """JSON file by its NEW path (compat falls back to the old one and upgrades the data)."""
    return compat.read_json(path, None)


IDLE_SECONDS = 120   # no keyboard/mouse for 2+ min = PC idle (unless a fullscreen video)
BROWSERS = ("google-chrome", "chromium", "firefox", "brave", "vivaldi")
SITES = [("youtube music", "YouTube Music"), ("youtube", "YouTube"), ("whatsapp", "WhatsApp"),
          ("instagram", "Instagram"), ("meet", "Google Meet"), ("gmail", "Gmail"), ("google docs", "Google Docs"),
          ("google drive", "Google Drive"), ("wikipedia", "Wikipedia"), ("chatgpt", "ChatGPT"),
          ("claude", "Claude"), ("github", "GitHub"), ("stack overflow", "Stack Overflow"), ("reddit", "Reddit"),
          ("twitch", "Twitch"), ("netflix", "Netflix"), ("mercadolibre", "Mercado Libre"), ("tiktok", "TikTok"),
          ("lev.", "LEV (campus)"), ("aula virtual", "Aula virtual"), ("new tab", "Pestaña nueva")]
APPS = {"foot": "Terminal (foot)", "kitty": "Terminal (kitty)", "com.microsoft.vscode": "VS Code", "code": "VS Code",
        "superproductivity": "Super Productivity", "obsidian": "Obsidian", "org.kde.okular": "Okular (PDF)",
        "org.pwmt.zathura": "Zathura (PDF)", "org.kde.dolphin": "Archivos", "steam": "Steam", "discord": "Discord",
        "vigilante-app": "Vigilante"}


def _translate_name(name):
    """Display names that are Spanish words (the rest are product names)."""
    names = {"Pestaña nueva": tr("Pestaña nueva", "New tab"), "Aula virtual": tr("Aula virtual", "Virtual classroom"),
             "Archivos": tr("Archivos", "Files")}
    return names.get(name, name)


def label(m):
    """What was on screen: the app, or the site for a browser window."""
    window_class = (m.get("c") or "").lower()
    title = m.get("w") or ""
    if window_class in BROWSERS or "chrome" in window_class or "firefox" in window_class:
        t = title
        for suffix in (" - Google Chrome", " — Mozilla Firefox", " - Mozilla Firefox", " - Chromium"):
            if t.endswith(suffix):
                t = t[:-len(suffix)]
        lowered = t.lower()
        if lowered.startswith("vigilante"):
            return tr("Vigilante (panel Mi día)", "Vigilante (My day panel)")
        for key, name in SITES:
            if key in lowered:
                return _translate_name(name)
        parts = [x.strip() for x in t.split(" - ") if x.strip()]
        return (parts[-1] if parts else tr("Navegador", "Browser"))[:40]
    if not window_class:
        return tr("Escritorio", "Desktop")
    if window_class.startswith("vigilante"):
        return tr("Vigilante (app, popups, evaluación)", "Vigilante (app, popups, quiz)")
    if window_class in APPS:
        return _translate_name(APPS[window_class])
    # Reverse-domain classes (md.obsidian.Obsidian, io.missioncenter.MissionCenter): keep the last part
    name = m.get("c").split(".")[-1]
    return name[:1].upper() + name[1:]


def screen_time(day_date):
    """From the raw samples of a day: minutes per app/site while in use, and idle minutes."""
    from . import activity_log
    if not activity_log.has_raw(day_date):
        return None
    step = 5
    per_label = {}
    active = 0
    idle = 0
    for m in activity_log.load_samples(day_date):
        watching = m.get("fs") and any(x in (m.get("w") or "").lower() for x in ("youtube", "netflix", "twitch"))
        if m.get("i", 0) >= IDLE_SECONDS and not watching:
            idle = idle + step
        else:
            active = active + step
            k = label(m)
            per_label[k] = per_label.get(k, 0) + step
    apps = sorted(({"name": k, "min": round(v / 60)} for k, v in per_label.items()), key=lambda x: -x["min"])
    return {"active": round(active / 60), "idle": round(idle / 60), "apps": [a for a in apps if a["min"] >= 1]}


def build_data(cfg):
    from . import activity_log
    today = datetime.date.today()
    # Today: refresh the activity log summary so the panel is up to date
    activity_log.summarize_day(today.isoformat(), cfg)
    days = []
    for i in range(HISTORY_DAYS - 1, -1, -1):
        f = (today - datetime.timedelta(days=i)).isoformat()
        r = _load_json(os.path.join(activity_log.DAYS_DIR, f + ".json"))
        days.append({"date": f, "totals": (r or {}).get("totals_min", {})})
    # Start at the first day with data, but show at least 7 days
    first = 0
    while first < len(days) - 7 and not days[first]["totals"]:
        first = first + 1
    days = days[first:]
    today_summary = _load_json(os.path.join(activity_log.DAYS_DIR, today.isoformat() + ".json")) or {}
    # Screen time per day: exact from raw samples (kept 7 days), else from the daily summary
    screen_days = []
    for d in days:
        t = screen_time(d["date"])
        if t is None:
            tot = d["totals"]
            t = {"active": sum(v for k, v in tot.items() if k != "absent"), "idle": tot.get("absent", 0),
                 "apps": []}
        screen_days.append({"date": d["date"], "active": t["active"], "idle": t["idle"],
                              "top": t["apps"][:3]})
    plan = _load_json(os.path.join(BASE, "daily_plan.json")) or {"days": {}, "debt_min": 0}
    today_plan = _load_json(os.path.expanduser("~/.local/state/vigilante/plan_today.json")) or {}

    # Claude's evaluations and when the next one is
    ecfg = cfg.get("periodic_evaluation", {})
    every = ecfg.get("every_days", 3)
    last_eval = _load_json(os.path.join(BASE, "evaluations", "last.json"))
    evaluations = []
    # evaluation files of the new folder and of the old one ("evaluaciones"), one per date
    eval_names = set()
    for folder in ("evaluations", "evaluaciones"):
        for path in glob.glob(os.path.join(BASE, folder, "20*.json")):
            eval_names.add(os.path.basename(path))
    for name in sorted(eval_names)[-6:]:
        e = _load_json(os.path.join(BASE, "evaluations", name))
        if e:
            evaluations.append({"date": e["date"], "grade": e["grade"], "honesty": e["honesty"],
                                 "floor": e["daily_floor_min"]})
    closed_days = sum(1 for d in plan["days"].values() if d.get("closed") and d.get("result") != "free")
    from .periodic_evaluation import due_time
    due = due_time(cfg, plan)
    if due is not None:
        day_date = due.date()
        next_note = tr("si la PC está apagada a esa hora, corre apenas la prendas",
                       "if the PC is off at that time, it runs as soon as you turn it on")
    elif last_eval:
        next_date = (datetime.date.fromisoformat(last_eval["date"]) + datetime.timedelta(days=every)).isoformat()
        day_date = datetime.date.fromisoformat(next_date)
        next_note = tr("cada %d días", "every %d days") % every
    else:
        missing = max(0, every - closed_days)
        day_date = today + datetime.timedelta(days=missing)
        next_note = tr("la primera: cuando haya %d días de plan cerrados",
                       "the first one: when %d plan days have been closed") % every
    weekday_name = [tr("lun", "Mon"), tr("mar", "Tue"), tr("mié", "Wed"), tr("jue", "Thu"), tr("vie", "Fri"),
                    tr("sáb", "Sat"), tr("dom", "Sun")][day_date.weekday()]
    next_text = "%s %s · %s" % (weekday_name, day_date.strftime("%d/%m"), ecfg.get("time", "21:00"))

    # Watcher sessions (last 10, without tests)
    sessions = []
    session_folders = []
    for base in cfgmod.sessions_dirs(cfg):
        session_folders = session_folders + glob.glob(os.path.join(base, "20*"))
    session_folders.sort(key=lambda p: os.path.basename(p))
    for folder in session_folders[-40:]:
        name = os.path.basename(folder)
        if "Prueba" in name:
            continue
        stats = _load_json(os.path.join(folder, "stats.json")) or {}
        quiz_result = _load_json(os.path.join(folder, "quiz_result.json")) or {}
        verdicts = stats.get("verdicts", {})
        total = sum(verdicts.values()) + stats.get("skips", 0)
        pct = round(100 * (verdicts.get("focused", 0) + stats.get("skips", 0)) / total) if total else None
        sessions.append({"date": name[:10], "time": name[11:13] + ":" + name[13:15],
                         "subject": name[16:].replace("-", " ")[:60], "focused": pct,
                         "grade": quiz_result.get("grade"), "plan": stats.get("plan_summary", ""),
                         "cheats": stats.get("cheats", 0),
                         "tokens": stats.get("tokens_in", 0) + stats.get("tokens_out", 0),
                         "report": "file://" + compat.find(folder, "report.md")})
    sessions = sessions[-10:]

    plan_days = []
    for d in days:
        p = plan["days"].get(d["date"])
        plan_days.append({"date": d["date"], "target": (p or {}).get("target"), "done": (p or {}).get("done"),
                          "result": (p or {}).get("result")})
    since = cfg.get("daily_plan", {}).get("since", "")
    while len(plan_days) > 7 and plan_days[0]["date"] < since:
        plan_days.pop(0)
    if today_plan.get("date") == today.isoformat():
        plan_days[-1].update({"target": today_plan.get("target"), "done": today_plan.get("done"),
                              "result": "in_progress"})

    return {
        "generated": datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
        "today": today.isoformat(),
        "plan_today": today_plan,
        "since": cfg.get("daily_plan", {}).get("since", ""),
        "debt": plan.get("debt_min", 0),
        "summary_today": today_summary,
        "screen_today": screen_time(today.isoformat()) or {"active": 0, "idle": 0, "apps": []},
        "screen_days": screen_days,
        "days": days,
        "plan_days": plan_days,
        "last_eval": last_eval,
        "evaluations": evaluations,
        "next_eval": next_text,
        "next_note": next_note,
        "sessions": sessions,
        "ui": _ui_texts(),   # visible texts of the template, in the configured language
    }


def _ui_texts():
    """Every visible text of the HTML template, in the configured language. The Spanish
    values are exactly the original texts of the panel."""
    ui = {
        "lang": tr("es", "en"),
        "title": tr("Vigilante · Mi día", "Vigilante · My day"),
        "h1": tr("👁 Mi día", "👁 My day"),
        "h_today_hourly": tr("Hoy, hora por hora", "Today, hour by hour"),
        "h_moments": tr("Ocio y tiempo muerto de hoy", "Today's leisure and dead time"),
        "h_apps": tr("Tiempo en pantalla hoy (por app y sitio)", "Screen time today (by app and site)"),
        "apps_sub": tr("Minutos en primer plano mientras usabas la PC. Sin adivinar categorías.", "Minutes in the foreground while you were using the PC. No guessing categories."),
        "h_pc": tr("La PC hoy", "The PC today"),
        "h_hist": tr("Días anteriores: PC en uso vs inactiva", "Previous days: PC in use vs idle"),
        "leg_in_use": tr("en uso", "in use"),
        "leg_idle": tr("inactiva (prendida sin tocar)", "idle (on but untouched)"),
        "view_table": tr("Ver como tabla", "View as table"),
        "h_plan": tr("Plan diario: estudio verificado vs objetivo", "Daily plan: verified study vs target"),
        "leg_verified": tr("verificado", "verified"),
        "leg_target": tr("objetivo", "target"),
        "h_eval": tr("Evaluación de Claude", "Claude's evaluation"),
        "h_sessions": tr("Sesiones del vigilante", "Watcher sessions"),
        "cat_study": tr("📚 estudio", "📚 study"),
        "cat_leisure": tr("📺 ocio", "📺 leisure"),
        "cat_music": tr("🎵 música", "🎵 music"),
        "cat_dead": tr("🌀 tiempo muerto", "🌀 dead time"),
        "cat_other": tr("💻 otro", "💻 other"),
        "cat_absent": tr("💤 ausente", "💤 away"),
        "updated": tr("Actualizado %s · todo se calcula en tu PC", "Updated %s · everything is computed on your PC"),
        "plan_today": tr("Plan de hoy", "Today's plan"),
        "free": tr("Libre", "Free"),
        "plan_starts": tr("el plan arranca el", "the plan starts on"),
        "no_target": tr("sin objetivo para este día", "no target for this day"),
        "done": tr("✔ cumplido", "✔ done"),
        "on_track": tr("● al día", "● on track"),
        "behind": tr("▲ atrasado", "▲ behind"),
        "tick_tip": tr("la rayita es lo que deberías llevar a esta hora", "the tick is where you should be at this time"),
        "expected": tr("a esta hora deberías llevar ~", "at this time you should have ~"),
        "limit": tr("límite", "limit"),
        "debt_streak": tr("Deuda y racha", "Debt and streak"),
        "debt_note": tr("deuda incluida hoy · racha ", "debt included today · streak "),
        "day": tr("día", "day"),
        "days": tr("días", "days"),
        "screen_today": tr("Pantalla hoy", "Screen today"),
        "in_use": tr("en uso", "in use"),
        "idle": tr("inactiva", "idle"),
        "most_used": tr("más usado:", "most used:"),
        "next_eval": tr("Próxima evaluación de Claude", "Claude's next evaluation"),
        "last_eval": tr("última: ", "last: "),
        "floor": tr("piso", "floor"),
        "min_per_day": tr("min/día", "min/day"),
        "no_data_today": tr("Todavía no hay datos de hoy.", "There is no data for today yet."),
        "hover_hint": tr("Pasá el mouse por cada bloque para ver qué estabas haciendo.", "Hover over each block to see what you were doing."),
        "nothing_5": tr("Nada de 5 minutos o más. Bien.", "Nothing of 5 minutes or more. Good."),
        "before": tr("antes:", "before:"),
        "app_detail": tr("(detalle por app: solo los últimos 7 días)", "(per-app detail: only the last 7 days)"),
        "weekdays": [tr("dom", "Sun"), tr("lun", "Mon"), tr("mar", "Tue"), tr("mié", "Wed"), tr("jue", "Thu"), tr("vie", "Fri"), tr("sáb", "Sat")],
        "t_day": tr("Día", "Day"),
        "t_in_use": tr("En uso", "In use"),
        "t_idle": tr("Inactiva", "Idle"),
        "t_on": tr("Encendida", "On"),
        "t_most": tr("Lo más usado", "Most used"),
        "on_screen_today": tr("en pantalla hoy", "on screen today"),
        "pc_on": tr("Encendida (con la bitácora corriendo)", "On (with the activity log running)"),
        "pc_note": tr("Inactiva = prendida sin teclado ni mouse por más de 2 min (un video a pantalla completa cuenta como en uso).\n  Las horas con la PC apagada o suspendida no cuentan.", "Idle = on with no keyboard or mouse for more than 2 min (a fullscreen video counts as in use).\n  Hours with the PC off or suspended do not count."),
        "verified_of": tr("verificado ", "verified "),
        "of": tr("de", "of"),
        "next": tr("Próxima:", "Next:"),
        "eval_explain": tr("Mira tu estudio verificado y lo que cambiaste en SP y en la config, y fija un piso que no podés bajar.", "It looks at your verified study and what you changed in SP and in the config, and sets a floor you cannot lower."),
        "honesty": tr("honestidad: ", "honesty: "),
        "min_per_workday": tr("min por día hábil", "min per working day"),
        "cheats_found": tr("Trampas detectadas", "Cheats detected"),
        "no_eval": tr("Todavía no hubo ninguna evaluación.", "There has been no evaluation yet."),
        "t_date": tr("Fecha", "Date"),
        "t_grade": tr("Nota", "Grade"),
        "t_honesty": tr("Honestidad", "Honesty"),
        "t_floor": tr("Piso", "Floor"),
        "no_sessions": tr("Todavía no hay sesiones.", "There are no sessions yet."),
        "t_time": tr("Hora", "Time"),
        "t_subject": tr("Materia / tarea", "Subject / task"),
        "t_focused": tr("Concentrado", "Focused"),
        "t_cheats": tr("Trampas", "Cheats"),
        "t_plan": tr("Plan", "Plan"),
        "report_link": tr("reporte", "report"),
    }
    # Persisted values (English) shown as words
    ui["cat_names"] = {"study": tr("estudio", "study"), "leisure": tr("ocio", "leisure"), "music": tr("música", "music"),
                       "dead": tr("tiempo muerto", "dead time"), "other": tr("otro", "other"),
                       "absent": tr("ausente", "away")}
    ui["honesty_values"] = {"good": tr("bien", "good"), "doubtful": tr("dudosa", "doubtful"), "cheat": tr("trampa", "cheating")}
    # Day results of the daily plan, shown as the words they always had
    ui["result_names"] = {"met": tr("cumplido", "met"), "partial": tr("parcial", "partial"),
                          "not_met": tr("no cumplido", "not met"), "free": tr("libre", "free"),
                          "in_progress": tr("en curso", "in progress")}
    return ui


TEMPLATE = r"""<!doctype html>
<html lang="__U_lang__"><head><meta charset="utf-8">
<title>__U_title__</title>
<style>
.viz-root{color-scheme:dark;--surface-0:#111110;--surface-1:#1a1a19;--surface-2:#242422;--line:#3a3a37;
 --text-primary:#f0efec;--text-secondary:#c3c2b7;--text-muted:#8f8e86;
 --s-study:#3987e5;--s-leisure:#d95926;--s-music:#199e70;--s-dead:#c98500;--s-other:#d55181;--s-absent:#5a5953;
 --good:#0ca30c;--warn:#c98500;--bad:#e66767}
@media (prefers-color-scheme: light){:root:where(:not([data-theme="dark"])) .viz-root{color-scheme:light;
 --surface-0:#f4f3ef;--surface-1:#fcfcfb;--surface-2:#efeee9;--line:#d6d5cf;
 --text-primary:#0b0b0b;--text-secondary:#52514e;--text-muted:#7d7c77;
 --s-study:#2a78d6;--s-leisure:#eb6834;--s-music:#1baf7a;--s-dead:#eda100;--s-other:#e87ba4;--s-absent:#b9b8b2;
 --good:#008300;--warn:#b37a00;--bad:#c93837}}
*{box-sizing:border-box}
body{margin:0;font:15px/1.45 "Noto Sans",system-ui,sans-serif;background:#111110}
@media (prefers-color-scheme: light){body{background:#f4f3ef}}
.viz-root{max-width:1180px;margin:0 auto;padding:28px 24px 60px;color:var(--text-primary);background:var(--surface-0)}
td,th{white-space:nowrap}td.wrap{white-space:normal}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:0 0 12px;font-weight:650}
.sub{color:var(--text-muted);font-size:13px}
.grid{display:grid;gap:16px}.g4{grid-template-columns:repeat(4,1fr)}.g2{grid-template-columns:1.4fr 1fr}
@media (max-width:900px){.g4{grid-template-columns:repeat(2,1fr)}.g2{grid-template-columns:1fr}}
.card{background:var(--surface-1);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
.tile .lbl{color:var(--text-secondary);font-size:13px}.tile .big{font-size:30px;font-weight:700;margin-top:2px}
.tile .note{color:var(--text-muted);font-size:12.5px;margin-top:2px}
.bar{height:12px;background:var(--surface-2);border-radius:6px;position:relative;margin-top:10px;overflow:visible}
.bar>i{position:absolute;left:0;top:0;bottom:0;border-radius:6px;background:var(--s-study)}
.bar>b{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--text-secondary)}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:var(--text-secondary);margin:4px 0 10px}
.legend span{display:inline-flex;align-items:center;gap:6px}.sw{width:11px;height:11px;border-radius:3px;display:inline-block}
svg text{fill:var(--text-muted);font-size:11.5px}
.tip{position:fixed;pointer-events:none;background:var(--surface-2);border:1px solid var(--line);color:var(--text-primary);
 padding:7px 10px;border-radius:8px;font-size:13px;box-shadow:0 4px 18px #0006;display:none;max-width:340px;z-index:9}
table{width:100%;border-collapse:collapse;font-size:13.5px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line)}
th{color:var(--text-secondary);font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums}
a{color:var(--s-study)}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;border:1px solid var(--line)}
.ok{color:var(--good)}.warn{color:var(--warn)}.bad{color:var(--bad)}
.mom{display:flex;gap:10px;padding:7px 0;border-bottom:1px solid var(--line);font-size:13.5px}.mom:last-child{border:0}
.mom .h{color:var(--text-muted);min-width:44px}
details summary{cursor:pointer;color:var(--text-secondary);font-size:13px;margin-top:8px}
</style></head>
<body><div class="viz-root">
<h1>__U_h1__</h1><div class="sub" id="gen"></div>
<div class="grid g4" style="margin-top:18px" id="tiles"></div>
<div class="grid g2" style="margin-top:16px">
 <div class="card"><h2>__U_h_today_hourly__</h2><div class="legend" id="leg1"></div><div id="timeline"></div>
  <div class="sub" id="tl-note" style="margin-top:6px"></div></div>
 <div class="card"><h2>__U_h_moments__</h2><div id="moments"></div></div>
</div>
<div class="grid g2" style="margin-top:16px">
 <div class="card"><h2>__U_h_apps__</h2>
  <div class="sub" style="margin-bottom:10px">__U_apps_sub__</div>
  <div id="apps"></div></div>
 <div class="card"><h2>__U_h_pc__</h2><div id="pc"></div></div>
</div>
<div class="card" style="margin-top:16px"><h2>__U_h_hist__</h2>
 <div class="legend"><span><i class="sw" style="background:var(--s-study)"></i>__U_leg_in_use__</span>
 <span><i class="sw" style="background:var(--s-absent)"></i>__U_leg_idle__</span></div><div id="hist"></div>
 <details><summary>__U_view_table__</summary><div id="hist-table"></div></details></div>
<div class="grid g2" style="margin-top:16px">
 <div class="card"><h2>__U_h_plan__</h2>
  <div class="legend"><span><i class="sw" style="background:var(--s-study)"></i>__U_leg_verified__</span>
  <span><i class="sw" style="background:var(--text-secondary);width:14px;height:3px;border-radius:1px"></i>__U_leg_target__</span></div>
  <div id="plan"></div></div>
 <div class="card"><h2>__U_h_eval__</h2><div id="eval"></div></div>
</div>
<div class="card" style="margin-top:16px"><h2>__U_h_sessions__</h2><div id="sessions"></div></div>
</div>
<div class="tip" id="tip"></div>
<script>
const D = __DATOS__;
const U = D.ui;
const CATS = [["study",U.cat_study],["leisure",U.cat_leisure],["music",U.cat_music],["dead",U.cat_dead],["other",U.cat_other]];
const tip = document.getElementById("tip");
function showTip(e, html){tip.innerHTML=html;tip.style.display="block";tip.style.left=Math.min(e.clientX+14,innerWidth-360)+"px";tip.style.top=(e.clientY+14)+"px";}
function hideTip(){tip.style.display="none";}
function el(tag, attrs, parent){const n=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const k in attrs)n.setAttribute(k,attrs[k]);if(parent)parent.appendChild(n);return n;}
function fmt(m){if(m==null)return "—";const h=Math.floor(m/60),r=m%60;return h?(h+" h "+(r?r+" min":"")):(m+" min");}
function legend(id, withAusente){const L=document.getElementById(id);for(const [k,n] of CATS)L.innerHTML+=`<span><i class="sw" style="background:var(--s-${k})"></i>${n}</span>`;
 if(withAusente)L.innerHTML+=`<span><i class="sw" style="background:var(--s-absent)"></i>${U.cat_absent}</span>`;}
document.getElementById("gen").textContent = U.updated.replace("%s", D.generated);

// ---------- tiles
(function(){
 const p=D.plan_today||{}, t=document.getElementById("tiles"), T=(D.summary_today||{}).totals_min||{};
 let plan;
 if(D.today < D.since){plan=`<div class="lbl">${U.plan_today}</div><div class="big">${U.free}</div><div class="note">${U.plan_starts} ${D.since}</div>`;}
 else if(!p.target){plan=`<div class="lbl">${U.plan_today}</div><div class="big">${U.free}</div><div class="note">${U.no_target}</div>`;}
 else{const pct=Math.min(100,100*p.done/p.target), esp=Math.min(100,100*(p.expected||0)/p.target);
  const est=p.done>=p.target?'<span class="ok">'+U.done+'</span>':(p.done>=(p.expected||0)?'<span class="warn">'+U.on_track+'</span>':'<span class="bad">'+U.behind+'</span>');
  plan=`<div class="lbl">${U.plan_today} · ${est}</div><div class="big">${p.done} / ${p.target} min</div>
  <div class="bar" title="${U.tick_tip}"><i style="width:${pct}%"></i><b style="left:${esp}%"></b></div>
  <div class="note">${U.expected}${p.expected} · ${U.limit} ${p.limit}</div>`;}
 t.innerHTML += `<div class="card tile">${plan}</div>`;
 t.innerHTML += `<div class="card tile"><div class="lbl">${U.debt_streak}</div><div class="big">${p.debt||0} min</div><div class="note">${U.debt_note}${p.streak||0} ${(p.streak||0)==1?U.day:U.days} 🔥</div></div>`;
 const P=D.screen_today||{}, top=(P.apps||[])[0];
 t.innerHTML += `<div class="card tile"><div class="lbl">${U.screen_today}</div><div class="big">${fmt(P.active||0)}</div><div class="note">${U.in_use} · ${U.idle} ${fmt(P.idle||0)}${top?(" · "+U.most_used+" "+top.name):""}</div></div>`;
 const u=D.last_eval;
 t.innerHTML += `<div class="card tile"><div class="lbl">${U.next_eval}</div><div class="big" style="font-size:24px">${D.next_eval}</div>
  <div class="note">${u?(U.last_eval+u.grade+"/10 · "+U.floor+" "+u.daily_floor_min+" "+U.min_per_day):D.next_note}</div></div>`;
})();

// ---------- timeline of today
(function(){
 legend("leg1", true);
 let B=((D.summary_today||{}).blocks||[]).slice(), box=document.getElementById("timeline");
 // PC left on overnight: drop the "away" blocks at the start and the end of the day
 // also a long away block (90+ min) with almost no activity before it (a tiny block right after midnight)
 let activo=0;
 for(let i=0;i<B.length;i++){ if(B[i].cat==="absent"&&B[i].min>=90&&activo<20){B=B.slice(i+1);activo=0;i=-1;continue;}
   if(B[i].cat!=="absent")activo+=B[i].min; if(activo>=20)break; }
 while(B.length&&B[0].cat==="absent")B.shift(); while(B.length&&B[B.length-1].cat==="absent")B.pop();
 if(!B.length){box.innerHTML='<div class="sub">'+U.no_data_today+'</div>';return;}
 const toMin=s=>{const [h,m]=s.split(":").map(Number);return h*60+m;};
 let ini=Math.floor(toMin(B[0].start)/60)*60, fin=Math.ceil((toMin(B[B.length-1].end)+1)/60)*60; if(fin-ini<120)fin=ini+120;
 const W=640,H=86,pad=8, x=m=>pad+(m-ini)/(fin-ini)*(W-2*pad);
 const s=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%"},box);
 for(let h=ini;h<=fin;h+=60){el("line",{x1:x(h),x2:x(h),y1:8,y2:58,stroke:"var(--line)","stroke-width":1},s);
  const tx=el("text",{x:x(h),y:76,"text-anchor":"middle"},s);tx.textContent=String(h/60).padStart(2,"0")+"h";}
 for(const b of B){const a=x(toMin(b.start)), w=Math.max(2,x(toMin(b.end)+1)-a-2);
  const r=el("rect",{x:a,y:14,width:w,height:38,rx:4,fill:`var(--s-${b.cat})`},s);
  r.addEventListener("mousemove",e=>showTip(e,`<b>${b.start}–${b.end}</b> · ${U.cat_names[b.cat]||b.cat} · ${b.min} min<br><span class="sub">${(b.main||[]).slice(0,2).join("<br>")}</span>`));
  r.addEventListener("mouseleave",hideTip);}
 document.getElementById("tl-note").textContent=U.hover_hint;
})();

// ---------- leisure / dead-time moments
(function(){
 const M=(D.summary_today||{}).moments||[], box=document.getElementById("moments");
 if(!M.length){box.innerHTML='<div class="sub">'+U.nothing_5+'</div>';return;}
 for(const m of M){box.innerHTML+=`<div class="mom"><span class="h">${m.time}</span><span><i class="sw" style="background:var(--s-${m.cat})"></i></span>
  <span><b>${U.cat_names[m.cat]||m.cat} · ${m.min} min</b><br><span class="sub">${(m.what||[]).map(x=>x.slice(0,60)).join(" / ")}<br>${U.before} ${m.before||"—"}</span></span></div>`;}
})();

// ---------- days: in use vs idle (top apps in the tooltip)
(function(){
 const box=document.getElementById("hist"), days=D.screen_days;
 const tot=days.map(d=>d.active+d.idle); const maxV=Math.max(60,...tot);
 const step=60*Math.ceil(maxV/60/4); const top=step*Math.ceil(maxV/step);
 const W=1100,H=250,L=44,R=8,T=10,Bm=34, cw=(W-L-R)/days.length, bw=Math.min(46,cw*0.62);
 const y=v=>T+(H-T-Bm)*(1-v/top), s=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%"},box);
 for(let v=0;v<=top;v+=step){el("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),stroke:"var(--line)","stroke-width":v?1:1.5,"stroke-dasharray":v?"2 4":""},s);
  const t=el("text",{x:L-6,y:y(v)+4,"text-anchor":"end"},s);t.textContent=v?(v/60)+"h":"0";}
 days.forEach((d,i)=>{const cx=L+cw*i+cw/2;
  const apps=(d.top||[]).map(a=>a.name+" "+fmt(a.min)).join("<br>")||"<span class='sub'>"+U.app_detail+"</span>";
  const tipTxt=`<b>${d.date}</b><br>${U.in_use} ${fmt(d.active)} · ${U.idle} ${fmt(d.idle)}<br>${apps}`;
  const segs=[["active","var(--s-study)"],["idle","var(--s-absent)"]]; let acc=0;
  segs.forEach(([k,c])=>{const v=d[k]; if(!v)return; const y1=y(acc+v), y0=y(acc);
   const r=el("rect",{x:cx-bw/2,y:y1,width:bw,height:Math.max(1,y0-y1-2),rx:(acc+v===tot[i])?4:0,fill:c},s);
   r.addEventListener("mousemove",e=>showTip(e,tipTxt)); r.addEventListener("mouseleave",hideTip); acc+=v;});
  const lab=el("text",{x:cx,y:H-14,"text-anchor":"middle"},s); const f=new Date(d.date+"T12:00");
  lab.textContent=U.weekdays[f.getDay()]+" "+d.date.slice(8);
  if(d.date===D.today)lab.setAttribute("style","fill:var(--text-primary);font-weight:700");});
 let t=`<table><tr><th>${U.t_day}</th><th>${U.t_in_use}</th><th>${U.t_idle}</th><th>${U.t_on}</th><th>${U.t_most}</th></tr>`;
 days.forEach((d,i)=>{t+=`<tr><td>${d.date}</td><td class="n">${fmt(d.active)}</td><td class="n">${fmt(d.idle)}</td><td class="n">${fmt(tot[i])}</td><td class="wrap">${(d.top||[]).map(a=>a.name).join(", ")}</td></tr>`;});
 document.getElementById("hist-table").innerHTML=t+"</table>";
})();

// ---------- today's screen time per app/site (one series: horizontal bars, labeled)
(function(){
 const P=D.screen_today||{}, A=(P.apps||[]).slice(0,14), box=document.getElementById("apps");
 if(!A.length){box.innerHTML='<div class="sub">'+U.no_data_today+'</div>';return;}
 const maxV=Math.max(...A.map(a=>a.min)); const rowH=26, W=640, L=170, R=70, H=A.length*rowH+6;
 const s=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%"},box);
 A.forEach((a,i)=>{const yy=i*rowH+4, w=Math.max(3,(W-L-R)*a.min/maxV);
  const n=el("text",{x:L-10,y:yy+15,"text-anchor":"end"},s); n.textContent=a.name.length>24?a.name.slice(0,23)+"…":a.name;
  n.setAttribute("style","fill:var(--text-secondary);font-size:12.5px");
  const r=el("rect",{x:L,y:yy+3,width:w,height:rowH-10,rx:4,fill:"var(--s-study)"},s);
  r.addEventListener("mousemove",e=>showTip(e,`<b>${a.name}</b><br>${fmt(a.min)} ${U.on_screen_today}`)); r.addEventListener("mouseleave",hideTip);
  const v=el("text",{x:L+w+8,y:yy+15},s); v.textContent=fmt(a.min); v.setAttribute("style","fill:var(--text-primary);font-size:12.5px");});
})();

// ---------- the PC today: on / in use / idle
(function(){
 const P=D.screen_today||{}, box=document.getElementById("pc"), on=(P.active||0)+(P.idle||0);
 const pu=on?Math.round(100*(P.active||0)/on):0;
 box.innerHTML=`<div class="tile"><div class="lbl">${U.pc_on}</div><div class="big">${fmt(on)}</div></div>
  <div class="bar" style="height:16px;margin:12px 0 8px"><i style="width:${pu}%"></i></div>
  <div class="legend"><span><i class="sw" style="background:var(--s-study)"></i>${U.in_use} ${fmt(P.active||0)} (${pu}%)</span>
  <span><i class="sw" style="background:var(--s-absent)"></i>${U.idle} ${fmt(P.idle||0)}</span></div>
  <div class="sub">${U.pc_note}</div>`;
 document.querySelector("#pc .bar").style.background="var(--s-absent)";
})();

// ---------- plan: verified vs target
(function(){
 const P=D.plan_days, box=document.getElementById("plan");
 const maxV=Math.max(60,...P.map(p=>Math.max(p.target||0,p.done||0))); const top=60*Math.ceil(maxV/60);
 const W=640,H=220,L=40,R=8,T=10,Bm=30, cw=(W-L-R)/P.length, bw=Math.min(28,cw*0.55);
 const y=v=>T+(H-T-Bm)*(1-v/top), s=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%"},box);
 for(let v=0;v<=top;v+=60){el("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),stroke:"var(--line)","stroke-dasharray":v?"2 4":""},s);
  const t=el("text",{x:L-6,y:y(v)+4,"text-anchor":"end"},s);t.textContent=v/60+"h";}
 P.forEach((p,i)=>{const cx=L+cw*i+cw/2;
  if(p.done){const r=el("rect",{x:cx-bw/2,y:y(p.done),width:bw,height:Math.max(1,y(0)-y(p.done)),rx:4,fill:"var(--s-study)"},s);
   r.addEventListener("mousemove",e=>showTip(e,`<b>${p.date}</b><br>${U.verified_of} ${fmt(p.done)} ${U.of} ${fmt(p.target)}<br>${U.result_names[p.result]||p.result||""}`));r.addEventListener("mouseleave",hideTip);}
  if(p.target){el("line",{x1:cx-bw/2-4,x2:cx+bw/2+4,y1:y(p.target),y2:y(p.target),stroke:"var(--text-secondary)","stroke-width":2.5,"stroke-linecap":"round"},s);}
  if(i%2===P.length%2||P.length<8){const lab=el("text",{x:cx,y:H-10,"text-anchor":"middle"},s);lab.textContent=p.date.slice(8)+"/"+p.date.slice(5,7);}});
})();

// ---------- Claude's evaluation
(function(){
 const u=D.last_eval, box=document.getElementById("eval");
 let h=`<div class="sub">${U.next} <b style="color:var(--text-primary)">${D.next_eval}</b>. ${U.eval_explain}</div>`;
 if(u){const cls=u.honesty==="good"?"ok":(u.honesty==="cheat"?"bad":"warn");
  h+=`<div style="margin-top:12px;font-size:28px;font-weight:700">${u.grade}/10 <span class="pill ${cls}">${U.honesty} ${U.honesty_values[u.honesty]||u.honesty}</span></div>
  <div class="sub">${u.date} · ${u.model} · ${U.floor} ${u.daily_floor_min} ${U.min_per_workday}</div><p>${u.message}</p>`;
  if((u.cheats||[]).length)h+=`<details open><summary>${U.cheats_found} (${u.cheats.length})</summary>`+u.cheats.map(t=>`<div class="mom"><span>⚠</span><span><b>${t.what}</b><br><span class="sub">${t.evidence}</span></span></div>`).join("")+`</details>`;}
 else h+=`<p class="sub">${U.no_eval}</p>`;
 if((D.evaluations||[]).length>1)h+=`<table style="margin-top:10px"><tr><th>${U.t_date}</th><th>${U.t_grade}</th><th>${U.t_honesty}</th><th>${U.t_floor}</th></tr>`+D.evaluations.map(e=>`<tr><td>${e.date}</td><td class="n">${e.grade}</td><td>${U.honesty_values[e.honesty]||e.honesty}</td><td class="n">${e.floor}</td></tr>`).join("")+`</table>`;
 box.innerHTML=h;
})();

// ---------- sessions
(function(){
 const S=D.sessions, box=document.getElementById("sessions");
 if(!S.length){box.innerHTML='<div class="sub">'+U.no_sessions+'</div>';return;}
 let t=`<table><tr><th>${U.t_date}</th><th>${U.t_time}</th><th>${U.t_subject}</th><th>${U.t_focused}</th><th>${U.t_grade}</th><th>${U.t_cheats}</th><th>${U.t_plan}</th><th></th></tr>`;
 for(const s of S.slice().reverse()){const c=s.focused==null?"—":s.focused+"%";
  const cls=s.focused==null?"":(s.focused>=80?"ok":(s.focused>=50?"warn":"bad"));
  t+=`<tr><td>${s.date}</td><td>${s.time}</td><td class="wrap">${s.subject}</td><td class="n ${cls}">${c}</td><td class="n">${s.grade??"—"}</td><td class="n">${s.cheats||0}</td><td class="sub wrap">${s.plan||""}</td><td><a href="${s.report}">${U.report_link}</a></td></tr>`;}
 box.innerHTML=t+"</table>";
})();
</script></body></html>"""


def generate(cfg=None):
    if cfg is None:
        cfg = cfgmod.load()
    d = build_data(cfg)
    page = TEMPLATE.replace("__DATOS__", json.dumps(d, ensure_ascii=False).replace("</", "<\\/"))
    # Static texts of the template (the JS ones come inside the data, as D.ui)
    for key, text in d["ui"].items():
        if isinstance(text, str):
            page = page.replace("__U_%s__" % key, html.escape(text, quote=False))
    os.makedirs(BASE, exist_ok=True)
    with open(OUTPUT_FILE, "w") as f:
        f.write(page)
    return OUTPUT_FILE


if __name__ == "__main__":
    path = generate()
    print(path)
    if "--open" in sys.argv or "--abrir" in sys.argv:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
