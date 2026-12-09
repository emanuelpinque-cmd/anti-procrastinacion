# anti-procrastinacion

> 🇦🇷 [Leer en español: README.es.md](README.es.md)

**An anti-procrastination watchdog where Claude is the one watching you.** While you attend a virtual class or
run a study session, it looks at your screen and your webcam through `claude -p` (it uses your Claude
subscription, not an API key) and judges what it sees *with context*: a YouTube video about the topic is fine, a
phone in your hand behind an open PDF is not. When you slip, it escalates (popup, close the tab, kill the app); when
you stay focused, it trusts you more and looks less often. Around that core there are a local object detector, a
Pomodoro/flow study planner, an all-day activity log, a daily study target with debt, a periodic evaluation by
Claude and a root-level guardian, so that avoiding the watchdog is harder than just studying.

It runs on Arch Linux + Hyprland (Wayland), is written in Python, and everything stays on your machine except the
calls to Claude.

> Status (2026-11-30): virtual-class and study watchdog, local detector with self-learning, Super Productivity
> integration, desktop app, all-day activity log, daily plan with debt, periodic Claude evaluation and root
> guardian. **Pending:** system-level site blocking (phase 5) and Telegram reports (phase 7).

## Table of contents

- [Features](#features)
- [Layered defense (Swiss cheese model)](#layered-defense-swiss-cheese-model)
- [How a review works](#how-a-review-works)
- [Virtual-class mode](#virtual-class-mode)
- [Study sessions](#study-sessions)
- [Local checks and the phone/person detector](#local-checks-and-the-phoneperson-detector)
- [Claude reviews](#claude-reviews)
- [Trust, grace and progressive punishments](#trust-grace-and-progressive-punishments)
- [Class captures, synthesis and final quiz](#class-captures-synthesis-and-final-quiz)
- [End-of-session audit](#end-of-session-audit)
- [Activity log and "My day" dashboard](#activity-log-and-my-day-dashboard)
- [Daily plan with debt](#daily-plan-with-debt)
- [Periodic evaluation by Claude](#periodic-evaluation-by-claude)
- [Root guardian and the commitment idea](#root-guardian-and-the-commitment-idea)
- [Desktop app](#desktop-app)
- [Super Productivity integration](#super-productivity-integration)
- [Saving tokens](#saving-tokens)
- [Privacy](#privacy)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Usage (CLI)](#usage-cli)
- [Project layout](#project-layout)
- [Where the data lives](#where-the-data-lives)
- [Roadmap](#roadmap)

## Features

| Area | What you get |
|---|---|
| **Watching** | Claude (Haiku first, Sonnet to confirm) reviews screen + webcam and returns a structured verdict |
| **Local level 0** | Free checks every 3 s: window blacklist, covered or frozen camera, YOLOX phone/person detector |
| **Virtual classes** | Weekly schedule or "start now"; slide captures, running synthesis of the topic, final quiz |
| **Study sessions** | Pomodoro or flow plans, breaks measured on the wall clock, "get back" reminders, mini quiz |
| **Super Productivity** | Plugin that reports the running task and takes commands (create tasks, move tracked time...) |
| **Trust system** | Every miss lowers trust and brings reviews closer; focus raises it; 40 s of grace after a punishment |
| **Progressive punishments** | Popup, then close the tab, then kill the app (Sonnet confirms strong ones) |
| **Self-learning filter** | The "phone in use" filter retrains itself from Claude's answers |
| **Audit** | After every session a big model re-checks the timeline, fixes wrong labels and tunes parameters |
| **Activity log** | All-day, local, ~0.1% CPU: study / leisure / music / dead time / other / away |
| **"My day"** | Visual dashboard: plan, debt, streak, timeline, history, sessions |
| **Daily plan** | Verified study minutes per day; popups that open the app when you are behind; debt with interest |
| **Periodic evaluation** | Every 3 days Claude judges you on its own criteria, catches cheating and sets a minimum floor |
| **Root guardian** | System service that revives the activity log and records every tampering attempt |
| **Desktop app** | Tk app: virtual class, study and plan tabs |
| **Bilingual** | `[general] language = "en" \| "es"` for popups, app, reports and Claude prompts |

## Layered defense (Swiss cheese model)

No defense is perfect: each one is a **slice of Swiss cheese, with holes**. The idea is to stack them so that
whatever slips through the hole of one slice hits the next. They go from the fastest and smallest (seconds,
inside a session) to the slowest and biggest (days), which are the ones that **force you to sit down and open
the app** even if you don't want to.

```mermaid
flowchart TD
    D["😴 You feel like procrastinating"] --> R1
    R1["🧀 1 · Local level 0<br/>seconds · free"] -->|slips through| R2
    R2["🧀 2 · Claude review<br/>minutes · Haiku → Sonnet"] -->|slips through| R3
    R3["🧀 3 · Progressive punishment + trust<br/>inside the session"] -->|slips through| R4
    R4["🧀 4 · The session<br/>plan, breaks, quiz, audit"] -->|you never opened a session| R5
    R5["🧀 5 · The day<br/>activity log + daily plan + popups"] -->|you didn't deliver| R6
    R6["🧀 6 · The days<br/>debt + Claude evaluation"] -->|you try to switch it off| R7
    R7["🧀 7 · The system<br/>root guardian + commitment with Claude"]
```

| # | Slice | Time scale | What it catches | Its hole (covered by the next one) |
|---|---|---|---|---|
| 1 | **Local level 0**: window blacklist, phone and person detector (YOLOX), covered or frozen camera, triggers | seconds | Instagram, WhatsApp or Steam instantly; phone in hand; empty chair; covered camera | It has no context: an on-topic YouTube video, a phone lying untouched |
| 2 | **Claude review**: Haiku looks at screen + camera (and the phone evidence photo); Sonnet confirms doubts and strong punishments | minutes | Context-dependent distractions ("it's a GTA Short, not your assignment"), the facade (assignment open, phone in hand) | It only sees moments; there are gaps between reviews |
| 3 | **Progressive punishment + trust**: popup → close tab → kill app; each miss lowers trust and shortens the review interval; 40 s of grace | inside the session | Repeat offenses: the more you slip, the more often you are looked at | Only works while a session is open |
| 4 | **The session**: Pomodoro/flow plan synced with Super Productivity, capped breaks ("GET BACK"), final quiz, time split, audit | the session | Quitting early, stretching breaks, "studying" without learning (the quiz shows it) | If you never open a session, it doesn't exist |
| 5 | **The day**: the activity log records the whole day (leisure, dead time, away); the daily plan demands X **verified** minutes and, if you are behind, chases you with popups that **open the app** | the day | Not sitting down to study; procrastinating outside sessions (YouTube, hopping between windows) | A bad day can be "let go" |
| 6 | **The days**: what is missing comes back as **debt +25%** (also as a task in Super Productivity); every 3 days **Claude evaluates on its own criteria**, detects tricks in Super Productivity and in the config, and sets a **floor** you can't lower | days | Letting days slide, padding Super Productivity with tiny tasks, lowering targets, deleting the debt | You could try to shut the whole system down |
| 7 | **The system**: the **guardian (root)** relaunches the activity log if you stop it and records every attempt as a CHEAT; the commitment rule makes Claude refuse to disable it; audits and evaluations read the logs | always | Stopping or disabling services, editing the config to loosen it | With sudo and willpower anything can be broken: that is why everything leaves a trace |

### How consequences escalate

```
seconds   popup "I'M WATCHING YOU"  →  the tab is closed  →  the app is killed (Sonnet confirms)
minutes   trust drops  →  you get reviewed more often  →  trust recovers if you focus
session   "GET BACK" when a break runs over  →  harsher every 2 min  →  session "abandoned" (shown in the report)
day       popup "STUDY" (opens the app)  →  more frequent and harsher near the deadline  →  "YOU WON'T MAKE IT"
days      debt +25% for tomorrow (and a task in SP)  →  streak lost  →  Claude's evaluation raises the floor
system    switch something off  →  the guardian relaunches it  →  CHEAT in the log  →  the evaluation sees it
```

Rewards go the other way: focusing raises trust (fewer reviews), and meeting the plan adds to your **streak**
and leaves the rest of the day free, **guilt-free**.

## How a review works

| Level | Who | When | What it does |
|---|---|---|---|
| 0 | Local (free) | every 3 s | Visible windows against the lists, camera pixels (covered / frozen / change), triggers |
| 1 | Haiku | triggered or periodic (7–12 min at full trust, 30–60 s at zero trust) | Looks at screen + camera and returns a JSON verdict |
| 2 | Sonnet | if Haiku doubts, has low confidence, sees a cheat, or a strong punishment is near | Has the last word |
| 3 | Sonnet | every 15 min and at the end | Summarizes the topic, builds the quiz and grades it |

**Triggers.** A new window or tab that is not on the allow list, or a big change in the camera (for example,
picking up the phone), brings the review forward. The local detectors never judge: they only raise a flag, and
Claude always decides.

## Virtual-class mode

Meant for lessons on Google Meet (or similar) in the browser.

- **Source:** a weekly schedule in `[[lessons]]` of `config.toml` (day, start, end, subject, description and an
  optional per-class quiz model), or "start now" from the app / CLI (`--lesson "Subject A" --minutes 120`).
- **While it runs:** level-0 checks every 3 s, Claude reviews, the camera is opened and closed every 10 s so
  Meet can use it too, slide captures every 3 min, a running summary of the topic every 15 min.
- **Meet is protected:** Chrome is never killed (Meet lives there) and the title is read again right before
  `Ctrl+W`; if it is Meet or something on the allow list, nothing is closed.
- **At the end:** a quiz about what was actually said in class, a Markdown report and, if enabled, the audit.
- If a Super Productivity task is running during a class, it is added as extra context.

## Study sessions

Study sessions are driven by [Super Productivity](https://super-productivity.com/) (SP) tasks or started from the
app. The watchdog starts when you press play on a task tagged `estudio` ("study"; subtasks inherit the tag from
their parent) **or** when you start SP's focus mode with any task. The task becomes the "subject" (title, notes,
project and subtasks), so Claude can judge whether what you look at has to do with what you said you would do.

### Study plan

When a study session starts you choose how much you will study: **1, 2 or 4 pomodoros** (25 min focus + 5 min
break, a long 15 min break every 4), **flow of 20, 45 or 90 min**, or another value. If the session doesn't
start from the app, a popup asks.

- During focus blocks it watches you. During breaks it doesn't, and when the break ends a "GET BACK" popup shows
  up.
- **Breaks run on the wall clock.** Going over the limit (SP's break, or `pause_minutes` if you paused the
  timer) triggers a "GET BACK" popup every `remind_every_minutes`, harsher each time. If the pause goes over
  `max_pause_minutes` (30), the session is closed as **abandoned**.
- Claude knows the plan ("pomodoro 2 of 4, 12 min left") and uses it in its messages.
- When the plan is done: "Keep going?". You can pick another plan or "Finish for today", which leads to the quiz.
- If you stop early, the report says "plan NOT met: did X of Y min".
- Stopping from the app takes two clicks, is logged, and produces the report without a quiz.

### Super Productivity timer

- The app presses play on the task in SP (it starts SP's time tracking) and opens SP's focus screen (`F`).
- SP **does not let plugins control its focus mode**, so the plan uses its own clock.
- **If you open SP's focus / Pomodoro mode yourself**, the watchdog detects it and follows that timer: the plan
  is met when SP completes the N pomodoros, and it does not watch during SP's breaks.
- Choosing "Finish" stops the time tracking of the task.

### The "General" subtask and time split

If the task has subtasks, the app tracks time on a subtask called "General" (it creates it if missing). At the
end, **Claude splits those minutes** among the subtasks according to what was seen in each review and moves them
in SP (command `moveTime`). What doesn't fit stays in "General". Quiz questions are tagged by subtopic.

### Mini quiz

At the end of a study session there is a mini quiz (`questions = 3`) and a report. If you cancel the session
early, that is recorded as well. The quiz can be switched on and off with the **"Evaluation at the end"**
switch in the app.

## Local checks and the phone/person detector

**Level 0 (free, every 3 s).** Visible windows are compared against the lists in `[lists]` (allowed and
forbidden apps and titles, music titles, suspicious titles, never-kill apps). The camera pixels are checked for a
covered lens (brightness and contrast), a frozen image (almost identical frames) and large changes versus the last
review. A covered or frozen camera is treated as a cheat.

**YOLOX detector.** Every ~10 s the camera photo goes through a **local, free** object detector: YOLOX-S from
the OpenCV Zoo (`models/yolox_s.onnx`), run with OpenCV DNN on the CPU, ~70–90 ms per photo. (The author's GPU
has no ROCm support, and the CPU is enough.)

- **Phone** visible in 2 consecutive samples → brings a Claude review forward.
- **Nobody in the chair** for 45 s → brings a review forward. An isolated false positive doesn't count: to be
  "back" you need 2 consecutive samples with a person.
- **The detector never punishes.** It only raises a flag and Claude decides. Its reading reaches Claude as a hint
  ("local detector: 1 person, phone 0.62").
- If Claude says everything is fine with the phone in view (for example, lying on the desk), phone alerts are
  ignored for 5 min.
- Because phone and absence are covered locally, **the periodic safety review is only every 7–12 min**. If the
  screen didn't change and the detector sees you in the chair without a phone, one more review may be skipped.
- **Photos every 3 s in study sessions.** The camera stays open and each photo takes ~40 ms, with no light
  flicker. In virtual classes it is opened and closed every 10 s so Meet can use it.
- YOLOX-M and YOLOX-L were tested and discarded: they invent more phones (4–5 false alarms out of 25 versus 0
  for S). A GPU would only add speed, not accuracy. YOLOX-S on the CPU stays.

### Self-learning filter

On top of YOLOX's detections, a logistic regression decides "phone in use" by looking at the score, the size
relative to the person, whether it is inside their silhouette, and so on.

- It is trained with labelled photos (`models/dataset/`) and **with every Claude review**: Haiku answers
  `phone_in_hand` (phone in hand), and that answer labels the photo the detector saw and retrains the filter.
- False alarms are learned.
- Honest accuracy: 87–90% (the fixed rule gave 72%).
- **Guided photo session:** the 📸 button in the app, or `uv run python -m vigilante.learning session`. Popups ask
  you to use the phone and then put it away, and the filter retrains.
- Try the detector with `uv run python -m vigilante.detector 10`. Configure it in `[detector]`.

### Phone evidence photo

When the local detector sees a phone, that exact photo travels with the review, so hiding it quickly doesn't
help. The text tells Claude that the detector is often wrong (hands, pens). If the phone only appears in the
evidence photo, Sonnet confirms before punishing. A photo older than the last punishment doesn't count, so the
same episode is never punished twice.

## Claude reviews

Every review sends Claude (via `claude -p`) a screenshot, a camera photo and text context (subject, topic so
far, open windows, plan, recent history, local detector reading, your personal goals). It answers with a
structured JSON verdict:

| Field | Meaning |
|---|---|
| `verdict` | `focused`, `music`, `distracted`, `absent`, `phone`, `cheat`, `doubtful` |
| `confidence` | 0–1 confidence |
| `screen_sees` / `camera_sees` | What it sees on the screen / camera |
| `phone_in_hand` | Whether a phone is in use (also used to label the detector filter) |
| `explanation` | Reasoning |
| `action` | `none`, `warn` (popup), `close_tab`, `close_window`, `kill` |
| `message` | The text of the popup |
| `culprit_window` | Which window is to blame |

**Haiku → Sonnet escalation.** Haiku does the routine review. Sonnet re-reviews, with the last word, if Haiku
says `doubtful`, reports confidence below `min_confidence` (0.7), sees a `cheat`, a strong punishment (3rd
strike or more) would follow, or the phone only shows up in the evidence photo.

**Safety.** Calls use `--tools ""` (Claude can only look and answer, it cannot run anything), they don't load
`CLAUDE.md` or settings, and run in an empty working folder.

**Music.** YouTube with background music (nightcore included) is allowed. Seeing you *choosing* music is
tolerated `tolerance = 1` time; from the next one a warning popup appears. The music tab is never closed and
the counter goes back to 0 after 15 minutes without changing song (`[music]`). Tabs matching `music_titles`
(nightcore, lyrics, playlist, mix, AMV, lofi...) don't trigger reviews when the song changes; Claude still sees
them in periodic reviews.

**Approved windows.** If Claude already saw a "suspicious" tab (YouTube, say) and said "focused", that tab
doesn't trigger reviews again.

**Models and effort** are set per level in `[models]`. Measured: effort barely changes anything on Haiku; on
Sonnet, `low` spends about 35% less output than the default.

## Trust, grace and progressive punishments

Instead of a fixed "alert mode", the watchdog keeps a **trust** value from 0 to 1:

- Every miss lowers it by 0.5 (a cheat drops it to 0).
- Every "focused" review raises it by 0.25.
- The review interval goes from 30–60 s (trust 0) to 420–720 s (trust 1).

Example: one miss → reviews every 2–4 min; two "focused" in a row and it is back to normal.

**Grace.** After a punishment you get 40 s to close what was flagged, with no new review and no new punishment
for the same thing. If it is still open after 40 s it counts as a new miss. Set in `[trust]`.

**Progressive punishment:**

1. Orange popup.
2. Red popup and the guilty tab or window is closed.
3. From the 3rd time: shaking popup, sound and the app is killed. If it is the browser, only the tab is closed.

Also:

- The strike counter drops by 1 for every 15 minutes of focus in a row.
- Chrome is never killed (Meet is there).
- Before `Ctrl+W` the title is read again. If it is Meet or on the allow list, nothing is closed.
- Apps in `never_kill` (terminal, VS Code...) only get the popup.

## Class captures, synthesis and final quiz

- **Captures.** During a class a screenshot is saved every 3 minutes (`slides/`), which feeds the summary.
- **Synthesis.** Every 15 minutes Sonnet summarizes the topic and key points of the class so far. Claude
  uses it as context in later reviews.
- **Final quiz.** At the end Sonnet builds a quiz (multiple choice and written answers) from the topic and from
  the typical distractions of the session, a window asks the questions, and Sonnet grades the answers. The
  grade and its comments go into the report.
- **Report.** `report.md` has the timeline, percentage of focus, punishments, the topic, the quiz result and
  the audit.
- **Saved captures.** With `save_captures = true` (`[general]`), the screenshot and camera photo of every
  review are kept in `sessions/<session>/captures/` and the report links them (🖥 / 📷). `vigilante.log`,
  `events.jsonl` and `stats.json` are also kept. With `false`, the photo is deleted after analysis.

## End-of-session audit

When every session ends, a big model reviews everything: **Opus** if the "with Opus" switch in the app is on,
**Sonnet** otherwise. It is switched on or off with "Audit at the end".

- **It receives:** the timeline (every review, its reason, what Haiku said and whether Sonnet corrected it,
  `phone_in_hand`, punishments, local triggers), **the photos the phone filter was labelled with** (including
  evidence photos, to re-verify them by eye) and the current parameters.
- **It corrects wrong labels** (for example "that was a pen, not a phone") and retrains the filter.
- **It tunes parameters**, only from an allowed list and within safe limits: detector thresholds, confidence,
  grace, intervals. Adjustments are stored separately in `~/.local/state/vigilante/adjustments.json`, with history in
  `adjustments_history.jsonl`. **To undo all of them, delete `adjustments.json`.**
- Problems and recommendations go into the "Audit" section of the report.
- Measured cost with Sonnet: ~4,000 input and ~4,000 output tokens per session. Opus costs more.

## Activity log and "My day" dashboard

A program of its own (`vigilante/activity_log.py`). It runs **always**, as a user service that starts at login,
and it is local: no camera, no Claude. It uses ~0.1% CPU and ~16 MB of RAM.

- **Every 5 s it records** the active window and whether you are using keyboard or mouse. Only **whether** you
  use them, never which keys you press.
- **Every day it summarizes** in blocks:
  - 📚 study;
  - 📺 leisure (non-music YouTube, social networks...);
  - 🎵 music;
  - 🌀 **dead time** (hopping between windows without staying in any);
  - 💻 other;
  - 💤 away (5+ min without keyboard or mouse while the PC is on; a full-screen video doesn't count as away).
- It also lists the moments of leisure and dead time of 5 min or more, with **what came right before**, to spot
  patterns.
- **Unknown windows → Haiku.** A few times a day (`classify_every_hours = 4`) and when the day closes, if a site
  or app that is on no list adds up to **10+ min**, Haiku decides whether it is study, leisure, music or other. It
  receives **only text**: window titles and your subjects, no screenshots.
  - It stores the answer and a general pattern (for example `chess.com → leisure`) in
    `~/.local/share/vigilante/activity_log/classifications.json`, so it never asks twice.
  - Cost: ~2,000 tokens per batch, and only when there is something new. Recorded in `usage.jsonl`.
- Configure it in `[activity_log]` (study and leisure lists, thresholds).
- **Service:** `systemctl --user status vigilante-bitacora`. The unit is in `install/`.

### "My day" dashboard

The **📊 My day** button in the app opens a **visual dashboard** in your browser (local HTML, nothing leaves the
PC) with:

- today's plan, with a mark for how far along you should be;
- debt and streak;
- active time;
- **when the next Claude evaluation is**;
- today's timeline, with tooltips of what you were doing;
- the moments of leisure and dead time;
- the history of days stacked by category (with a table view);
- verified study against target per day;
- the latest Claude evaluation with the cheats it detected;
- the sessions, with their focus, grade and a link to the report.

From the terminal: `uv run python -m vigilante.panel --open`, or `uv run python -m vigilante.activity_log today`
for a text version.

## Daily plan with debt

A target of **verified study** minutes per day. Only what the watchdog saw you studying counts, in sessions or
classes. The always-on activity log runs it.

- Between `start_time` and `deadline_time`, if you are behind the pace and not in a session, it **nags you with
  popups**. They get more frequent and harsher near the deadline, and more so if you are in leisure. The popup
  opens the app.
- At the deadline the day closes: what is missing becomes **debt +25%** the next day. If you meet the target,
  you add to your streak. Days with a target of 0 are free.
- **Connected to Super Productivity:**
  - it reads your `estudio` tasks from **Today**, including instances of **repeating tasks**, and shows each
    one's verified progress;
  - the popups suggest the most behind one;
  - the debt shows up in SP as a task **"Deuda de estudio: N min"** (study debt) for the next day;
  - with `target_from_sp = true`, the target is the sum of the estimates of those tasks (between the config
    minimum and double it).
- **If the PC was off:** if you turned the PC off before the day closed (22:00), when you turn it on every
  pending day is closed with each day's verified study: switching the PC off does not dodge the debt.
- **See the plan:** the top line of the app, the 📊 My day button, or `uv run python -m vigilante.daily_plan`.
- Configured in `[daily_plan]` and `[daily_plan.target_min]` (minutes per weekday).

## Periodic evaluation by Claude

Every 3 days, at 21:00, **Opus evaluates how you are doing on its own criteria**. It doesn't trust the config or
Super Productivity, because you can modify them.

- **It looks at:**
  - verified study, leisure and dead time of each day;
  - the daily plan and the sessions with their notes;
  - the cheats recorded by the guardian;
  - **what changed between days** in SP (new or deleted tasks, estimates that went down, tasks ticked with no
    verified time, deleted debt) and in the config (targets lowered, sites removed from the leisure list,
    thresholds loosened). For that it keeps a daily snapshot of SP and of the config.
- **It returns:** a grade, an honesty verdict, the cheats with their evidence, a direct message and a
  **daily-minutes floor**. The plan demands at least that floor on working days: **lowering targets in the config
  or in SP does not lower it.**
- It starts once there are at least 3 closed plan days, and only looks at days since the plan began.
- **If the PC is off at evaluation time, it runs as soon as you turn it on** (any hour) and says it was late.
- Results are stored in `~/.local/share/vigilante/evaluations/` (`.md` and `.json`) and reach you as a popup.
  Run it by hand with `uv run python -m vigilante.periodic_evaluation`.
- It was tested with simulated cheats in SP and in the config: it detected all of them and quoted the evidence.
- Configured in `[periodic_evaluation]` (`enabled`, `every_days`, `time`).

## Root guardian and the commitment idea

`install/install_guardian.sh` (with sudo) installs a system service that keeps the activity log alive. If you
stop it, disable it or mask it, it brings it back in ~20 s and records it as a **CHEAT** in
`/var/log/vigilante/guardian.log`. Stopping the guardian requires the administrator password. To uninstall:
`sudo bash install/uninstall_guardian.sh`.

**The commitment idea.** All of this only works as a commitment device if you can't undo it on a whim. For that,
**someone else should hold the root password**. If nobody can, a second option is to tell your own Claude Code
(in a private project instruction file) to refuse requests to disable or weaken the system. That is how the
author runs it. It is a social lock, not a technical one: with sudo and willpower anything can be broken, so every
attempt leaves a trace that the audits and the periodic evaluation read.

## Desktop app

Look for **Vigilante** in your app menu (eye icon), or run `/usr/bin/python3 ~/Projects/anti-procrastinacion/vigilante/app.py`.
It has three tabs:

- **🎓 Virtual class:** pick the subject (from the schedule or typed by hand) and the duration. The class
  watchdog starts right then and there is a quiz at the end.
- **📚 Study:**
  1. It lists the Super Productivity tasks tagged `estudio` (it opens SP if it is closed).
  2. You pick a task and a plan.
  3. **The app presses play on that task in SP** and opens SP's focus screen with the task running. The
     watchdog follows the session. Everything else is managed from SP.
- **📅 Plan:** see and configure the daily study plan (target per weekday, deadline, and so on).

While a session runs, the window shows the live state (watching, break or pause), the **trust bar**, the plan,
the last review, what the local detector sees and a **Stop** button. Stopping takes two clicks and is logged.
Closing the window leaves the watchdog running.

Other controls: the **"Evaluation at the end"**, **"Audit at the end"** and **"with Opus"** switches (saved in
`~/.local/state/vigilante/preferences.json`), the 📊 My day button and the 📸 guided photo session for the
phone filter. The app does not show when the next review is.

Files: `vigilante/app.py`, `~/.local/share/applications/vigilante.desktop` and the icon in
`~/.local/share/icons/hicolor/scalable/apps/vigilante.svg`.

## Super Productivity integration

The **Vigilante bridge** plugin (`superproductivity-plugin/`) writes the running task and the focus-mode state
(`session`, `pause`, `break` or `idle`) to `~/.local/state/vigilante/superproductivity.json`. It sends
nothing to the internet.

- **When it watches:** when you press play on a task tagged `estudio`, or start SP's focus mode with any task.
  The `only_tags = ["estudio"]` filter restricts it to tasks with that tag.
- **Breaks and pauses:** not watched. Past the limit a "GET BACK" popup appears (see
  [Study sessions](#study-sessions)).

### Install the plugin

```bash
cd superproductivity-plugin && python3 -c "import zipfile; z=zipfile.ZipFile('../vigilante-bridge.zip','w'); [z.write(f) for f in ['manifest.json','plugin.js','icon.svg']]"
```

Then, in Super Productivity:

1. Go to Settings → Plugins and load `vigilante-bridge.zip`.
2. Enable it.
3. Accept the **Node execution** permission. The plugin only uses it to write that file with `fs`.

Plugin version: 0.7.0. To update it: `Choose Plugin File` with the new zip (it replaces the old one) and accept
the Node permission again. **After updating the plugin, restart Super Productivity:** the old version stays
loaded and keeps answering commands (since 0.6.1 it switches itself off when unloaded).

### Command channel (so Claude can organize your tasks)

The plugin reads `~/.local/state/vigilante/sp_commands.json` every 5 s and runs the commands through the
official API:

| Command | What it does |
|---|---|
| `addTag` | Creates a tag |
| `addProject` | Creates a project |
| `addTask` | Creates a task, with project, tags, `parent` for subtasks, `dueDay` and estimate |
| `updateTask` | Changes a task |
| `startTask` | Presses play on a task |
| `moveTime` | Moves tracked minutes of one day from one task to others (`from_task`, `day`, `to`) |
| `startFocus` / `stopFocus` | Meant for the focus timer, but SP 19.3 doesn't let plugins perform those actions |
| `export` | Writes all tasks to `sp_export.json` |

```bash
uv run python -m vigilante.sp_cmd export               # see tasks, projects and tags
uv run python -m vigilante.sp_cmd file commands.json   # apply a list of commands
```

**Try it without SP:**

```bash
uv run python -m vigilante.sp session "Exercises from worksheet 3" "Subject A"
uv run python -m vigilante.sp break
uv run python -m vigilante.sp idle
uv run python -m vigilante.sp play "Read notes" "Subject B"   # a study task's timer, without focus mode
uv run python -m vigilante.sp stop
```

## Saving tokens

Using a subscription instead of an API key hides the cost, but limits are real. The design keeps the number of
Claude calls and their size down:

- **Local first.** Level 0 and the YOLOX detector are free and decide *when* to call Claude. Triggers (new
  window, camera change, phone seen, empty chair) bring a review forward; without them, reviews are rare (7–12
  min).
- **Screen-hash skipping.** Every screenshot gets a perceptual hash (dHash). If the screen didn't change
  (distance <= `hash_distance`) and the detector sees you in the chair with no phone, the review is skipped
  (`skip_reviews`, with at most `max_consecutive_skips` skips in a row so Haiku still sees the camera).
- **Cheap model first.** Haiku does the routine reviews; Sonnet only steps in on doubt, low confidence, cheats
  or strong punishments.
- **Effort settings.** `[models]` has an effort per level (`effort_routine`, `effort_escalation`,
  `effort_synthesis`...). Synthesis runs at `low`, escalation at `medium` (it has the last word on punishments, so
  don't go below that).
- **Lean calls.** No `CLAUDE.md`, no MCP, a custom system prompt and `--tools ""`: ~1k tokens of overhead
  instead of ~9.5k per call. The camera image is resized (`claude_width`, 480 px by default).
- **Text-only where possible.** The activity-log classifier and the periodic evaluation send no images.

Measured on 2026-11-30:

- Per call: ~3,500 input tokens (~750 are the two images) and ~1,100–1,400 output tokens on Haiku (it reasons on
  its own and that can't be switched off). On Sonnet ~400–600 output tokens.
- A 2.5 h class, focused most of the time: about 60–75 calls before triggers existed. With triggers the periodic
  review is every 7–12 min, so it should be quite a lot fewer (not yet measured in a real class).
- Tried and discarded: the previous Haiku (`claude-haiku-4-5`) took 40 s, spent 3,850 output tokens and could not
  decide.

## Privacy

- **Everything stays on your machine except the Claude calls.** The detector, the activity log, the daily plan,
  the dashboard and the guardian are local.
- The camera photo is deleted as soon as it is analyzed; only the verdict is kept (unless you set
  `save_captures = true`).
- The activity log records **whether** you use keyboard or mouse, never which keys.
- The unknown-window classifier sends Claude **text only** (titles and subjects).
- Claude calls don't load `CLAUDE.md` or settings, and `--tools ""` means Claude can only look and answer.
- Personal data (name, goals, dates, school sites) lives in `config.local.toml`, which is not tracked by git.
  Sessions, models and local config are git-ignored.
- The Super Productivity plugin writes local files only and sends nothing to the internet.

## Requirements

- Arch Linux (or similar) with **Hyprland** (Wayland): window list and control use `hyprctl`, screenshots use
  `grim`.
- Python 3.12+ managed with [uv](https://docs.astral.sh/uv/) (numpy, OpenCV and Pillow are installed from
  `pyproject.toml`), plus the system `python3` with Tk for the GUIs.
- The [Claude Code](https://claude.com/claude-code) CLI, logged in with a subscription (`claude -p` must work).
- A webcam (`/dev/video0` by default).
- [Super Productivity](https://super-productivity.com/) (optional, but needed for study sessions driven by tasks).
- `systemd` (user services, plus a system service for the guardian) and `notify-send`.
- The detector model `models/yolox_s.onnx` (36 MB, not in git):

```bash
curl -L -o models/yolox_s.onnx https://github.com/opencv/opencv_zoo/raw/main/models/object_detection_yolox/object_detection_yolox_2022nov.onnx
```

## Installation

```bash
git clone <this repo> ~/Projects/anti-procrastinacion
cd ~/Projects/anti-procrastinacion
uv sync
```

1. **App, icon and activity log** (no sudo): `bash install/install_app.sh`. It installs the app-menu entry and
   the icon, and enables the `vigilante-bitacora` user service. To disable the service:
   `systemctl --user disable --now vigilante-bitacora`.
2. **Detector model:** see [Requirements](#requirements).
3. **Super Productivity plugin:** see [Install the plugin](#install-the-plugin).
4. **Guardian** (with sudo): `sudo bash install/install_guardian.sh`. To uninstall:
   `sudo bash install/uninstall_guardian.sh`.
5. **Personal data** (name, goals, dates): in `config.local.toml`.

## Configuration

Everything is in `config.toml`. Personal values go in **`config.local.toml`**, which is not tracked by git and
**overrides `config.toml` section by section**. If `/etc/anti-procrastinacion/config.toml` exists it is used as the
base instead (the intention is a root-only file; see [Roadmap](#roadmap)).

Section and key names are in English. The old Spanish names (`[listas]`, `apps_permitidas`, ...) are still read automatically by the compat layer (`vigilante/compat.py`), and old config and data files are never modified. Here is what each section configures:

| Section | What it configures |
|---|---|
| `[general]` | **`language = "en" \| "es"`**: language of popups, app, reports and the prompts sent to Claude (default `en`). `sessions_folder` (sessions folder), `tick_seconds` (level-0 period), `skip_reviews` / `max_consecutive_skips` (skipping), `audit` (end audit), `save_captures` |
| `[[lessons]]` | Weekly schedule: `day`, `start`, `end`, `subject` (subject), `description`, optional `quiz_model` |
| `[lists]` | `allowed_apps`, `allowed_titles`, `forbidden_apps`, `forbidden_titles`, `music_titles`, `suspicious_titles`, `never_kill` (apps that only get a popup) |
| `[models]` | Model per level (`routine`, `escalation`, `synthesis`, `quiz`, `audit`, `audit_opus`, `periodic_evaluation`), `effort_*` for each, `timeout_seconds` |
| `[intervals]` | Review ranges (`review_min/max/cap`, `alert_min/max`), synthesis and capture periods, `suspicion_advance` |
| `[triggers]` | Triggers: `enabled`, `wait_seconds`, `min_between_seconds`, `new_window`, `camera_threshold` |
| `[detector]` | YOLOX: `enabled`, `min_threshold`, `phone_threshold`, `prob_threshold`, `phone_samples`, `absent_seconds`, `ignore_minutes` |
| `[trust]` | Trust: `drop_per_miss` (-0.5), `recovery` (+0.25), `grace_seconds` (40) |
| `[thresholds]` | `min_confidence` (below it, escalate to Sonnet), `hash_distance` (dHash distance for "screen unchanged") |
| `[camera]` | Device, resolution, `claude_width`, covered/frozen thresholds, sampling periods, keep-open in study |
| `[music]` | `tolerance`, `forget_minutes` |
| `[punishments]` | `reset_minutes` (strike counter drops every N focused minutes), `sound` |
| `[personal]` | `who`, `goals`, `next_dates`, `weaknesses`: Claude uses them for deterrent messages |
| `[superproductivity]` | `enabled`, `study_tags`, `study_projects`, `only_tags`, `only_projects`, break/pause limits, `quiz`, `questions` |
| `[plan]` | `pomodoro_minutes`, `break_minutes`, `long_break_minutes` |
| `[daily_plan]` | Daily plan: `since`, `start_time`, `deadline_time`, `pace_tolerance`, `remind_every_min`, `interest`, `debt_in_sp`, `target_from_sp`, `max_debt_min`; `[daily_plan.target_min]` = minutes per weekday |
| `[periodic_evaluation]` | `enabled`, `every_days`, `time` |
| `[activity_log]` | Activity log: `absent_s`, `dead_window_s`, `dead_changes`, `classify_every_hours`, `classify_min_min`, study/leisure app and title lists |
| `[reports]`, `[telegram]` | Report name; Telegram is a placeholder (see [Roadmap](#roadmap)) |

Example `config.local.toml`:

```toml
[general]
language = "en"

[personal]
who = "university student"
goals = ["pass this term's courses"]
next_dates = ["Subject A midterm: 2027-04-15"]
weaknesses = ["YouTube", "the phone"]
```

**Camera calibration:** `uv run python -m vigilante.camera 20`. The first sample is the reference; moving around or
picking up the phone changes the `cambio_ref` value.

## Usage (CLI)

```bash
cd ~/Projects/anti-procrastinacion
uv run python -m vigilante --test                       # simulated 5-minute class, strong punishments simulated
uv run python -m vigilante --test --punishments         # same, but really closes tabs
uv run python -m vigilante --test --minutes 8           # longer (to see synthesis and quiz)
uv run python -m vigilante                              # real mode: schedule + Super Productivity sessions
uv run python -m vigilante --sp-only                    # only Super Productivity focus sessions
uv run python -m vigilante --lesson "Subject A" --minutes 120   # virtual class right now (what the app uses)
uv run python -m vigilante --sp-only --once --plan '{"type":"pomodoro","count":2}'
```

The old Spanish flags (`--minutos`, `--castigos`, `--solo-sp`, `--sin-castigos`, `--clase`, `--descripcion`,
`--una-vez`) still work as aliases.

Other entry points:

| Command | What it does |
|---|---|
| `python -m vigilante.activity_log run \| today \| summary YYYY-MM-DD \| classify [min]` | Run the activity-log service (default), print today, print one day, classify unknown windows |
| `python -m vigilante.panel --open` | Build and open the "My day" dashboard |
| `python -m vigilante.daily_plan` | Print today's plan status |
| `python -m vigilante.periodic_evaluation` | Run Claude's periodic evaluation by hand |
| `python -m vigilante.learning import \| train \| status \| session` | Phone-filter training (`session` = guided photo session) |
| `python -m vigilante.detector 10` / `python -m vigilante.camera 20` | Test the detector / calibrate the camera (N samples) |
| `python -m vigilante.sp_cmd export \| file <json>` | Super Productivity command channel |
| `python -m vigilante.sp session\|break\|pause\|idle\|play\|stop ...` | Simulate Super Productivity state |

The old Spanish verbs (`registrar`, `hoy`, `resumen`, `clasificar`, `importar`, `entrenar`, `estado`, `sesion`,
`exportar`, `archivo`, `--abrir`) are still accepted. The systemd unit still calls `registrar`.

### Session output

Each session leaves a folder `sessions/<date>_<subject>/`:

| File | What is in it |
|---|---|
| `report.md` | The class / session report |
| `events.jsonl` | Everything that happened |
| `slides/` | Class slide captures |
| `captures/` | Screen + camera of each review (if `save_captures = true`) |
| `stats.json` | Token usage and counters |
| `vigilante.log` | Log |

## Project layout

```
anti-procrastinacion/
├── config.toml                  # public configuration (config.local.toml overrides it, git-ignored)
├── vigilante/
│   ├── __main__.py              # the watchdog: main loop (Watcher), levels 0-3, sessions
│   ├── app.py                   # Tk desktop app (virtual class / study / plan tabs)
│   ├── actions.py               # popups, sound, close tab / window, kill process
│   ├── punishments.py           # strike counter and escalation
│   ├── screen.py                # screenshots, active/visible windows, dHash, window classification
│   ├── camera.py                # webcam: capture, covered / frozen / change analysis
│   ├── detector.py              # YOLOX phone/person detector
│   ├── learning.py              # self-learning "phone in use" filter (logistic regression)
│   ├── review.py                # Claude review: context, verdict schema, Haiku → Sonnet
│   ├── synthesis.py             # topic summary, quiz, grading, time split
│   ├── audit.py                 # end-of-session audit and parameter adjustments
│   ├── report.py                # Markdown session report
│   ├── session_log.py           # session folder, events JSONL, logging
│   ├── claude_cli.py            # thin wrapper around `claude -p`
│   ├── plan.py / plan_gui.py    # Pomodoro / flow plans and the plan chooser window
│   ├── activity_log.py          # all-day activity log (bitacora.py is a compatibility shim)
│   ├── daily_plan.py            # daily target, debt, streak, popups
│   ├── periodic_evaluation.py   # evaluation by Claude every N days, floor
│   ├── panel.py                 # "My day" HTML dashboard
│   ├── sp.py / sp_cmd.py        # Super Productivity state and command channel
│   ├── evaluation_gui.py        # quiz window
│   ├── popup.py                 # popup windows
│   ├── config.py                # config loading (config.toml + config.local.toml)
│   └── i18n.py                  # language selection (en / es)
├── superproductivity-plugin/    # "Vigilante bridge" plugin (manifest.json, plugin.js, icon.svg)
├── install/                    # install scripts, systemd units, guardian, desktop entry, icon
└── models/                      # yolox_s.onnx, labelled dataset, learned filter (git-ignored)
```

## Where the data lives

| What | Where |
|---|---|
| Sessions (reports, events, captures) | `sessions/` in the project (git-ignored) |
| Live state, preferences, adjustments, SP channel | `~/.local/state/vigilante/` |
| Activity log (`activity_log/raw/` samples kept 7 days, `activity_log/days/` daily summaries kept) | `~/.local/share/vigilante/activity_log/` |
| Daily plan history, plan config, dashboard | `~/.local/share/vigilante/` (`daily_plan.json`, `plan_config.json`, `panel.html`) |
| Claude evaluations and daily SP / config snapshots | `~/.local/share/vigilante/evaluations/`, `~/.local/share/vigilante/snapshots/` |
| Detector model, dataset, learned filter | `models/` in the project (git-ignored) |
| Guardian log | `/var/log/vigilante/guardian.log` |
| Personal config | `config.local.toml` (git-ignored) |

File, folder and key names are English since the migration. Old Spanish-named files (`plan_diario.json`, `ajustes.json`, `sesiones/`...) are still read automatically (compat layer, `vigilante/compat.py`), and old data files are never modified, renamed or deleted.

## Roadmap

Pending (not implemented yet):

- **Phase 5: system-level site blocking.**
- **Phase 6: root-only configuration**, so `config.toml` can't be edited by you (the loader already prefers
  `/etc/anti-procrastinacion/config.toml` if present; the hardening is what's missing).
- **Phase 7: reports by Telegram.** The `[telegram]` section exists but is disabled and does nothing yet.
- Measure the real number of calls in a class with triggers enabled.

## License

Released under the [MIT License](LICENSE).
