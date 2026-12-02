"""Actions on the desktop: notify, popup, close tab, close window, kill process.

Hyprland 0.56 with Lua config: dispatchers use the Lua syntax, e.g.
    hyprctl dispatch 'hl.dsp.window.close({ window = "address:0x..." })'

Safety rules:
  - The browser is never killed (Meet lives there): only Ctrl+W on that window.
  - Apps in listas.nunca_matar (terminal, editors...) only get the popup.
  - In test mode close/kill are only logged unless real_punishments=True.
"""

import json
import logging
import os
import signal
import subprocess

from . import screen
from .i18n import tr

log = logging.getLogger("actions")

POPUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "popup.py")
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
        self.sound = cfg.get("castigos", {}).get("sonido", "")
        self.never_kill = [a.lower() for a in cfg["listas"].get("nunca_matar", [])]
        self.last_popup = None  # process of the popup on screen (replaced by the next one)
        # A tab whose title has any of these is never closed (Meet lives in Chrome)
        self.untouchable_titles = ["meet"] + [t.lower() for t in cfg["listas"].get("titulos_permitidos", [])]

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
        window_class = window["clase"].lower()
        for n in BROWSERS:
            if n in window_class:
                return True
        return False

    def is_protected(self, window):
        window_class = window["clase"].lower()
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
        current = self.current_title(window["direccion"])
        if current is None:
            return "no cerré: la ventana ya no existe"
        for t in self.untouchable_titles:
            if t in current.lower():
                log.info(tr("No cierro: pestaña protegida %r", "Not closing: protected tab %r"), current[:60])
                return "no cerré: pestaña protegida"
        if current != window["titulo"]:
            # Scrolling Shorts changes the title on every video: if it is still
            # YouTube or a blacklisted page, it is the same distraction -> close it.
            classification = screen.classify_window(self.cfg, {"clase": window["clase"], "titulo": current})
            if classification != "sospechosa" and classification != "prohibida":
                log.info(tr("No cierro: la pestaña cambió (%r -> %r)", "Not closing: the tab changed (%r -> %r)"), window["titulo"][:50], current[:50])
                return "no cerré: cambió de pestaña"
        if not self.real_punishments:
            log.info(tr("[simulado] Ctrl+W en %s", "[simulated] Ctrl+W on %s"), window["titulo"])
            return "simulado: cerrar pestaña"
        _dispatch('hl.dsp.send_shortcut({ mods = "CTRL", key = "W", window = "address:%s" })'
                  % window["direccion"])
        return "cerrar pestaña"

    def close_window(self, window):
        if not self.real_punishments:
            log.info(tr("[simulado] cerrar ventana %s", "[simulated] close window %s"), window["clase"])
            return "simulado: cerrar ventana"
        _dispatch('hl.dsp.window.close({ window = "address:%s" })' % window["direccion"])
        return "cerrar ventana"

    def kill(self, window):
        if not self.real_punishments:
            log.info(tr("[simulado] kill pid %s (%s)", "[simulated] kill pid %s (%s)"), window["pid"], window["clase"])
            return "simulado: matar proceso"
        pid = window["pid"]
        if pid and pid != os.getpid():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError as e:
                log.warning(tr("no pude matar %s: %s", "could not kill %s: %s"), pid, e)
        return "matar proceso"
