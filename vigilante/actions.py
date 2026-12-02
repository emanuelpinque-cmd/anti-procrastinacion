"""Actions on the desktop: notify, popup, close tab, close window, kill process.

Hyprland 0.56 with Lua config: dispatchers use the Lua syntax, e.g.
    hyprctl dispatch 'hl.dsp.window.close({ window = "address:0x..." })'

Safety rules:
  - The browser is never killed (Meet lives there): only Ctrl+W on that window.
  - Apps in lists.never_kill (terminal, editors...) only get the popup.
  - In test mode close/kill are only logged unless real_punishments=True.
"""

import json
import logging
import os
import re
import signal
import subprocess

from . import screen
from .i18n import language, tr

log = logging.getLogger("actions")

POPUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "popup.py")
# Persisted "action" strings are English; this maps them back to the Spanish text for display
_ACTION_ES = {
    "popup (protected app)": "popup (app protegida)",
    "close tab": "cerrar pestaña",
    "close window": "cerrar ventana",
    "kill process": "matar proceso",
    "notification": "notificación",
    "did not close: the window no longer exists": "no cerré: la ventana ya no existe",
    "did not close: protected tab": "no cerré: pestaña protegida",
    "did not close: the tab changed": "no cerré: cambió de pestaña",
}


def action_text(action):
    """Text of a persisted action string for the user (English as stored, Spanish if language is "es")."""
    if language() != "es":
        return action
    if action.startswith("simulated: "):
        return "simulado: " + _ACTION_ES.get(action[len("simulated: "):], action[len("simulated: "):])
    m = re.match(r"^music warning \(time (\d+)\)$", action)
    if m:
        return "advertencia música (%sa vez)" % m.group(1)
    return _ACTION_ES.get(action, action)


BROWSERS = ("chrome", "chromium", "firefox", "brave", "vivaldi", "opera", "msedge")


def _dispatch(lua):
    r = subprocess.run(["hyprctl", "dispatch", lua], capture_output=True, text=True, timeout=5)
    ok = r.stdout.strip() == "ok"
    if not ok:
        log.warning(tr("hyprctl dispatch falló: %s -> %s", "hyprctl dispatch failed: %s -> %s"), lua, r.stdout.strip()[:200])
    return ok


class Actions:
    def __init__(self, cfg, real_punishments=True):
        self.cfg = cfg
        self.real_punishments = real_punishments
        self.sound = cfg.get("punishments", {}).get("sound", "")
        self.never_kill = [a.lower() for a in cfg["lists"].get("never_kill", [])]
        self.last_popup = None  # process of the popup on screen (replaced by the next one)
        # A tab whose title has any of these is never closed (Meet lives in Chrome)
        self.untouchable_titles = ["meet"] + [t.lower() for t in cfg["lists"].get("allowed_titles", [])]

    def notify(self, title, message, urgent=False):
        level = "critical" if urgent else "normal"
        # Fire and forget: if the notification service hangs, the watcher must not wait
        try:
            subprocess.Popen(["notify-send", "-a", "Vigilante", "-u", level, title, message],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            log.warning(tr("notify-send falló: %s", "notify-send failed: %s"), e)

    def popup(self, level, title, message):
        """Big pinned window. System python3 because its Tk has real fonts.
        A new popup replaces the previous one, so they do not pile up."""
        if self.last_popup is not None and self.last_popup.poll() is None:
            self.last_popup.terminate()
        self.last_popup = subprocess.Popen(["/usr/bin/python3", POPUP, str(level), title, message],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             start_new_session=True)

    def play_sound(self):
        if self.sound and os.path.exists(self.sound):
            subprocess.Popen(["pw-play", self.sound], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def is_browser(self, window):
        window_class = window["window_class"].lower()
        for n in BROWSERS:
            if n in window_class:
                return True
        return False

    def is_protected(self, window):
        window_class = window["window_class"].lower()
        for a in self.never_kill:
            if a in window_class:
                return True
        return False

    def current_title(self, address):
        """Read the window title again right now (the user may have switched tabs)."""
        try:
            out = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=5).stdout
            for c in json.loads(out):
                if c.get("address") == address:
                    return c.get("title", "")
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
            pass
        return None

    def close_tab(self, window):
        """Ctrl+W sent straight to that browser window (it does not need focus).

        Safety: right before sending it, re-read the title. If the tab changed
        since the review, or it is Meet / an allowed page, do NOT close anything.
        """
        current = self.current_title(window["address"])
        if current is None:
            return "did not close: the window no longer exists"
        for t in self.untouchable_titles:
            if t in current.lower():
                log.info(tr("No cierro: pestaña protegida %r", "Not closing: protected tab %r"), current[:60])
                return "did not close: protected tab"
        if current != window["title"]:
            # Scrolling Shorts changes the title on every video: if it is still
            # YouTube or a blacklisted page, it is the same distraction -> close it.
            classification = screen.classify_window(self.cfg, {"window_class": window["window_class"], "title": current})
            if classification != "suspicious" and classification != "forbidden":
                log.info(tr("No cierro: la pestaña cambió (%r -> %r)", "Not closing: the tab changed (%r -> %r)"), window["title"][:50], current[:50])
                return "did not close: the tab changed"
        if not self.real_punishments:
            log.info(tr("[simulado] Ctrl+W en %s", "[simulated] Ctrl+W on %s"), window["title"])
            return "simulated: close tab"
        _dispatch('hl.dsp.send_shortcut({ mods = "CTRL", key = "W", window = "address:%s" })'
                  % window["address"])
        return "close tab"

    def close_window(self, window):
        if not self.real_punishments:
            log.info(tr("[simulado] cerrar ventana %s", "[simulated] close window %s"), window["window_class"])
            return "simulated: close window"
        _dispatch('hl.dsp.window.close({ window = "address:%s" })' % window["address"])
        return "close window"

    def kill(self, window):
        if not self.real_punishments:
            log.info(tr("[simulado] kill pid %s (%s)", "[simulated] kill pid %s (%s)"), window["pid"], window["window_class"])
            return "simulated: kill process"
        pid = window["pid"]
        if pid and pid != os.getpid():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError as e:
                log.warning(tr("no pude matar %s: %s", "could not kill %s: %s"), pid, e)
        return "kill process"
