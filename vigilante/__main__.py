"""Orchestrator. Run with:  uv run python -m vigilante --test

Main loop (every tick_segundos):
  1. level 0: active window vs lists -> instant punishment if blacklisted
  2. level 0: camera pixel checks every few ticks (covered / frozen / busy)
  3. routine review: when it is time, take screen + camera, maybe skip if
     nothing changed, otherwise send to Haiku (-> Sonnet) in a background thread
  4. when the review finishes: register, punish, adapt the interval
"""

import argparse
import collections
import concurrent.futures
import datetime
import json
import logging
import os
import random
import shutil
import signal
import subprocess
import time

from . import compat
from . import config as cfgmod
from . import screen
from . import plan as planmod
from . import report
from . import review
from . import synthesis
from . import sp
from . import sp_cmd
from .actions import Actions
from .camera import Camera
from .punishments import Punishments
from .detector import Detector, default_model_path
from . import learning
from . import audit
from .session_log import Session, setup_logging
from .i18n import tr

log = logging.getLogger("vigilante")

# NOTE: kwargs of session.add_event(...) are persisted JSON keys (events.jsonl): English names (compat.KEYS).
# Set by SIGTERM/SIGINT (the app's "Detener" button): finish the session cleanly
STOP = {"requested": False}
STATE_FILE = os.path.expanduser("~/.local/state/vigilante/watcher_state.json")
# Old name, still written: the root guardian reads it (compat.legacy_watcher_state)
LEGACY_STATE_FILE = os.path.expanduser("~/.local/state/vigilante/estado_vigilante.json")


def label(field, value):
    """Persisted English code -> text shown to the user (Spanish: the old word, English: the code)."""
    for old, new in compat.VALUES[field].items():
        if new == value:
            return tr(old, value)
    return value


def _request_stop(signum, frame):
    STOP["requested"] = True


def preference(key, default):
    """Settings chosen in the app (e.g. the evaluation switch)."""
    try:
        data = compat.read_json(os.path.join(os.path.dirname(STATE_FILE), "preferences.json"), {})
        return data.get(key, default)
    except (OSError, AttributeError):
        return default


def write_state(data):
    """Small status file the app shows (what the watcher is doing right now)."""
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    data["pid"] = os.getpid()
    data["ts"] = time.time()
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False)
    os.rename(tmp, STATE_FILE)
    # Minimal legacy copy for the root guardian (Spanish keys and values)
    legacy = compat.legacy_watcher_state(data)
    legacy["ts"] = data["ts"]
    tmp = LEGACY_STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(legacy, f, ensure_ascii=False)
    os.rename(tmp, LEGACY_STATE_FILE)


class Watcher:
    def __init__(self, cfg, lesson, test_mode, real_punishments, initial_plan=None):
        self.cfg = cfg
        self.lesson = lesson
        self.test_mode = test_mode
        self.end_time = cfgmod.lesson_end(lesson)
        # "schedule" (class from the schedule / test) or "superproductivity" (study session)
        self.origin = lesson.get("origin", "schedule")
        self.paused = False
        self.sp_end = ""
        self.last_reminder = 0.0  # last "back to work" popup
        self.reminders = 0          # how many in this break
        self.extended_breaks = 0
        self.plan = None                # study plan (only SP study sessions)
        self.initial_plan = initial_plan  # plan chosen in the app (then no popup)
        self.stopped = False
        self.plan_done = False
        self.music_seen = 0          # times seen choosing music on YouTube
        self.last_music = 0.0

        base = cfg["general"]["sessions_folder"]
        if not os.path.isabs(base):
            base = os.path.join(cfgmod.ROOT, base)
        self.base_folder = base
        self.session = Session(base, lesson)
        setup_logging(self.session.folder)

        self.actions = Actions(cfg, real_punishments)
        self.punishments = Punishments(cfg, self.actions, self.session)
        self.camera = None
        if cfg["camera"].get("enabled", True):
            # Study sessions: camera kept open (samples every few seconds, no LED blinking).
            # Classes: open/close per sample so Meet can take it.
            keep_open = cfg["camera"].get("keep_open_study", True) \
                and lesson.get("origin") == "superproductivity"
            self.camera = Camera(cfg["camera"], keep_open)
        # Local object detector (phone / person): only a trigger, Claude decides
        self.detector = None
        dcfg = cfg.get("detector", {})
        if self.camera is not None and dcfg.get("enabled", True) and os.path.exists(default_model_path()):
            self.detector = Detector(default_model_path(), dcfg.get("min_threshold", 0.15))
        # Learned phone filter (self-learning with Claude's labels)
        self.phone_filter = learning.PhoneFilter()
        self.phone_streak = 0          # consecutive samples with a phone
        self.phone_triggered = False  # already triggered for this phone streak
        self.phone_ignore_until = 0.0  # Claude said "fine" with the phone visible: ignore a while
        self.nobody_since = None
        self.absence_triggered = False
        self.person_streak = 0          # consecutive samples with someone (2 = really back)
        self.last_local = {}          # last detector result (context for Claude)
        self.phone_trigger_pending = False  # the next review was triggered by a local phone
        self.trigger_photo = None        # (frame, time) where the detector saw the phone: evidence for Claude

        # Intervals (test mode uses short ones so we see several reviews in 5 min)
        iv = cfg["intervals"]
        self.range_min = iv["review_min"]
        self.range_max = iv["review_max"]
        if test_mode:
            # Shorter safety range in tests, but long enough to see the triggers working
            self.range_min = 60
            self.range_max = 120
        self.extra = 0                 # added to the range while focused
        self.streak = 0                 # consecutive "concentrado"
        self.alert_until = 0.0        # (kept for compatibility, no longer used for intervals)
        # Trust 0..1: drops with each fault, recovers with each "concentrado".
        # The review interval goes from alert_min/max (trust 0) to review_min/max (trust 1).
        self.confidence = 1.0
        self.grace_until = 0.0        # after a punishment: time to close it, no new review/punishment
        self.last_punished = ""     # title of the last punished window (same incident = not punished twice)
        self.approved = set()         # suspicious windows Claude already judged fine (no more triggers)
        self.next_review = time.time() + 5 # first review soon

        # Review state
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.future = None
        self.job = None            # data of the review in progress
        self.last_hash = None
        self.last_key = None
        self.consecutive_skips = 0
        self.consecutive_failures = 0
        self.last_slide = 0.0
        self.last_review_t = 0.0
        self.seen = set()            # windows Claude already saw in the last review
        self.triggered = set()        # windows that already triggered since then
        self.trigger_reason = ""       # why the next review was brought forward
        self.camera_triggered = False       # camera already triggered since the last review
        self.max_change = 0.0          # biggest camera change since the last review

        # Level 0 state
        self.tick = 0
        self.camera_busy = False
        self.covered_since = None
        self.covered_reported = False
        self.frozen_count = 0
        self.last_local_punishment = 0.0
        self.captures_folder = ""
        self.forbidden_openings = 0
        self.previous_window_key = ""
        self.history = collections.deque(maxlen=5)
        self.local_events = collections.deque(maxlen=5)
        self.topic = ""
        self.points = []

        # Level 3 (class captures + topic summary)
        self.synthesis_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.synthesis_future = None
        self.captures = []             # saved class captures (paths)
        self.captures_synthesized = 0 # how many the last summary already saw
        self.capture_hash = None
        iv = cfg["intervals"]
        self.capture_every = iv["slide_capture_minutes"] * 60
        self.synthesis_every = iv["synthesis_minutes"] * 60
        if test_mode:
            self.capture_every = 45
            self.synthesis_every = 120
        self.last_synthesis = time.time()

        # Stats for the report
        self.stats = {"calls": {}, "tokens_in": 0, "tokens_out": 0, "reviews": 0,
                      "skips": 0, "failures": 0, "verdicts": {}, "cheats": 0, "reasons": {}}

    # ------------------------------------------------------------------ helpers
    def local_note(self, text):
        time_of_day = datetime.datetime.now().strftime("%H:%M")
        self.local_events.append(time_of_day + " " + text)

    def bring_forward(self, reason):
        """Trigger: bring the next review forward (never closer than min_between_seconds
        to the previous one, so a burst of changes does not burn tokens)."""
        dcfg = self.cfg.get("triggers", {})
        new_time = time.time() + dcfg.get("wait_seconds", 5)
        min_time = self.last_review_t + dcfg.get("min_between_seconds", 40)
        if new_time < min_time:
            new_time = min_time
        # Grace after a punishment: give him time to close it
        if new_time < self.grace_until:
            new_time = self.grace_until
        if new_time < self.next_review:
            self.next_review = new_time
            self.trigger_reason = reason
            log.info(tr("Disparo: %s (revisión en %d s)", "Trigger: %s (review in %d s)"), reason, new_time - time.time())

    def lower_confidence(self, amount, reason):
        """A fault: trust goes down, a grace period starts so he can close it."""
        self.confidence = max(0.0, self.confidence - amount)
        grace = self.cfg.get("trust", {}).get("grace_seconds", 40)
        self.grace_until = time.time() + grace
        log.info(tr("Confianza %.2f (%s). Gracia de %d s", "Confidence %.2f (%s). Grace of %d s"), self.confidence, reason, grace)

    def raise_confidence(self):
        self.confidence = min(1.0, self.confidence + self.cfg.get("trust", {}).get("recovery", 0.25))

    def cheat(self, reason):
        self.stats["cheats"] = self.stats["cheats"] + 1
        log.warning(tr("TRAMPA: %s", "CHEAT: %s"), reason)
        self.session.add_event("cheat", reason=reason)
        self.local_note(tr("posible trampa: ", "possible cheat: ") + reason)

    def schedule(self):
        """Pick the next review time (random, adaptive)."""
        iv = self.cfg["intervals"]
        alert_min = iv["alert_min"]
        alert_max = iv["alert_max"]
        if self.test_mode:
            alert_min = 15
            alert_max = 25
        # Interpolate between "alert" (trust 0) and the normal range (trust 1)
        c = self.confidence
        a = alert_min + (self.range_min + self.extra - alert_min) * c
        b = alert_max + (self.range_max + self.extra - alert_max) * c
        if self.consecutive_failures >= 3:
            # Claude is failing (limit reached?): retry much later, level 0 keeps working
            a = 300
            b = 300
        wait = random.randint(int(a), int(b))
        new_time = time.time() + wait
        if new_time < self.grace_until:
            new_time = self.grace_until
            wait = int(new_time - time.time())
        if self.trigger_reason != "" and self.next_review < new_time:
            # A trigger fired while Claude was reviewing: keep it
            log.info(tr("Próxima revisión: disparada (%s)", "Next review: triggered (%s)"), self.trigger_reason)
        else:
            self.next_review = new_time
            log.info(tr("Próxima revisión en %d s", "Next review in %d s"), wait)

    def typical_distractions(self):
        path = compat.find(self.base_folder, "typical_distractions.txt")
        if os.path.exists(path):
            with open(path) as f:
                return f.read().strip()[:500]
        return ""

    # ------------------------------------------------------------------ level 0
    def level0_windows(self):
        """Check every visible window against the lists. Returns the visible list."""
        windows = screen.visible_windows()
        keys = ""
        for v in windows:
            v["classification"] = screen.classify_window(self.cfg, v)
            keys = keys + v["window_class"] + v["title"]
        changed = keys != self.previous_window_key
        self.previous_window_key = keys

        for v in windows:
            if v["classification"] == "forbidden":
                # Cooldown so we do not punish the same thing on every tick
                grace = self.cfg.get("trust", {}).get("grace_seconds", 40)
                if time.time() - self.last_local_punishment > grace:
                    self.last_local_punishment = time.time()
                    self.forbidden_openings = self.forbidden_openings + 1
                    self.session.add_event("local", what="forbidden", window=v["window_class"], title=v["title"])
                    self.local_note(tr("abrió algo prohibido: %s %r", "opened something forbidden: %s %r") % (v["window_class"], v["title"][:60]))
                    self.punishments.apply(v, tr("Te veo: %s. Está en la lista negra. Cerralo y volvé a la clase.",
                                             "I see you: %s. It is on the blacklist. Close it and go back to the lesson.")
                                          % v["title"][:60], "level0", True)
                    self.last_punished = v["title"]
                    self.lower_confidence(self.cfg.get("trust", {}).get("drop_per_miss", 0.5), tr("lista negra", "blacklist"))
                    self.extra = 0
                    self.streak = 0
                    if self.forbidden_openings == 3 or self.forbidden_openings == 6:
                        self.cheat(tr("abrió apps prohibidas %d veces", "opened forbidden apps %d times") % self.forbidden_openings)
            elif v["classification"] not in ("allowed", "music") and changed:
                # New window/tab not in the allowlist, that Claude has not seen yet
                key = v["window_class"] + v["title"]
                active = self.cfg.get("triggers", {}).get("enabled", True) \
                    and self.cfg.get("triggers", {}).get("new_window", True)
                if key not in self.seen and key not in self.triggered and key not in self.approved:
                    self.triggered.add(key)
                    if v["classification"] == "suspicious":
                        self.local_note(tr("abrió %r", "opened %r") % v["title"][:60])
                        self.bring_forward(tr("ventana sospechosa: ", "suspicious window: ") + v["title"][:60])
                    elif active:
                        self.bring_forward(tr("ventana nueva: %s %r", "new window: %s %r") % (v["window_class"], v["title"][:50]))
        return windows

    def level0_camera(self):
        """Pixel checks. Returns (res, frame)."""
        res, frame = self.camera.sample()
        ccfg = self.cfg["camera"]
        if "error" in res:
            if not self.camera_busy:
                self.camera_busy = True
                log.warning(tr("Cámara ocupada (¿Meet?). Sigo solo con capturas de pantalla.",
                                "Camera busy (Meet?). Continuing with screen captures only."))
                self.session.add_event("system", what="camera_busy")
                self.local_note(tr("cámara ocupada por otra app", "camera busy with another app"))
            return res, None
        if self.camera_busy:
            self.camera_busy = False
            log.info(tr("Cámara libre otra vez.", "Camera free again."))
            self.session.add_event("system", what="camera_free")

        if res["covered"]:
            if self.covered_since is None:
                self.covered_since = time.time()
                self.bring_forward(tr("cámara tapada u oscura", "camera covered or dark"))
            elif time.time() - self.covered_since > ccfg["covered_seconds"] and not self.covered_reported:
                self.covered_reported = True
                self.cheat(tr("cámara tapada/negra %d s", "camera covered/black %d s") % (time.time() - self.covered_since))
                self.actions.notify("Vigilante", tr("Destapá la cámara. Queda registrado.", "Uncover the camera. This is logged."), urgent=True)
        else:
            self.covered_since = None
            self.covered_reported = False

        # Trigger: the camera changed a lot since the last review (moved, left, phone...)
        change = res.get("reference_change")
        if change is not None:
            if change > self.max_change:
                self.max_change = change
            dcfg = self.cfg.get("triggers", {})
            if dcfg.get("enabled", True) and not self.camera_triggered and change > dcfg.get("camera_threshold", 0.45):
                self.camera_triggered = True
                self.bring_forward(tr("cambio en la cámara (%.2f)", "camera change (%.2f)") % change)

        if self.detector is not None and frame is not None and not res["covered"]:
            self.detect_local(frame)

        if res["frozen"]:
            self.frozen_count = self.frozen_count + 1
            if self.frozen_count == ccfg["frozen_samples"]:
                self.cheat(tr("imagen de la cámara congelada (¿cámara virtual o foto?)",
                           "camera image frozen (virtual camera or a still image?)"))
                self.bring_forward(tr("cámara congelada", "camera frozen"))
        else:
            self.frozen_count = 0
        return res, frame

    def learn(self, t, result):
        """Self-learning: Claude's 'phone_in_hand' labels the photo the detector saw."""
        phone_label = result.get("phone_in_hand")
        local = t.get("local") or {}
        if phone_label is None or not local.get("f") or result.get("confidence", 0) < 0.7:
            return
        # The photo the label refers to: the evidence one if there was a phone trigger
        ref = ""
        if t.get("evidence"):
            ref = os.path.basename(t["evidence"][0])
        elif t.get("camera"):
            ref = os.path.basename(t["camera"])
        learning.add_example(local["f"], 1 if phone_label else 0, "claude", ref)
        self.stats["learned"] = self.stats.get("learned", 0) + 1
        if t.get("by_phone") and not phone_label:
            self.stats["false_alarms"] = self.stats.get("false_alarms", 0) + 1
            log.info(tr("Falsa alarma del detector local: aprendida", "Local detector false alarm: learned"))
            self.session.add_event("local", what="learned_false_alarm", p=local.get("phone_prob"))
        model = learning.train()
        if model is not None:
            self.phone_filter.reload()
            log.info(tr("Filtro de celular reentrenado: %d ejemplos, filtro %.0f%% vs regla %.0f%% -> %s",
                         "Phone filter retrained: %d examples, filter %.0f%% vs rule %.0f%% -> %s"),
                     model["n"], model["accuracy_cv"] * 100, model["rule_accuracy"] * 100,
                     tr("filtro", "filter") if model["use"] else tr("regla", "rule"))

    def max_skips(self):
        """How many reviews in a row can be skipped when the screen did not change.
        With the local detector seeing him in the chair and no phone, one more."""
        base = self.cfg["general"].get("max_consecutive_skips", 2)
        local = self.last_local
        if self.detector is not None and local and local.get("people", 0) >= 1 \
                and local.get("phone", 0.0) < self.cfg.get("detector", {}).get("phone_threshold", 0.45) \
                and self.phone_streak == 0:
            return base + 1
        return base

    def detect_local(self, frame):
        """Phone / nobody in the chair -> bring a Claude review forward (free, ~80 ms on CPU)."""
        dcfg = self.cfg.get("detector", {})
        r = self.detector.summarize(frame)
        self.last_local = r
        self.stats["detector_samples"] = self.stats.get("detector_samples", 0) + 1

        # Phone: the learned filter decides (if trained), else the plain score threshold
        if self.phone_filter.is_ready():
            r["phone_prob"] = round(self.phone_filter.probability(r["f"]), 2)
            has_phone = r["phone_prob"] >= dcfg.get("prob_threshold", 0.6)
        else:
            has_phone = r["phone"] >= dcfg.get("phone_threshold", 0.30)
        if has_phone:
            self.phone_streak = self.phone_streak + 1
        else:
            self.phone_streak = 0
            self.phone_triggered = False
        if self.phone_streak >= dcfg.get("phone_samples", 2) and not self.phone_triggered \
                and time.time() > self.phone_ignore_until:
            self.phone_triggered = True
            self.stats["phone_triggers"] = self.stats.get("phone_triggers", 0) + 1
            self.local_note(tr("el detector local ve un celular (%.2f)", "the local detector sees a phone (%.2f)") % r["phone"])
            self.bring_forward(tr("celular (detector local %.2f)", "phone (local detector %.2f)") % r.get("phone_prob", r["phone"]))
            self.phone_trigger_pending = True
            # Keep this exact photo: hiding the phone before the review does not help
            self.trigger_photo = (frame.copy(), time.time(), r)

        # Nobody in the chair for a while
        if r["people"] == 0:
            if self.nobody_since is None:
                self.nobody_since = time.time()
            elif time.time() - self.nobody_since > dcfg.get("absent_seconds", 45) \
                    and not self.absence_triggered:
                self.absence_triggered = True
                self.stats["absence_triggers"] = self.stats.get("absence_triggers", 0) + 1
                self.local_note(tr("el detector local no ve a nadie hace %d s", "the local detector has seen nobody for %d s") % (time.time() - self.nobody_since))
                self.bring_forward(tr("nadie en la silla (detector local)", "nobody in the chair (local detector)"))
            self.person_streak = 0
        else:
            # One isolated false positive does not reset the absence: needs 2 samples in a row
            self.person_streak = self.person_streak + 1
            if self.person_streak >= 2:
                self.nobody_since = None
                self.absence_triggered = False

    # ------------------------------------------------------------------ reviews
    def prepare_review(self, windows):
        """Take screen + camera. Returns the job dict, or None if skipped."""
        tmp = self.session.tmp
        stamp = datetime.datetime.now().strftime("%H%M%S")
        png = os.path.join(tmp, "screen_%s.png" % stamp)
        jpg = os.path.join(tmp, "screen_%s.jpg" % stamp)
        if not screen.capture(png):
            log.warning(tr("No pude capturar la pantalla", "Could not capture the screen"))
            self.schedule()
            return None
        h = screen.dhash(png)
        screen.downscale_jpeg(png, jpg)
        os.remove(png)

        # Skip: same window and the screen did not change
        key = ""
        for v in windows:
            key = key + v["address"] + v["title"]
        skip = False
        was_triggered = self.trigger_reason != ""
        if self.cfg["general"].get("skip_reviews", True) and self.last_hash is not None and not was_triggered:
            dist = screen.hash_distance(h, self.last_hash)
            if key == self.last_key and dist <= self.cfg["thresholds"]["hash_distance"] \
                    and self.consecutive_skips < self.max_skips() \
                    and self.covered_since is None and self.frozen_count == 0:
                skip = True
        self.last_hash = h
        self.last_key = key

        if skip:
            self.consecutive_skips = self.consecutive_skips + 1
            self.stats["skips"] = self.stats["skips"] + 1
            log.info(tr("Pantalla sin cambios: salteo la revisión (%d seguidas)", "Screen unchanged: skipping the review (%d in a row)"), self.consecutive_skips)
            os.remove(jpg)
            self.schedule()
            return None
        self.consecutive_skips = 0

        # Camera photo
        photo = None
        note = ""
        if self.camera is None:
            note = tr("deshabilitada", "disabled")
        else:
            res, frame = self.level0_camera()
            if frame is None:
                note = tr("no disponible (ocupada por otra app)", "not available (busy with another app)")
            else:
                self.camera.set_reference()
                photo = os.path.join(tmp, "camara_%s.jpg" % stamp)
                self.camera.save_jpeg(frame, photo)
                note = tr("brillo %.0f/255", "brightness %.0f/255") % res["brightness"]
                if res["covered"]:
                    note = note + tr(", posiblemente tapada o negra", ", possibly covered or black")
                if res["frozen"]:
                    note = note + tr(", imagen idéntica a la anterior (¿congelada?)", ", image identical to the previous one (frozen?)")
                if self.last_local:
                    note = note + tr(". Detector local (orientativo, puede fallar): %d persona(s), celular %.2f",
                                    ". Local detector (indicative, may fail): %d person(s), phone %.2f") % (
                        self.last_local.get("people", 0),
                        self.last_local.get("phone_prob", self.last_local.get("phone", 0.0)))

        # Evidence photo from the local phone trigger (if recent)
        evidence = None
        if self.trigger_photo is not None and self.camera is not None:
            frame_d, when, local_d = self.trigger_photo
            self.trigger_photo = None
            ago = int(time.time() - when)
            # A photo taken before the last punishment belongs to an episode already punished
            if ago <= 120 and when > self.punishments.last_distraction:
                path_d = os.path.join(tmp, "camara_%s_evidencia.jpg" % stamp)
                self.camera.save_jpeg(frame_d, path_d)
                evidence = (path_d, ago)
                # The learning label refers to the trigger photo, not to the current one
                evidence_local = dict(local_d)

        # From now on, changes are measured against this review
        self.last_review_t = time.time()
        self.seen = set()
        for v in windows:
            self.seen.add(v["window_class"] + v["title"])
        self.triggered = set()
        reason = self.trigger_reason
        if reason == "":
            reason = tr("periódica", "periodic")
        self.trigger_reason = ""
        self.camera_triggered = False
        max_change = self.max_change
        self.max_change = 0.0
        self.stats["reasons"][reason.split(":")[0].split(" (")[0]] = \
            self.stats["reasons"].get(reason.split(":")[0].split(" (")[0], 0) + 1

        now = datetime.datetime.now()
        ctx = {
            "subject": self.lesson["subject"],
            "description": self.lesson.get("description", ""),
            "topic": self.topic,
            "time": now.strftime("%H:%M"),
            "minutes": int((now - self.session.start).total_seconds() / 60),
            "windows": windows,
            "camera_note": note,
            "history": "; ".join(self.history),
            "local_events": "; ".join(self.local_events),
            "typical": self.typical_distractions(),
            "sp": sp.context_text(sp.read_state()) if self.origin == "schedule" else "",
            "personal": self.cfg.get("personal", {}),
            "plan": self.plan.context() if self.plan is not None else "",
            "strikes": self.punishments.strikes,
        }
        photo_local = dict(self.last_local) if photo else {}
        if evidence is not None:
            photo_local = evidence_local
        by_phone = self.phone_trigger_pending
        self.phone_trigger_pending = False
        return {"local": photo_local, "by_phone": by_phone, "evidence": evidence,
                "windows": windows, "screen": jpg, "camera": photo, "ctx": ctx,
                "reason": reason, "max_change": round(max_change, 3)}

    def finish_review(self, result, calls):
        t = self.job
        # Captures: kept in captures/ if save_captures (his choice), otherwise deleted
        save = self.cfg["general"].get("save_captures", False)
        files = []
        paths = {"screen": t["screen"], "camera": t["camera"]}
        if t.get("evidence"):
            paths["evidence"] = t["evidence"][0]
        for key in paths:
            path = paths[key]
            if path and os.path.exists(path):
                if save:
                    if not self.captures_folder:
                        self.captures_folder = os.path.join(self.session.folder, "captures")
                        os.makedirs(self.captures_folder, exist_ok=True)
                    destination = os.path.join(self.captures_folder, os.path.basename(path))
                    shutil.move(path, destination)
                    files.append(os.path.relpath(destination, self.session.folder))
                else:
                    os.remove(path)

        for info in calls:
            self.log_call(info)

        if result is None:
            self.consecutive_failures = self.consecutive_failures + 1
            self.stats["failures"] = self.stats["failures"] + 1
            self.session.add_event("system", what="claude_failed", error=calls[-1]["error"])
            if self.consecutive_failures == 3:
                self.actions.notify("Vigilante", tr("Claude no responde. Sigo vigilando solo en local.",
                                                    "Claude is not responding. Continuing with local watching only."))
            self.schedule()
            return

        self.consecutive_failures = 0
        self.stats["reviews"] = self.stats["reviews"] + 1
        verdict = result["verdict"]
        verdict_text = label("verdict", verdict)    # what the user sees (persisted value is English)
        self.stats["verdicts"][verdict] = self.stats["verdicts"].get(verdict, 0) + 1
        time_of_day = datetime.datetime.now().strftime("%H:%M")
        self.history.append(tr("%s %s (pantalla: %s; cámara: %s)", "%s %s (screen: %s; camera: %s)") % (time_of_day, verdict_text, result.get("screen_sees", "")[:60],
                                                                    result.get("camera_sees", "")[:60]))
        # Window Claude blamed (index in the visible list), or None
        culprit = None
        idx = result.get("culprit_window", -1)
        if isinstance(idx, int) and 0 <= idx < len(t["windows"]):
            culprit = t["windows"][idx]
        self.session.add_event("review", verdict=verdict, confidence=result["confidence"],
                           screen_sees=result.get("screen_sees"), camera_sees=result.get("camera_sees"),
                           explanation=result["explanation"], action=result["action"],
                           model=result["model"], haiku=result.get("haiku"),
                           reason=t["reason"], camera_change=t["max_change"], captures=files,
                           phone_in_hand=result.get("phone_in_hand"),
                           culprit=culprit["window_class"] if culprit else "",
                           title=culprit["title"] if culprit else "")

        self.learn(t, result)

        # Every review shows up in the notifications, so the trail is visible
        who = result["model"]
        if result.get("haiku"):
            who = "haiku → " + who
        self.actions.notify("Vigilante: %s (%.0f%%, %s)" % (verdict_text, result["confidence"] * 100, who),
                                tr("Pantalla: %s\nCámara: %s", "Screen: %s\nCamera: %s") % (result.get("screen_sees", ""),
                                                              result.get("camera_sees", "")))

        if verdict == "focused" or verdict == "music":
            # Suspicious windows he had open are fine for now: no more triggers for them
            for v in t["windows"]:
                if v.get("classification") == "suspicious":
                    self.approved.add(v["window_class"] + v["title"])
        if verdict in ("focused", "music") and self.phone_streak > 0:
            # The detector sees a phone but Claude says it is fine (e.g. lying on the desk)
            self.phone_ignore_until = time.time() + self.cfg.get("detector", {}).get("ignore_minutes", 5) * 60
        if verdict == "focused":
            self.raise_confidence()
            self.streak = self.streak + 1
            iv = self.cfg["intervals"]
            if self.streak >= iv["streak_to_widen"] and self.range_max + self.extra < iv["review_cap"]:
                self.extra = self.extra + iv["widen_seconds"]
                log.info(tr("Racha de %d: amplío el rango (+%d s)", "Streak of %d: widening the range (+%d s)"), self.streak, self.extra)
        elif verdict == "music":
            # Choosing music: tolerated N times, then a warning popup. Never closes the tab.
            mcfg = self.cfg.get("music", {})
            if time.time() - self.last_music > mcfg.get("forget_minutes", 15) * 60:
                self.music_seen = 0
            self.last_music = time.time()
            self.music_seen = self.music_seen + 1
            tolerance = mcfg.get("tolerance", 1)
            if self.music_seen <= tolerance:
                self.actions.notify(tr("Vigilante: música (%d/%d)", "Vigilante: music (%d/%d)") % (self.music_seen, tolerance),
                                        tr("Te vi eligiendo música. Pasa, pero no te quedes en YouTube.",
                                                    "I saw you choosing music. It is fine, but do not stay on YouTube."))
                self.session.add_event("local", what="music_tolerated", nth=self.music_seen)
            else:
                message = result["message"] or tr("Ya van %d veces cambiando música. Dejá una playlist y volvé.",
                                                  "That is %d times changing music. Leave a playlist on and come back.") \
                    % self.music_seen
                self.actions.popup(1 if self.music_seen == tolerance + 1 else 2, tr("MÚSICA OTRA VEZ", "MUSIC AGAIN"), message)
                self.session.add_event("action", strike=self.punishments.strikes, origin=result["model"],
                                   action="music warning (time %d)" % self.music_seen, window="",
                                   title="", message=message)
                self.confidence = max(0.0, self.confidence - 0.25)
        elif verdict == "doubtful":
            # Even Sonnet could not tell: look again a bit sooner, no punishment
            self.confidence = max(0.0, self.confidence - 0.25)
        else:
            self.streak = 0
            self.extra = 0
            if verdict not in ("distracted", "cheat"):
                culprit = None
            # Same incident as the last punishment (still closing it): do not punish twice
            grace = self.cfg.get("trust", {}).get("grace_seconds", 40)
            same = culprit is not None and culprit["title"] == self.last_punished \
                and time.time() - self.last_local_punishment < grace + 5
            if same:
                log.info(tr("Mismo incidente que el castigo anterior: no lo cuento de nuevo", "Same incident as the previous punishment: not counting it again"))
                self.actions.notify("Vigilante", tr("Todavía tenés abierto: %s. Cerralo.", "You still have this open: %s. Close it.") % culprit["title"][:60],
                                        urgent=True)
                self.schedule()
                return
            self.lower_confidence(1.0 if verdict == "cheat" else
                                 self.cfg.get("trust", {}).get("drop_per_miss", 0.5), verdict_text)
            if culprit is not None:
                self.last_punished = culprit["title"]
                self.last_local_punishment = time.time()
            if verdict == "cheat":
                self.cheat(tr("Claude: ", "Claude: ") + result["explanation"])
            confirmed = result["model"] == self.cfg["models"]["escalation"] \
                and not result.get("unconfirmed")
            if verdict not in ("distracted", "cheat"):
                culprit = None
            self.punishments.apply(culprit, result["message"], result["model"], confirmed)
        self.schedule()

    # ------------------------------------------------------------------ super productivity
    def follow_sp(self):
        """Follow the SP state. Returns True (watch), False (break: do not watch) or None (end)."""
        spcfg = self.cfg.get("superproductivity", {})
        mode, minutes, limit, state = sp.watch_state(self.cfg)
        max_pause = spcfg.get("max_pause_minutes", 30)
        # mode is persisted data ("break"/"pause"): translate only for display
        mode_label = tr("descanso", "break") if mode == "break" else tr("pausa", "pause")

        if mode == "none":
            self.sp_end = tr("terminó", "ended")
            if state and state.get("event"):
                self.sp_end = tr("terminó (%s)", "ended (%s)") % state["event"]
            log.info("Super Productivity: %s", self.sp_end)
            return None
        if mode != "watch" and minutes > max_pause:
            self.sp_end = tr("abandonó la sesión: %s de %d min", "abandoned the session: %s of %d min") % (mode_label, minutes)
            log.warning("Super Productivity: %s", self.sp_end)
            self.session.add_event("cheat", reason=self.sp_end)
            self.stats["cheats"] = self.stats["cheats"] + 1
            self.actions.notify("Vigilante", tr("Sesión cerrada: ", "Session closed: ") + self.sp_end, urgent=True)
            return None

        if mode == "watch":
            if self.paused:
                log.info(tr("Super Productivity: volviste, sigo vigilando", "Super Productivity: you are back, watching again"))
                self.session.add_event("system", what="sp_back")
                self.next_review = time.time() + 10
            self.paused = False
            self.reminders = 0
            # The task may change in the middle of the session
            if state and state.get("task") and state["task"].get("title") != self.lesson["subject"]:
                new_lesson = sp.lesson_from_task(state["task"], state.get("duration_min"))
                self.lesson["subject"] = new_lesson["subject"]
                self.lesson["description"] = new_lesson["description"]
                log.info(tr("Tarea nueva: %s", "New task: %s"), self.lesson["subject"])
            return True

        # Break or pause: not watched, but past the limit you have to come back
        if not self.paused:
            log.info(tr("Super Productivity: %s (hasta %d min), no vigilo", "Super Productivity: %s (up to %d min), not watching"), mode_label, limit)
            self.session.add_event("system", what="sp_" + mode, limit=limit)
            self.paused = True
            self.reminders = 0
        every = spcfg.get("remind_every_minutes", 2) * 60
        if minutes > limit and time.time() - self.last_reminder > every:
            self.last_reminder = time.time()
            self.reminders = self.reminders + 1
            overdue = int(minutes - limit)
            if self.reminders == 1:
                self.extended_breaks = self.extended_breaks + 1
                self.session.add_event("local", what="extended_break", mode=mode, limit=limit)
            level = min(3, self.reminders)
            texts = {
                1: tr("Se terminó el %s (%d min). Volvé a \"%s\".", "The %s is over (%d min). Go back to \"%s\".") % (mode_label, limit, self.lesson["subject"]),
                2: tr("Ya te pasaste %d min del %s. %s no se estudia solo.", "You are %d min past the %s. %s will not study itself.") % (overdue, mode_label, self.lesson["subject"]),
                3: tr("Van %d min de más. A los %d min de pausa la sesión cuenta como abandonada.", "%d min over. After %d min of pause the session counts as abandoned.") % (overdue, max_pause),
            }
            self.actions.popup(level, tr("VOLVÉ", "GET BACK"), texts[level])
            if level >= 3:
                self.actions.play_sound()
            log.warning(tr("Recordatorio #%d: %s pasado del límite (%d min)", "Reminder #%d: %s past the limit (%d min)"), self.reminders, mode_label, overdue)
        return False

    def publish_state(self, active):
        last = ""
        if len(self.history) > 0:
            last = self.history[-1]
        state = "watching"
        if not active:
            state = "break"
            if self.plan is None or self.plan.block_kind() != "break":
                state = "pause"
        write_state({
            "state": state, "mode": self.origin, "subject": self.lesson["subject"],
            "start": self.session.start.strftime("%H:%M"), "end": self.end_time.strftime("%H:%M"),
            "plan": self.plan.context() if self.plan is not None else "",
            "last": last, "strikes": self.punishments.strikes,
            "next_s": max(0, int(self.next_review - time.time())), "folder": self.session.folder,
            "trust": round(self.confidence, 2),
            "local": self.last_local,
        })

    def follow_plan(self, seconds):
        """Advance the plan. Returns False when the session must end.

        If SP's focus timer is running, the plan follows it (counts the sessions SP
        completes); otherwise it uses its own timer.
        """
        p = self.plan
        state = sp.read_state()
        sp_focus = "idle"
        if state:
            sp_focus = state.get("focus", "idle")
        # Follow SP's timer only for pomodoro plans with SP in Pomodoro mode (a flow plan keeps its
        # own minutes even if SP's Flowtime is running, since Flowtime has no end)
        sp_pomodoro = state is not None and state.get("focus_mode") == "Pomodoro" \
            and p.choice["type"] == "pomodoro"
        if sp_focus in ("session", "break", "pause") and sp_pomodoro:
            if p.sp_base is None:
                p.sp_base = state.get("completed_sessions", 0)
                log.info(tr("Plan sincronizado con el timer de Super Productivity", "Plan synced with the Super Productivity timer"))
            if sp_focus == "session":
                p.focus_total = p.focus_total + seconds
            # Our own blocks are not used: stay on a focus block (SP decides breaks)
            p.idx = 0
            p.elapsed = 0.0
            p.sp_done = state.get("completed_sessions", 0) - p.sp_base
            if p.sp_done >= p.sp_target:
                r = "end"
            else:
                r = "continue"
        else:
            r = p.advance(seconds)
        if r == "change":
            n, total = p.focus_number()
            if p.block_kind() == "break":
                text = tr("Terminaste el %s %d de %d. Descansá %d min, te aviso cuando vuelvas.",
                          "You finished %s %d of %d. Rest %d min, I will tell you when you are back.") % (
                    tr("pomodoro", "pomodoro") if p.choice["type"] == "pomodoro" else tr("bloque", "block"), n - 1, total,
                    p.blocks[p.idx][1])
                log.info(tr("Plan: descanso de %d min", "Plan: %d min break"), p.blocks[p.idx][1])
                self.actions.popup(1, tr("DESCANSO", "BREAK"), text)
                self.session.add_event("system", what="plan_break", minutes=p.blocks[p.idx][1])
            else:
                text = tr("Arranca el pomodoro %d de %d (%d min). Volvé a \"%s\".",
                          "Pomodoro %d of %d starts (%d min). Go back to \"%s\".") % (
                    n, total, p.blocks[p.idx][1], self.lesson["subject"])
                log.info(tr("Plan: vuelve el foco (%d de %d)", "Plan: focus is back (%d of %d)"), n, total)
                self.actions.popup(2, tr("VOLVÉ", "GET BACK"), text)
                self.session.add_event("system", what="plan_focus", block=n)
                self.next_review = time.time() + 20
        elif r == "end":
            self.actions.play_sound()
            log.info(tr("Plan cumplido: %s", "Plan completed: %s"), p.summary())
            self.session.add_event("system", what="plan_done", summary=p.summary())
            choice = planmod.ask("continue", self.lesson["subject"], p.summary())
            task_id = state.get("task", {}).get("id") if state and state.get("task") else None
            if choice is None or choice.get("type") == "finish":
                self.plan_done = True
                self.sp_end = tr("cumplió el plan (%s)", "completed the plan (%s)") % p.summary()
                # Stop the task's time tracking in SP (plugins cannot cancel SP's focus timer)
                sp_cmd.send([{"op": "startTask", "taskId": None}], wait_seconds=10)
                return False
            p.extend(choice, self.cfg)
            # If SP's focus timer is in use, SP keeps cycling by itself; otherwise our timer continues
            log.info(tr("Sigue: %s", "Continuing: %s"), planmod.describe(choice))
            self.session.add_event("plan", plan=planmod.describe(choice), extension=True)
            self.next_review = time.time() + 20
        return True

    # ------------------------------------------------------------------ level 3
    def capture_lesson(self):
        """Save a capture of the class window (Meet) if the slide changed."""
        stamp = datetime.datetime.now().strftime("%H%M%S")
        png = os.path.join(self.session.tmp, "lesson_%s.png" % stamp)
        if not screen.capture_lesson(png):
            return
        h = screen.dhash(png)
        if self.capture_hash is not None and screen.hash_distance(h, self.capture_hash) <= 4:
            # Same slide as before: do not store it (saves tokens in the summary)
            os.remove(png)
            return
        self.capture_hash = h
        jpg = os.path.join(self.session.slides, stamp + ".jpg")
        screen.downscale_jpeg(png, jpg, width=1280, quality=75)
        os.remove(png)
        self.captures.append(jpg)
        log.info(tr("Captura de la clase guardada (%d)", "Lesson capture saved (%d)"), len(self.captures))

    def log_call(self, info):
        m = info["model"]
        self.stats["calls"][m] = self.stats["calls"].get(m, 0) + 1
        self.stats["tokens_in"] = self.stats["tokens_in"] + info["tokens_in"]
        self.stats["tokens_out"] = self.stats["tokens_out"] + info["tokens_out"]
        self.session.add_event("call", **info)

    def launch_synthesis(self):
        new_captures = self.captures[self.captures_synthesized:]
        if len(new_captures) == 0:
            return
        self.captures_synthesized = len(self.captures)
        chosen = synthesis.pick_evenly(new_captures, 6)
        log.info(tr("Síntesis del tema con %d capturas nuevas", "Topic synthesis with %d new captures"), len(chosen))
        self.synthesis_future = self.synthesis_pool.submit(synthesis.update_topic, self.cfg, self.lesson,
                                                         self.topic, self.points, chosen)

    def finish_synthesis(self):
        res, info = self.synthesis_future.result()
        self.synthesis_future = None
        self.log_call(info)
        if res is None:
            log.warning(tr("La síntesis falló: %s", "Synthesis failed: %s"), info["error"])
            return
        self.topic = res["topic"]
        self.points = res["key_points"]
        log.info(tr("Tema actualizado: %s", "Topic updated: %s"), self.topic)
        self.session.add_event("synthesis", topic=self.topic, points=self.points)

    def subtopics(self):
        """Subtask titles of the parent task (when studying its "General" subtask)."""
        self.sp_data = None
        if self.origin != "superproductivity":
            return []
        self.sp_data = sp_cmd.export()
        if not self.sp_data or not self.lesson.get("task_id"):
            return []
        by_id = {t["id"]: t for t in self.sp_data["tasks"]}
        current = by_id.get(self.lesson["task_id"])
        if current is None or not current["parent"]:
            return []
        return [t["title"] for t in self.sp_data["tasks"]
                if t["parent"] == current["parent"] and t["title"] != "General"]

    def split_general(self):
        """Studied on "General": Claude splits today's minutes among the sibling subtasks."""
        if self.origin != "superproductivity" or not self.lesson.get("task_id"):
            return ""
        if not self.lesson.get("task_title", "").endswith("> General"):
            return ""
        data = getattr(self, "sp_data", None) or sp_cmd.export()
        if not data:
            return ""
        by_id = {t["id"]: t for t in data["tasks"]}
        general = by_id.get(self.lesson["task_id"])
        if general is None or not general["parent"]:
            return ""
        today = datetime.date.today().isoformat()
        minutes = general.get("time_per_day_min", {}).get(today, 0)
        if self.plan is not None:
            # Only what was studied in this session (not earlier General time of the day)
            minutes = min(minutes, round(self.plan.focus_total / 60))
        siblings = [t for t in data["tasks"] if t["parent"] == general["parent"] and t["id"] != general["id"]]
        if minutes < 1 or not siblings:
            return ""
        timeline = []
        for e in self.session.read_events():
            if e["type"] == "review":
                timeline.append("%s %s" % (e["time"][:5], e.get("screen_sees") or ""))
        res, info = synthesis.split_time(self.cfg, by_id[general["parent"]]["title"],
                                             [t["title"] for t in siblings], minutes, timeline, self.topic)
        self.log_call(info)
        if res is None:
            return ""
        towards = []
        parts = []
        for r in res["allocation"]:
            destination = [t for t in siblings if t["title"] == r["subtask"]]
            if destination and r["minutes"] >= 1:
                towards.append({"taskId": destination[0]["id"], "ms": int(r["minutes"] * 60000)})
                parts.append("%s: %d min" % (r["subtask"], round(r["minutes"])))
        if not towards:
            return ""
        out = sp_cmd.send([{"op": "moveTime", "from_task": general["id"], "day": today, "to": towards}], wait_seconds=20)
        if out is None or not out[0].get("ok"):
            log.warning(tr("No pude mover el tiempo en SP: %s", "Could not move the time in SP: %s"), out)
            return tr("Reparto propuesto (no se pudo aplicar en SP): ", "Proposed split (could not be applied in SP): ") + "; ".join(parts)
        text = tr("Tiempo repartido desde General: ", "Time split from General: ") + "; ".join(parts) + ". " + res["explanation"]
        log.info(text)
        self.session.add_event("allocation", allocation=parts, explanation=res["explanation"])
        self.actions.notify(tr("Vigilante: tiempo repartido", "Vigilante: time split"), "; ".join(parts))
        return text

    def distractions_text(self):
        items = []
        for e in self.session.read_events():
            if e["type"] == "review" and e["verdict"] not in ("focused", "doubtful"):
                items.append("%s %s (%s)" % (e["time"][:5], label("verdict", e["verdict"]), (e.get("screen_sees") or "")[:60]))
            elif e["type"] == "local":
                items.append("%s %s %s" % (e["time"][:5], label("what", e.get("what", "")), (e.get("title") or "")[:40]))
        return items

    def run_quiz(self):
        """Final quiz: generate, show, grade, show result. Returns (questions, answers, grading)."""
        if len(self.captures) == 0 and not self.topic:
            log.warning(tr("Sin capturas ni resumen: no hay evaluación", "No captures or summary: no quiz"))
            return [], [], None
        if not preference("quiz", True):
            log.info(tr("Evaluación desactivada en la app", "Quiz disabled in the app"))
            return [], [], None
        n = 6
        if self.test_mode:
            n = 4
        if self.origin == "superproductivity":
            spcfg = self.cfg.get("superproductivity", {})
            if not spcfg.get("quiz", True):
                return [], [], None
            n = spcfg.get("questions", 3)
        self.actions.notify("Vigilante", tr("Terminó la clase. Preparando tu evaluación...", "The lesson is over. Preparing your quiz..."))
        chosen = synthesis.pick_evenly(self.captures, 12)
        gen, info = synthesis.generate_quiz(self.cfg, self.lesson, self.topic, self.points, chosen,
                                                self.distractions_text(), "", n, self.subtopics())
        self.log_call(info)
        if gen is None:
            log.warning(tr("No se pudo generar la evaluación: %s", "Could not generate the quiz: %s"), info["error"])
            return [], [], None
        questions = gen["questions"]
        input_path = os.path.join(self.session.folder, "quiz_questions.json")
        output_path = os.path.join(self.session.folder, "quiz_answers.json")
        with open(input_path, "w") as f:
            json.dump(questions, f, ensure_ascii=False, indent=1)
        gui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "evaluation_gui.py")
        subprocess.run(["/usr/bin/python3", gui, "questions", input_path, output_path])
        answers = []
        if os.path.exists(output_path):
            with open(output_path) as f:
                answers = json.load(f)
        if len([r for r in answers if r]) == 0:
            self.session.add_event("cheat", reason=tr("cerró la evaluación sin responder", "closed the quiz without answering"))
            self.stats["cheats"] = self.stats["cheats"] + 1

        summary = tr("concentrado %s; distracciones: %s", "focused %s; distractions: %s") % (
            report.focus_percent_text(self.stats), "; ".join(self.distractions_text()) or tr("ninguna", "none"))
        grading, info = synthesis.grade(self.cfg, self.lesson, questions, answers, summary, self.typical_distractions())
        self.log_call(info)
        if grading is None:
            log.warning(tr("No se pudo corregir: %s", "Could not grade: %s"), info["error"])
            return questions, answers, None

        # Remember his typical distractions for the next classes
        with open(os.path.join(self.base_folder, "typical_distractions.txt"), "w") as f:
            f.write(grading["typical_distractions"])

        detail = []
        i = 0
        while i < len(questions):
            r = grading["results"][i] if i < len(grading["results"]) else {"score": 0, "explanation": ""}
            detail.append({"statement": questions[i]["statement"],
                            "answer": answers[i] if i < len(answers) else "",
                            "score": r["score"], "explanation": r["explanation"]})
            i = i + 1
        path = os.path.join(self.session.folder, "quiz_result.json")
        with open(path, "w") as f:
            json.dump({"grade": grading["grade"], "grade_comment": grading["grade_comment"],
                       "patterns_comment": grading["patterns_comment"], "detail": detail},
                      f, ensure_ascii=False, indent=1)
        self.session.add_event("quiz", grade=grading["grade"])
        subprocess.Popen(["/usr/bin/python3", gui, "result", path], start_new_session=True)
        return questions, answers, grading

    def step(self, tick, camera_every):
        """One tick of the watcher (level 0 + reviews + level 3)."""
        windows = self.level0_windows()

        # Camera pixel checks every few ticks (not while a review is being prepared)
        self.tick = self.tick + 1
        if self.camera is not None and self.tick % camera_every == 0 and self.future is None:
            self.level0_camera()

        self.punishments.update_reset()

        # Level 3: class captures and periodic topic summary (background)
        if time.time() - self.last_slide > self.capture_every:
            self.last_slide = time.time()
            self.capture_lesson()
        if self.synthesis_future is not None:
            if self.synthesis_future.done():
                self.finish_synthesis()
        elif time.time() - self.last_synthesis > self.synthesis_every:
            self.last_synthesis = time.time()
            self.launch_synthesis()

        if self.future is not None:
            if self.future.done():
                result, calls = self.future.result()
                self.future = None
                self.finish_review(result, calls)
                self.job = None
        elif time.time() >= self.next_review:
            job = self.prepare_review(windows)
            if job is not None:
                self.job = job
                self.future = self.pool.submit(review.run_review, self.cfg, job["ctx"],
                                               job["screen"], job["camera"], False,
                                               job["evidence"])
        time.sleep(tick)

    # ------------------------------------------------------------------ loop
    def run(self):
        log.info(tr("Clase: %s (hasta %s). Carpeta: %s", "Lesson: %s (until %s). Folder: %s"), self.lesson["subject"],
                 self.end_time.strftime("%H:%M"), self.session.folder)
        self.session.add_event("start", subject=self.lesson["subject"], test=self.test_mode)
        self.actions.notify("Vigilante", tr("Empieza %s. Te estoy mirando.", "%s starts. I am watching you.") % self.lesson["subject"])
        tick = self.cfg["general"]["tick_seconds"]
        # Study sessions: camera open, sample every few seconds. Classes: open/close, less often.
        sampling = self.cfg["camera"].get("sample_seconds", 3)
        if self.origin != "superproductivity":
            sampling = self.cfg["camera"].get("sample_seconds_lesson", 10)
        camera_every = max(1, round(sampling / tick))

        # Study session: ask how long he commits to study
        if self.origin == "superproductivity":
            choice = self.initial_plan
            if choice is None:
                choice = planmod.request_from_app()
            if choice is None:
                choice = planmod.ask("start", self.lesson["subject"])
            if choice is None or choice.get("type") == "finish":
                choice = {"type": "pomodoro", "count": 1}
                log.info(tr("Sin respuesta: uso 1 pomodoro", "No answer: using 1 pomodoro"))
            self.plan = planmod.Plan(choice, self.cfg)
            log.info(tr("Plan: %s %s", "Plan: %s %s"), planmod.describe(choice), self.plan.blocks)
            self.session.add_event("plan", plan=planmod.describe(choice))
            self.next_review = time.time() + 10
        last_t = time.time()

        while True:
            if datetime.datetime.now() >= self.end_time:
                break
            if STOP["requested"]:
                self.stopped = True
                self.sp_end = tr("detenido por el usuario", "stopped by the user")
                log.warning(tr("Detenido por el usuario", "Stopped by the user"))
                self.session.add_event("system", what="stopped_by_user")
                break

            # Study session driven by Super Productivity: follow its state
            active = True
            if self.origin == "superproductivity":
                active = self.follow_sp()
                if active is None:
                    break
            # Follow the study plan (only time while not paused in SP counts)
            now_t = time.time()
            step_t = now_t - last_t
            last_t = now_t
            if self.plan is not None:
                # Checked also during SP breaks (the last pomodoro ends right into a break).
                # A focus block only counts while SP lets us watch; a break block runs on the
                # wall clock (pausing SP during our break must not freeze the break)
                time_counted = 0.0
                if self.plan.block_kind() == "break":
                    time_counted = step_t
                    active = False
                else:
                    if active:
                        time_counted = step_t
                if not self.follow_plan(time_counted):
                    break

            self.publish_state(active)
            if not active:
                time.sleep(tick)
            else:
                self.step(tick, camera_every)

        # Wait for a review still running, so its photo is deleted
        if self.future is not None:
            result, calls = self.future.result()
            self.finish_review(result, calls)
        self.pool.shutdown()
        if self.synthesis_future is not None:
            self.finish_synthesis()
        self.synthesis_pool.shutdown()
        if self.camera is not None:
            self.camera.close()
        self.finish()

    def finish(self):
        self.stats["sp_end"] = self.sp_end
        self.stats["extended_breaks"] = self.extended_breaks
        self.stats["music_seen"] = self.music_seen
        if self.plan is not None:
            self.stats["plan"] = planmod.describe(self.plan.choice)
            self.stats["plan_summary"] = self.plan.summary()
            self.stats["plan_done"] = self.plan_done
        self.session.add_event("end", origin=self.origin, sp_end=self.sp_end)
        # Last summary with the captures the periodic one did not see.
        # Run directly (the background pool is already shut down). Skipped if there
        # is no quiz, since only the quiz needs it (saves one Sonnet call).
        has_quiz = True
        if self.origin == "superproductivity":
            has_quiz = self.cfg.get("superproductivity", {}).get("quiz", True)
        if has_quiz and not self.stopped and self.captures_synthesized < len(self.captures):
            new_captures = synthesis.pick_evenly(self.captures[self.captures_synthesized:], 6)
            self.captures_synthesized = len(self.captures)
            log.info(tr("Síntesis final con %d capturas", "Final synthesis with %d captures"), len(new_captures))
            res, info = synthesis.update_topic(self.cfg, self.lesson, self.topic, self.points, new_captures)
            self.log_call(info)
            if res is not None:
                self.topic = res["topic"]
                self.points = res["key_points"]
                self.session.add_event("synthesis", topic=self.topic, points=self.points)
        if self.stopped:
            questions, answers, grading = [], [], None
        else:
            questions, answers, grading = self.run_quiz()
        shutil.rmtree(self.session.tmp, ignore_errors=True)
        if not self.stopped:
            self.stats["allocation"] = self.split_general()
        # End-of-session audit: Opus (app switch) or Sonnet reviews everything and tunes the system
        if self.cfg["general"].get("audit", True) and preference("audit", True):
            audit_text, audit_info = audit.audit(self.cfg, self.session, self.stats, self.captures_folder,
                                                    preference("audit_opus", False))
            if audit_info is not None:
                self.log_call(audit_info)
            self.stats["audit"] = audit_text
        report_path = report.generate(self.session, self.stats, self.topic, self.points,
                                   questions, grading, answers)
        log.info(tr("Reporte: %s", "Report: %s"), report_path)
        path = os.path.join(self.session.folder, "stats.json")
        with open(path, "w") as f:
            json.dump(self.stats, f, indent=2, ensure_ascii=False)
        pct = report.focus_percent_text(self.stats)
        log.info(tr("Fin. Concentrado %s. Revisiones %d, salteos %d, llamadas %s, trampas %d.",
                 "End. Focused %s. Reviews %d, skips %d, calls %s, cheats %d."),
                 pct, self.stats["reviews"], self.stats["skips"], self.stats["calls"],
                 self.stats["cheats"])
        self.actions.notify("Vigilante", tr("Terminó: %s. Concentrado %s.", "Finished: %s. Focused %s.") % (self.lesson["subject"], pct))


def main():
    p = argparse.ArgumentParser(prog="vigilante")
    p.add_argument("--config", help=tr("ruta de config.toml", "path to config.toml"))
    p.add_argument("--test", action="store_true", help=tr("simula una clase corta, sin castigos fuertes", "simulate a short lesson, without strong punishments"))
    p.add_argument("--minutes", "--minutos", dest="minutes", type=int, default=5,
                   help=tr("duración de la clase de prueba", "duration of the test lesson"))
    p.add_argument("--punishments", "--castigos", dest="punishments", action="store_true",
                   help=tr("en --test, aplicar castigos reales", "in --test, apply real punishments"))
    p.add_argument("--sp-only", "--solo-sp", dest="sp_only", action="store_true",
                   help=tr("solo sesiones de foco de Super Productivity (ignora el horario)",
                           "only Super Productivity focus sessions (ignore the schedule)"))
    p.add_argument("--no-punishments", "--sin-castigos", dest="no_punishments", action="store_true",
                   help=tr("castigos fuertes simulados (para probar)", "simulated strong punishments (for testing)"))
    p.add_argument("--lesson", "--clase", dest="lesson",
                   help=tr("empezar YA una clase con esta materia (modo clase virtual)",
                           "start a lesson with this subject RIGHT NOW (virtual lesson mode)"))
    p.add_argument("--description", "--descripcion", dest="description", default="",
                   help=tr("con --clase: de qué trata la materia", "with --lesson: what the subject is about"))
    p.add_argument("--plan", help=tr('con --solo-sp: plan ya elegido, ej {"type":"pomodoro","count":2}',
                                    'with --sp-only: already chosen plan, e.g. {"type":"pomodoro","count":2}'))
    p.add_argument("--once", "--una-vez", dest="once", action="store_true",
                   help=tr("terminar después de una sesión", "finish after one session"))
    a = p.parse_args()
    cfg = cfgmod.load(a.config)
    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)

    if a.lesson:
        # Virtual class started from the app: now, for --minutos
        lesson = cfgmod.test_lesson(a.minutes)
        lesson["subject"] = a.lesson
        lesson["description"] = a.description or tr("Clase virtual por Google Meet.", "Virtual lesson on Google Meet.")
        for c in cfg.get("lessons", []):
            if c["subject"] == a.lesson:
                lesson["description"] = c.get("description", lesson["description"])
                if c.get("quiz_model"):
                    lesson["quiz_model"] = c["quiz_model"]
        Watcher(cfg, lesson, False, not a.no_punishments).run()
        write_state({"state": "finished"})
        return
    plan_cli = None
    if a.plan:
        # Old Spanish plans ({"tipo": ...}) are accepted too
        plan_cli = compat.upgrade(json.loads(a.plan))

    if a.test:
        lesson = cfgmod.test_lesson(a.minutes)
        Watcher(cfg, lesson, True, a.punishments).run()
        return

    # Real mode: wait for a class from the schedule or a Super Productivity focus session
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)-10s %(message)s")
    spcfg = cfg.get("superproductivity", {})
    use_sp = spcfg.get("enabled", False) or a.sp_only
    log.info(tr("Esperando: %d clases en el horario%s", "Waiting: %d lessons in the schedule%s"), len(cfg.get("lessons", [])),
             tr(", y sesiones de foco de Super Productivity", ", and Super Productivity focus sessions") if use_sp else "")
    real = not a.no_punishments
    # Only a play/focus that starts AFTER the watcher is launched counts (so "Detener" + relaunch
    # does not resume the same session). Updated when each session ends.
    last_end = time.time() * 1000
    while True:
        lesson = None
        if not a.sp_only:
            lesson = cfgmod.current_lesson(cfg)
        if lesson is None and use_sp:
            mode, minutes, limit, state = sp.watch_state(cfg)
            # Do not restart on the same tracking/focus that just ended: it needs a new play or focus
            is_new = max(state.get("tracking_since") or 0, state.get("focus_since") or 0) > last_end \
                if state else False
            if mode == "watch" and is_new and sp.counts_for_session(cfg, state.get("task")):
                lesson = sp.lesson_from_task(state.get("task"), state.get("duration_min"))
                log.info(tr("Super Productivity: empieza a vigilar (%s)", "Super Productivity: starting to watch (%s)"), lesson["subject"])
        if STOP["requested"]:
            break
        if lesson is not None:
            Watcher(cfg, lesson, False, real, plan_cli).run()
            plan_cli = None
            last_end = time.time() * 1000
            if a.once or STOP["requested"]:
                break
            # Do not restart right away on the same SP state
            time.sleep(5)
        else:
            write_state({"state": "waiting", "mode": "superproductivity" if a.sp_only else "schedule"})
            time.sleep(5)
    write_state({"state": "finished"})


if __name__ == "__main__":
    main()
