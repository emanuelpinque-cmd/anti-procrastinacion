"""Actions on the desktop: notify, popup, close tab, close window, kill process.

Hyprland 0.56 with Lua config: dispatchers use the Lua syntax, e.g.
    hyprctl dispatch 'hl.dsp.window.close({ window = "address:0x..." })'

Safety rules:
  - The browser is never killed (Meet lives there): only Ctrl+W on that window.
  - Apps in listas.nunca_matar (terminal, editors...) only get the popup.
  - In test mode close/kill are only logged unless castigos_reales=True.
"""

import json
import logging
import os
import signal
import subprocess

from . import pantalla

log = logging.getLogger("acciones")

POPUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "popup.py")
NAVEGADORES = ("chrome", "chromium", "firefox", "brave", "vivaldi", "opera", "msedge")


def _dispatch(lua):
    r = subprocess.run(["hyprctl", "dispatch", lua], capture_output=True, text=True, timeout=5)
    ok = r.stdout.strip() == "ok"
    if not ok:
        log.warning("hyprctl dispatch falló: %s -> %s", lua, r.stdout.strip()[:200])
    return ok


class Acciones:
    def __init__(self, cfg, castigos_reales=True):
        self.cfg = cfg
        self.castigos_reales = castigos_reales
        self.sonido = cfg.get("castigos", {}).get("sonido", "")
        self.nunca_matar = [a.lower() for a in cfg["listas"].get("nunca_matar", [])]
        self.ultimo_popup = None  # process of the popup on screen (replaced by the next one)
        # A tab whose title has any of these is never closed (Meet lives in Chrome)
        self.titulos_intocables = ["meet"] + [t.lower() for t in cfg["listas"].get("titulos_permitidos", [])]

    def notificar(self, titulo, mensaje, urgente=False):
        nivel = "critical" if urgente else "normal"
        # Fire and forget: if the notification service hangs, the watcher must not wait
        try:
            subprocess.Popen(["notify-send", "-a", "Vigilante", "-u", nivel, titulo, mensaje],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            log.warning("notify-send falló: %s", e)

    def popup(self, nivel, titulo, mensaje):
        """Big pinned window. System python3 because its Tk has real fonts.
        A new popup replaces the previous one, so they do not pile up."""
        if self.ultimo_popup is not None and self.ultimo_popup.poll() is None:
            self.ultimo_popup.terminate()
        self.ultimo_popup = subprocess.Popen(["/usr/bin/python3", POPUP, str(nivel), titulo, mensaje],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             start_new_session=True)

    def sonar(self):
        if self.sonido and os.path.exists(self.sonido):
            subprocess.Popen(["pw-play", self.sonido], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def es_navegador(self, ventana):
        clase = ventana["clase"].lower()
        for n in NAVEGADORES:
            if n in clase:
                return True
        return False

    def protegida(self, ventana):
        clase = ventana["clase"].lower()
        for a in self.nunca_matar:
            if a in clase:
                return True
        return False

    def titulo_actual(self, direccion):
        """Read the window title again right now (the user may have switched tabs)."""
        try:
            out = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=5).stdout
            for c in json.loads(out):
                if c.get("address") == direccion:
                    return c.get("title", "")
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
            pass
        return None

    def cerrar_pestana(self, ventana):
        """Ctrl+W sent straight to that browser window (it does not need focus).

        Safety: right before sending it, re-read the title. If the tab changed
        since the review, or it is Meet / an allowed page, do NOT close anything.
        """
        actual = self.titulo_actual(ventana["direccion"])
        if actual is None:
            return "no cerré: la ventana ya no existe"
        for t in self.titulos_intocables:
            if t in actual.lower():
                log.info("No cierro: pestaña protegida %r", actual[:60])
                return "no cerré: pestaña protegida"
        if actual != ventana["titulo"]:
            # Scrolling Shorts changes the title on every video: if it is still
            # YouTube or a blacklisted page, it is the same distraction -> close it.
            clas = pantalla.clasificar(self.cfg, {"clase": ventana["clase"], "titulo": actual})
            if clas != "sospechosa" and clas != "prohibida":
                log.info("No cierro: la pestaña cambió (%r -> %r)", ventana["titulo"][:50], actual[:50])
                return "no cerré: cambió de pestaña"
        if not self.castigos_reales:
            log.info("[simulado] Ctrl+W en %s", ventana["titulo"])
            return "simulado: cerrar pestaña"
        _dispatch('hl.dsp.send_shortcut({ mods = "CTRL", key = "W", window = "address:%s" })'
                  % ventana["direccion"])
        return "cerrar pestaña"

    def cerrar_ventana(self, ventana):
        if not self.castigos_reales:
            log.info("[simulado] cerrar ventana %s", ventana["clase"])
            return "simulado: cerrar ventana"
        _dispatch('hl.dsp.window.close({ window = "address:%s" })' % ventana["direccion"])
        return "cerrar ventana"

    def matar(self, ventana):
        if not self.castigos_reales:
            log.info("[simulado] kill pid %s (%s)", ventana["pid"], ventana["clase"])
            return "simulado: matar proceso"
        pid = ventana["pid"]
        if pid and pid != os.getpid():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError as e:
                log.warning("no pude matar %s: %s", pid, e)
        return "matar proceso"
