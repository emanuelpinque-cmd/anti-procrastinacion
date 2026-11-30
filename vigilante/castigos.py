"""Progressive punishment.

  1st time : popup (orange) + notification
  2nd time : popup (red) + close the culprit: Ctrl+W if it is the browser,
             close the window if it is another app
  3rd+     : popup (red, shaking) + sound + browser: Ctrl+W again /
             other app: kill the process (only if Sonnet confirmed it
             or it is a blacklisted app)
Apps in listas.nunca_matar (terminal, editors) only get the popup.
The counter goes down by 1 every `reset_minutos` of continuous focus.
"""

import logging
import time

log = logging.getLogger("castigos")

TITULOS = {1: "TE ESTOY VIENDO", 2: "SEGUNDA VEZ", 3: "BASTA"}


class Castigos:
    def __init__(self, cfg, acciones, sesion):
        self.acciones = acciones
        self.sesion = sesion
        self.reset_segundos = cfg["castigos"]["reset_minutos"] * 60
        self.reincidencias = 0
        self.ultima_distraccion = time.time()

    def actualizar_reset(self):
        """Call on every tick: lower the counter after a long focused stretch."""
        if self.reincidencias > 0 and time.time() - self.ultima_distraccion > self.reset_segundos:
            self.reincidencias = self.reincidencias - 1
            self.ultima_distraccion = time.time()
            log.info("Buen rato concentrado: reincidencias bajan a %d", self.reincidencias)
            self.sesion.evento("reset", reincidencias=self.reincidencias)

    def aplicar(self, culpable, mensaje, origen, confirmado_fuerte):
        """Apply the next step of the ladder.

        culpable: window dict to act on, or None (phone, absent: nothing to close).
        origen: "nivel0" or the model name.
        confirmado_fuerte: True if a kill is allowed (Sonnet confirmed or blacklist).
        Returns the action description.
        """
        self.reincidencias = self.reincidencias + 1
        self.ultima_distraccion = time.time()
        n = self.reincidencias
        if not mensaje:
            mensaje = "Volvé a la clase."
        a = self.acciones

        accion = "popup"
        if culpable is not None and a.protegida(culpable):
            # Terminal, editor...: never closed or killed, only the popup
            culpable = None
            accion = "popup (app protegida)"

        if n == 1:
            a.popup(1, TITULOS[1], mensaje)
        elif n == 2 or not confirmado_fuerte:
            if culpable is not None:
                if a.es_navegador(culpable):
                    accion = a.cerrar_pestana(culpable)
                else:
                    accion = a.cerrar_ventana(culpable)
            a.popup(2, TITULOS[2] if n == 2 else TITULOS[3], mensaje)
        else:
            if culpable is not None:
                if a.es_navegador(culpable):
                    # Never kill the browser: Meet is there
                    accion = a.cerrar_pestana(culpable)
                else:
                    accion = a.matar(culpable)
            a.popup(3, TITULOS[3], mensaje)
            a.sonar()
        a.notificar("Vigilante (%da vez)" % n, mensaje, urgente=n >= 2)

        titulo = ""
        clase = ""
        if culpable is not None:
            titulo = culpable["titulo"]
            clase = culpable["clase"]
        log.warning("Castigo #%d (%s): %s %s", n, origen, accion, titulo[:60])
        self.sesion.evento("accion", reincidencia=n, origen=origen, accion=accion,
                           ventana=clase, titulo=titulo, mensaje=mensaje)
        return accion
