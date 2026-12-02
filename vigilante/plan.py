"""Study plan: how long he committed to study (asked with a popup at the start).

A plan is a list of blocks: [("focus", 25), ("break", 5), ("focus", 25)].
  - pomodoro N : N focus blocks with short breaks (long break every 4)
  - flow M     : one focus block of M minutes
The watcher follows the blocks: it watches in "focus", not in "break". Only
watched (active) time counts in "focus", so SP pauses freeze it; "break" runs on the wall clock.

A choice is {"type": "pomodoro", "count": N} | {"type": "flow", "minutes": M} | {"type": "finish"}.
"""

import json
import logging
import os
import subprocess

from . import compat
from .i18n import tr

log = logging.getLogger("plan")

GUI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan_gui.py")


def blocks(choice, cfg):
    pcfg = cfg.get("plan", {})
    focus = pcfg.get("pomodoro_minutes", 25)
    short = pcfg.get("break_minutes", 5)
    long_break = pcfg.get("long_break_minutes", 15)
    result = []
    if choice["type"] == "pomodoro":
        n = choice["count"]
        i = 1
        while i <= n:
            result.append(["focus", focus])
            if i < n:
                if i % 4 == 0:
                    result.append(["break", long_break])
                else:
                    result.append(["break", short])
            i = i + 1
    else:
        result.append(["focus", choice["minutes"]])
    return result


def describe(choice):
    if choice["type"] == "pomodoro":
        n = choice["count"]
        return tr("%d pomodoro%s", "%d pomodoro%s") % (n, "" if n == 1 else "s")
    return tr("flow de %d min", "%d min flow") % choice["minutes"]


REQUEST_FILE = os.path.expanduser("~/.local/state/vigilante/plan_request.json")


def request_from_app(max_seconds=180):
    """Plan chosen in the app right before starting the task (then no popup). Used once."""
    # The request may still be in the old file name (plan_pedido.json): consume the one that exists
    path = compat.find(os.path.dirname(REQUEST_FILE), os.path.basename(REQUEST_FILE))
    d = compat.read_json(path, None)
    if d is None:
        return None
    try:
        os.remove(path)
    except OSError:
        return None
    import time
    if time.time() - d.get("ts", 0) > max_seconds:
        return None
    return d.get("plan")


def ask(mode, task, done="", wait=180):
    """Show the popup. Returns the choice dict, or None (no answer in time)."""
    args = ["/usr/bin/python3", GUI, mode, task]
    if done:
        args.append(done)
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=wait)
    except subprocess.TimeoutExpired:
        log.warning(tr("No elegiste plan en %d s", "You did not pick a plan in %d s"), wait)
        return None
    line = r.stdout.strip()
    if not line:
        return None
    try:
        return compat.upgrade(json.loads(line.splitlines()[-1]))
    except json.JSONDecodeError:
        return None


class Plan:
    """Follows the blocks with the active (watched) time."""

    def __init__(self, choice, cfg):
        self.choice = choice
        self.blocks = blocks(choice, cfg)
        self.idx = 0
        self.elapsed = 0.0           # seconds spent in the current block
        self.focus_total = 0.0       # focus seconds done (all plans of the session)
        self.focus_committed = 0.0   # focus seconds promised (all plans of the session)
        # Sync with SP's own focus timer: count the sessions SP completes
        self.sp_base = None          # SP "completed_sessions" when we started following it
        self.sp_done = 0
        self.sp_target = self.sessions_of(choice)
        for b in self.blocks:
            if b[0] == "focus":
                self.focus_committed = self.focus_committed + b[1] * 60

    def sessions_of(self, choice):
        """How many SP focus sessions this choice means (N pomodoros, or 1 countdown)."""
        if choice["type"] == "pomodoro":
            return choice["count"]
        return 1

    def extend(self, choice, cfg):
        """He chose to continue: append a new plan."""
        self.sp_target = self.sp_target + self.sessions_of(choice)
        self.choice = choice
        self.blocks = blocks(choice, cfg)
        self.idx = 0
        self.elapsed = 0.0
        for b in self.blocks:
            if b[0] == "focus":
                self.focus_committed = self.focus_committed + b[1] * 60

    def block_kind(self):
        return self.blocks[self.idx][0]

    def focus_number(self):
        """(n, total) of focus blocks: 'pomodoro 2 of 4'."""
        n = 0
        total = 0
        i = 0
        while i < len(self.blocks):
            if self.blocks[i][0] == "focus":
                total = total + 1
                if i <= self.idx:
                    n = n + 1
            i = i + 1
        return n, total

    def remaining_min(self):
        return max(0, self.blocks[self.idx][1] - self.elapsed / 60.0)

    def advance(self, seconds):
        """Add time. Returns "continue", "change" (moved to the next block) or "end" (plan done)."""
        self.elapsed = self.elapsed + seconds
        if self.block_kind() == "focus":
            self.focus_total = self.focus_total + seconds
        if self.elapsed < self.blocks[self.idx][1] * 60:
            return "continue"
        self.idx = self.idx + 1
        self.elapsed = 0.0
        if self.idx >= len(self.blocks):
            self.idx = len(self.blocks) - 1
            return "end"
        return "change"

    def skip_break(self):
        """SP focus mode is driving the breaks: skip our own break block."""
        if self.block_kind() == "break" and self.idx + 1 < len(self.blocks):
            self.idx = self.idx + 1
            self.elapsed = 0.0

    def context(self):
        if self.sp_base is not None:
            return tr("Plan que se comprometió a cumplir: %s. Va por la sesión %d de %d del timer de "
                      "Super Productivity.",
                      "Plan he committed to complete: %s. He is on session %d of %d of the Super "
                      "Productivity timer.") % (describe(self.choice), min(self.sp_done + 1, self.sp_target),
                                                self.sp_target)
        n, total = self.focus_number()
        if self.choice["type"] == "pomodoro":
            where = tr("pomodoro %d de %d", "pomodoro %d of %d") % (n, total)
        else:
            where = tr("bloque de flow", "flow block")
        return tr("Plan que se comprometió a cumplir: %s. Va por el %s (%s); le quedan %d min de este bloque.",
                  "Plan he committed to complete: %s. He is on the %s (%s); %d min left in this block.") % (
            describe(self.choice), where, self.block_kind(), round(self.remaining_min()))

    def summary(self):
        return tr("hizo %d de %d min de foco comprometidos",
                  "did %d of %d committed focus min") % (round(self.focus_total / 60),
                                                         round(self.focus_committed / 60))
