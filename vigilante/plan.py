"""Study plan: how long he committed to study (asked with a popup at the start).

A plan is a list of blocks: [("foco", 25), ("descanso", 5), ("foco", 25)].
  - pomodoro N : N focus blocks with short breaks (long break every 4)
  - flow M     : one focus block of M minutes
The watcher follows the blocks: it watches in "foco", not in "descanso". Only
watched (active) time counts, so SP pauses freeze the plan.
"""

import json
import logging
import os
import subprocess

log = logging.getLogger("plan")

GUI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan_gui.py")


def bloques(eleccion, cfg):
    pcfg = cfg.get("plan", {})
    foco = pcfg.get("pomodoro_minutos", 25)
    corto = pcfg.get("descanso_minutos", 5)
    largo = pcfg.get("descanso_largo_minutos", 15)
    lista = []
    if eleccion["tipo"] == "pomodoro":
        n = eleccion["cantidad"]
        i = 1
        while i <= n:
            lista.append(["foco", foco])
            if i < n:
                if i % 4 == 0:
                    lista.append(["descanso", largo])
                else:
                    lista.append(["descanso", corto])
            i = i + 1
    else:
        lista.append(["foco", eleccion["minutos"]])
    return lista


def describir(eleccion):
    if eleccion["tipo"] == "pomodoro":
        n = eleccion["cantidad"]
        return "%d pomodoro%s" % (n, "" if n == 1 else "s")
    return "flow de %d min" % eleccion["minutos"]


PEDIDO = os.path.expanduser("~/.local/state/vigilante/plan_pedido.json")


def pedido_de_la_app(max_segundos=180):
    """Plan chosen in the app right before starting the task (then no popup). Used once."""
    try:
        with open(PEDIDO) as f:
            d = json.load(f)
        os.remove(PEDIDO)
    except (OSError, json.JSONDecodeError):
        return None
    import time
    if time.time() - d.get("ts", 0) > max_segundos:
        return None
    return d.get("plan")


def preguntar(modo, tarea, hecho="", espera=180):
    """Show the popup. Returns the choice dict, or None (no answer in time)."""
    args = ["/usr/bin/python3", GUI, modo, tarea]
    if hecho:
        args.append(hecho)
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=espera)
    except subprocess.TimeoutExpired:
        log.warning("No elegiste plan en %d s", espera)
        return None
    linea = r.stdout.strip()
    if not linea:
        return None
    try:
        return json.loads(linea.splitlines()[-1])
    except json.JSONDecodeError:
        return None


class Plan:
    """Follows the blocks with the active (watched) time."""

    def __init__(self, eleccion, cfg):
        self.eleccion = eleccion
        self.bloques = bloques(eleccion, cfg)
        self.idx = 0
        self.transcurrido = 0.0      # seconds spent in the current block
        self.foco_total = 0.0        # focus seconds done (all plans of the session)
        self.foco_comprometido = 0.0 # focus seconds promised (all plans of the session)
        # Sync with SP's own focus timer: count the sessions SP completes
        self.base_sp = None          # SP "sesiones_completas" when we started following it
        self.hechas_sp = 0
        self.objetivo_sp = self.sesiones_de(eleccion)
        for b in self.bloques:
            if b[0] == "foco":
                self.foco_comprometido = self.foco_comprometido + b[1] * 60

    def sesiones_de(self, eleccion):
        """How many SP focus sessions this choice means (N pomodoros, or 1 countdown)."""
        if eleccion["tipo"] == "pomodoro":
            return eleccion["cantidad"]
        return 1

    def extender(self, eleccion, cfg):
        """He chose to continue: append a new plan."""
        self.objetivo_sp = self.objetivo_sp + self.sesiones_de(eleccion)
        self.eleccion = eleccion
        self.bloques = bloques(eleccion, cfg)
        self.idx = 0
        self.transcurrido = 0.0
        for b in self.bloques:
            if b[0] == "foco":
                self.foco_comprometido = self.foco_comprometido + b[1] * 60

    def tipo(self):
        return self.bloques[self.idx][0]

    def numero_foco(self):
        """(n, total) of focus blocks: 'pomodoro 2 of 4'."""
        n = 0
        total = 0
        i = 0
        while i < len(self.bloques):
            if self.bloques[i][0] == "foco":
                total = total + 1
                if i <= self.idx:
                    n = n + 1
            i = i + 1
        return n, total

    def restante_min(self):
        return max(0, self.bloques[self.idx][1] - self.transcurrido / 60.0)

    def avanzar(self, segundos):
        """Add time. Returns "sigue", "cambio" (moved to the next block) or "fin" (plan done)."""
        self.transcurrido = self.transcurrido + segundos
        if self.tipo() == "foco":
            self.foco_total = self.foco_total + segundos
        if self.transcurrido < self.bloques[self.idx][1] * 60:
            return "sigue"
        self.idx = self.idx + 1
        self.transcurrido = 0.0
        if self.idx >= len(self.bloques):
            self.idx = len(self.bloques) - 1
            return "fin"
        return "cambio"

    def saltar_descanso(self):
        """SP focus mode is driving the breaks: skip our own break block."""
        if self.tipo() == "descanso" and self.idx + 1 < len(self.bloques):
            self.idx = self.idx + 1
            self.transcurrido = 0.0

    def contexto(self):
        if self.base_sp is not None:
            return ("Plan que se comprometió a cumplir: %s. Va por la sesión %d de %d del timer de "
                    "Super Productivity." % (describir(self.eleccion), min(self.hechas_sp + 1, self.objetivo_sp),
                                             self.objetivo_sp))
        n, total = self.numero_foco()
        if self.eleccion["tipo"] == "pomodoro":
            donde = "pomodoro %d de %d" % (n, total)
        else:
            donde = "bloque de flow"
        return "Plan que se comprometió a cumplir: %s. Va por el %s (%s); le quedan %d min de este bloque." % (
            describir(self.eleccion), donde, self.tipo(), round(self.restante_min()))

    def resumen(self):
        return "hizo %d de %d min de foco comprometidos" % (round(self.foco_total / 60),
                                                            round(self.foco_comprometido / 60))
