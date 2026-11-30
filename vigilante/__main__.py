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

from . import config as cfgmod
from . import pantalla
from . import plan as planmod
from . import reporte
from . import revision
from . import sintesis
from . import sp
from . import sp_cmd
from .acciones import Acciones
from .camara import Camara
from .castigos import Castigos
from .detector import Detector, ruta_modelo_por_defecto
from . import aprendizaje
from . import auditoria
from .registro import Sesion, configurar_logs

log = logging.getLogger("vigilante")

# Set by SIGTERM/SIGINT (the app's "Detener" button): finish the session cleanly
DETENER = {"pedido": False}
ESTADO = os.path.expanduser("~/.local/state/vigilante/estado_vigilante.json")


def _pedir_detener(signum, frame):
    DETENER["pedido"] = True


def preferencia(clave, defecto):
    """Settings chosen in the app (e.g. the evaluation switch)."""
    try:
        with open(os.path.join(os.path.dirname(ESTADO), "preferencias.json")) as f:
            return json.load(f).get(clave, defecto)
    except (OSError, json.JSONDecodeError):
        return defecto


def escribir_estado(datos):
    """Small status file the app shows (what the watcher is doing right now)."""
    os.makedirs(os.path.dirname(ESTADO), exist_ok=True)
    datos["pid"] = os.getpid()
    datos["ts"] = time.time()
    tmp = ESTADO + ".tmp"
    with open(tmp, "w") as f:
        json.dump(datos, f, ensure_ascii=False)
    os.rename(tmp, ESTADO)


class Vigilante:
    def __init__(self, cfg, clase, modo_test, castigos_reales, plan_inicial=None):
        self.cfg = cfg
        self.clase = clase
        self.modo_test = modo_test
        self.fin = cfgmod.fin_de_clase(clase)
        # "horario" (class from the schedule / test) or "superproductivity" (study session)
        self.origen = clase.get("origen", "horario")
        self.en_pausa = False
        self.fin_sp = ""
        self.ultimo_recordatorio = 0.0  # last "back to work" popup
        self.recordatorios = 0          # how many in this break
        self.descansos_extendidos = 0
        self.plan = None                # study plan (only SP study sessions)
        self.plan_inicial = plan_inicial  # plan chosen in the app (then no popup)
        self.detenido = False
        self.plan_cumplido = False
        self.musica_vistas = 0          # times seen choosing music on YouTube
        self.ultima_musica = 0.0

        base = cfg["general"]["carpeta_sesiones"]
        if not os.path.isabs(base):
            base = os.path.join(cfgmod.RAIZ, base)
        self.carpeta_base = base
        self.sesion = Sesion(base, clase)
        configurar_logs(self.sesion.carpeta)

        self.acciones = Acciones(cfg, castigos_reales)
        self.castigos = Castigos(cfg, self.acciones, self.sesion)
        self.camara = None
        if cfg["camara"].get("habilitada", True):
            # Study sessions: camera kept open (samples every few seconds, no LED blinking).
            # Classes: open/close per sample so Meet can take it.
            abierta = cfg["camara"].get("mantener_abierta_estudio", True) \
                and clase.get("origen") == "superproductivity"
            self.camara = Camara(cfg["camara"], abierta)
        # Local object detector (phone / person): only a trigger, Claude decides
        self.detector = None
        dcfg = cfg.get("detector", {})
        if self.camara is not None and dcfg.get("activo", True) and os.path.exists(ruta_modelo_por_defecto()):
            self.detector = Detector(ruta_modelo_por_defecto(), dcfg.get("umbral_minimo", 0.15))
        # Learned phone filter (self-learning with Claude's labels)
        self.filtro = aprendizaje.Filtro()
        self.racha_celular = 0          # consecutive samples with a phone
        self.celular_disparado = False  # already triggered for this phone streak
        self.celular_ignorar_hasta = 0.0  # Claude said "fine" with the phone visible: ignore a while
        self.sin_persona_desde = None
        self.ausencia_disparada = False
        self.racha_persona = 0          # consecutive samples with someone (2 = really back)
        self.ultimo_local = {}          # last detector result (context for Claude)
        self.disparo_celular_pendiente = False  # the next review was triggered by a local phone
        self.foto_disparo = None        # (frame, time) where the detector saw the phone: evidence for Claude

        # Intervals (test mode uses short ones so we see several reviews in 5 min)
        iv = cfg["intervalos"]
        self.rango_min = iv["revision_min"]
        self.rango_max = iv["revision_max"]
        if modo_test:
            # Shorter safety range in tests, but long enough to see the triggers working
            self.rango_min = 60
            self.rango_max = 120
        self.extra = 0                 # added to the range while focused
        self.racha = 0                 # consecutive "concentrado"
        self.alerta_hasta = 0.0        # (kept for compatibility, no longer used for intervals)
        # Trust 0..1: drops with each fault, recovers with each "concentrado".
        # The review interval goes from alerta_min/max (trust 0) to revision_min/max (trust 1).
        self.confianza = 1.0
        self.gracia_hasta = 0.0        # after a punishment: time to close it, no new review/punishment
        self.ultimo_castigado = ""     # title of the last punished window (same incident = not punished twice)
        self.aprobadas = set()         # suspicious windows Claude already judged fine (no more triggers)
        self.proxima = time.time() + 5 # first review soon

        # Review state
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.futuro = None
        self.trabajo = None            # data of the review in progress
        self.ultimo_hash = None
        self.ultima_clave = None
        self.salteos_seguidos = 0
        self.fallas_seguidas = 0
        self.ultima_diapo = 0.0
        self.ultima_revision_t = 0.0
        self.vistas = set()            # windows Claude already saw in the last review
        self.disparadas = set()        # windows that already triggered since then
        self.motivo_disparo = ""       # why the next review was brought forward
        self.cam_disparo = False       # camera already triggered since the last review
        self.cambio_max = 0.0          # biggest camera change since the last review

        # Level 0 state
        self.tick = 0
        self.cam_ocupada = False
        self.tapada_desde = None
        self.tapada_reportada = False
        self.congeladas = 0
        self.ultimo_castigo_local = 0.0
        self.carpeta_capturas = ""
        self.aperturas_prohibidas = 0
        self.clase_ventana_anterior = ""
        self.historial = collections.deque(maxlen=5)
        self.eventos_locales = collections.deque(maxlen=5)
        self.tema = ""
        self.puntos = []

        # Level 3 (class captures + topic summary)
        self.pool_sintesis = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.futuro_sintesis = None
        self.capturas = []             # saved class captures (paths)
        self.capturas_sintetizadas = 0 # how many the last summary already saw
        self.hash_captura = None
        iv = cfg["intervalos"]
        self.cada_captura = iv["captura_diapositivas_minutos"] * 60
        self.cada_sintesis = iv["sintesis_minutos"] * 60
        if modo_test:
            self.cada_captura = 45
            self.cada_sintesis = 120
        self.ultima_sintesis = time.time()

        # Stats for the report
        self.stats = {"llamadas": {}, "tokens_in": 0, "tokens_out": 0, "revisiones": 0,
                      "salteos": 0, "fallas": 0, "veredictos": {}, "trampas": 0, "motivos": {}}

    # ------------------------------------------------------------------ helpers
    def nota_local(self, texto):
        hora = datetime.datetime.now().strftime("%H:%M")
        self.eventos_locales.append(hora + " " + texto)

    def adelantar(self, motivo):
        """Trigger: bring the next review forward (never closer than min_entre_segundos
        to the previous one, so a burst of changes does not burn tokens)."""
        dcfg = self.cfg.get("disparadores", {})
        nueva = time.time() + dcfg.get("espera_segundos", 5)
        minima = self.ultima_revision_t + dcfg.get("min_entre_segundos", 40)
        if nueva < minima:
            nueva = minima
        # Grace after a punishment: give him time to close it
        if nueva < self.gracia_hasta:
            nueva = self.gracia_hasta
        if nueva < self.proxima:
            self.proxima = nueva
            self.motivo_disparo = motivo
            log.info("Disparo: %s (revisión en %d s)", motivo, nueva - time.time())

    def bajar_confianza(self, cuanto, motivo):
        """A fault: trust goes down, a grace period starts so he can close it."""
        self.confianza = max(0.0, self.confianza - cuanto)
        gracia = self.cfg.get("confianza", {}).get("gracia_segundos", 40)
        self.gracia_hasta = time.time() + gracia
        log.info("Confianza %.2f (%s). Gracia de %d s", self.confianza, motivo, gracia)

    def subir_confianza(self):
        self.confianza = min(1.0, self.confianza + self.cfg.get("confianza", {}).get("recupera", 0.25))

    def trampa(self, motivo):
        self.stats["trampas"] = self.stats["trampas"] + 1
        log.warning("TRAMPA: %s", motivo)
        self.sesion.evento("trampa", motivo=motivo)
        self.nota_local("posible trampa: " + motivo)

    def programar(self):
        """Pick the next review time (random, adaptive)."""
        iv = self.cfg["intervalos"]
        amin = iv["alerta_min"]
        amax = iv["alerta_max"]
        if self.modo_test:
            amin = 15
            amax = 25
        # Interpolate between "alert" (trust 0) and the normal range (trust 1)
        c = self.confianza
        a = amin + (self.rango_min + self.extra - amin) * c
        b = amax + (self.rango_max + self.extra - amax) * c
        if self.fallas_seguidas >= 3:
            # Claude is failing (limit reached?): retry much later, level 0 keeps working
            a = 300
            b = 300
        espera = random.randint(int(a), int(b))
        nueva = time.time() + espera
        if nueva < self.gracia_hasta:
            nueva = self.gracia_hasta
            espera = int(nueva - time.time())
        if self.motivo_disparo != "" and self.proxima < nueva:
            # A trigger fired while Claude was reviewing: keep it
            log.info("Próxima revisión: disparada (%s)", self.motivo_disparo)
        else:
            self.proxima = nueva
            log.info("Próxima revisión en %d s", espera)

    def tipicas(self):
        ruta = os.path.join(self.carpeta_base, "distracciones_tipicas.txt")
        if os.path.exists(ruta):
            with open(ruta) as f:
                return f.read().strip()[:500]
        return ""

    # ------------------------------------------------------------------ level 0
    def nivel0_ventana(self):
        """Check every visible window against the lists. Returns the visible list."""
        ventanas = pantalla.ventanas_visibles()
        claves = ""
        for v in ventanas:
            v["clasificacion"] = pantalla.clasificar(self.cfg, v)
            claves = claves + v["clase"] + v["titulo"]
        cambio = claves != self.clase_ventana_anterior
        self.clase_ventana_anterior = claves

        for v in ventanas:
            if v["clasificacion"] == "prohibida":
                # Cooldown so we do not punish the same thing on every tick
                gracia = self.cfg.get("confianza", {}).get("gracia_segundos", 40)
                if time.time() - self.ultimo_castigo_local > gracia:
                    self.ultimo_castigo_local = time.time()
                    self.aperturas_prohibidas = self.aperturas_prohibidas + 1
                    self.sesion.evento("local", que="prohibida", ventana=v["clase"], titulo=v["titulo"])
                    self.nota_local("abrió algo prohibido: %s %r" % (v["clase"], v["titulo"][:60]))
                    self.castigos.aplicar(v, "Te veo: %s. Está en la lista negra. Cerralo y volvé a la clase."
                                          % v["titulo"][:60], "nivel0", True)
                    self.ultimo_castigado = v["titulo"]
                    self.bajar_confianza(self.cfg.get("confianza", {}).get("baja_falta", 0.5), "lista negra")
                    self.extra = 0
                    self.racha = 0
                    if self.aperturas_prohibidas == 3 or self.aperturas_prohibidas == 6:
                        self.trampa("abrió apps prohibidas %d veces" % self.aperturas_prohibidas)
            elif v["clasificacion"] not in ("permitida", "musica") and cambio:
                # New window/tab not in the allowlist, that Claude has not seen yet
                clave = v["clase"] + v["titulo"]
                activos = self.cfg.get("disparadores", {}).get("activos", True) \
                    and self.cfg.get("disparadores", {}).get("ventana_nueva", True)
                if clave not in self.vistas and clave not in self.disparadas and clave not in self.aprobadas:
                    self.disparadas.add(clave)
                    if v["clasificacion"] == "sospechosa":
                        self.nota_local("abrió %r" % v["titulo"][:60])
                        self.adelantar("ventana sospechosa: " + v["titulo"][:60])
                    elif activos:
                        self.adelantar("ventana nueva: %s %r" % (v["clase"], v["titulo"][:50]))
        return ventanas

    def nivel0_camara(self):
        """Pixel checks. Returns (res, frame)."""
        res, frame = self.camara.muestrear()
        ccfg = self.cfg["camara"]
        if "error" in res:
            if not self.cam_ocupada:
                self.cam_ocupada = True
                log.warning("Cámara ocupada (¿Meet?). Sigo solo con capturas de pantalla.")
                self.sesion.evento("sistema", que="camara_ocupada")
                self.nota_local("cámara ocupada por otra app")
            return res, None
        if self.cam_ocupada:
            self.cam_ocupada = False
            log.info("Cámara libre otra vez.")
            self.sesion.evento("sistema", que="camara_libre")

        if res["tapada"]:
            if self.tapada_desde is None:
                self.tapada_desde = time.time()
                self.adelantar("cámara tapada u oscura")
            elif time.time() - self.tapada_desde > ccfg["segundos_tapada"] and not self.tapada_reportada:
                self.tapada_reportada = True
                self.trampa("cámara tapada/negra %d s" % (time.time() - self.tapada_desde))
                self.acciones.notificar("Vigilante", "Destapá la cámara. Queda registrado.", urgente=True)
        else:
            self.tapada_desde = None
            self.tapada_reportada = False

        # Trigger: the camera changed a lot since the last review (moved, left, phone...)
        cambio = res.get("cambio_ref")
        if cambio is not None:
            if cambio > self.cambio_max:
                self.cambio_max = cambio
            dcfg = self.cfg.get("disparadores", {})
            if dcfg.get("activos", True) and not self.cam_disparo and cambio > dcfg.get("camara_umbral", 0.45):
                self.cam_disparo = True
                self.adelantar("cambio en la cámara (%.2f)" % cambio)

        if self.detector is not None and frame is not None and not res["tapada"]:
            self.detectar_local(frame)

        if res["congelada"]:
            self.congeladas = self.congeladas + 1
            if self.congeladas == ccfg["muestras_congelada"]:
                self.trampa("imagen de la cámara congelada (¿cámara virtual o foto?)")
                self.adelantar("cámara congelada")
        else:
            self.congeladas = 0
        return res, frame

    def aprender(self, t, resultado):
        """Self-learning: Claude's 'celular_en_mano' labels the photo the detector saw."""
        etiqueta = resultado.get("celular_en_mano")
        local = t.get("local") or {}
        if etiqueta is None or not local.get("f") or resultado.get("confianza", 0) < 0.7:
            return
        # The photo the label refers to: the evidence one if there was a phone trigger
        ref = ""
        if t.get("evidencia"):
            ref = os.path.basename(t["evidencia"][0])
        elif t.get("camara"):
            ref = os.path.basename(t["camara"])
        aprendizaje.agregar(local["f"], 1 if etiqueta else 0, "claude", ref)
        self.stats["aprendidos"] = self.stats.get("aprendidos", 0) + 1
        if t.get("por_celular") and not etiqueta:
            self.stats["falsas_alarmas"] = self.stats.get("falsas_alarmas", 0) + 1
            log.info("Falsa alarma del detector local: aprendida")
            self.sesion.evento("local", que="falsa_alarma_aprendida", p=local.get("p_celular"))
        modelo = aprendizaje.entrenar()
        if modelo is not None:
            self.filtro.recargar()
            log.info("Filtro de celular reentrenado: %d ejemplos, filtro %.0f%% vs regla %.0f%% -> %s",
                     modelo["n"], modelo["acierto_cv"] * 100, modelo["acierto_regla"] * 100,
                     "filtro" if modelo["usar"] else "regla")

    def max_salteos(self):
        """How many reviews in a row can be skipped when the screen did not change.
        With the local detector seeing him in the chair and no phone, one more."""
        base = self.cfg["general"].get("max_salteos_seguidos", 2)
        local = self.ultimo_local
        if self.detector is not None and local and local.get("personas", 0) >= 1 \
                and local.get("celular", 0.0) < self.cfg.get("detector", {}).get("umbral_celular", 0.45) \
                and self.racha_celular == 0:
            return base + 1
        return base

    def detectar_local(self, frame):
        """Phone / nobody in the chair -> bring a Claude review forward (free, ~80 ms on CPU)."""
        dcfg = self.cfg.get("detector", {})
        r = self.detector.resumen(frame)
        self.ultimo_local = r
        self.stats["detector_muestras"] = self.stats.get("detector_muestras", 0) + 1

        # Phone: the learned filter decides (if trained), else the plain score threshold
        if self.filtro.listo():
            r["p_celular"] = round(self.filtro.prob(r["f"]), 2)
            hay_celular = r["p_celular"] >= dcfg.get("umbral_prob", 0.6)
        else:
            hay_celular = r["celular"] >= dcfg.get("umbral_celular", 0.30)
        if hay_celular:
            self.racha_celular = self.racha_celular + 1
        else:
            self.racha_celular = 0
            self.celular_disparado = False
        if self.racha_celular >= dcfg.get("muestras_celular", 2) and not self.celular_disparado \
                and time.time() > self.celular_ignorar_hasta:
            self.celular_disparado = True
            self.stats["disparos_celular"] = self.stats.get("disparos_celular", 0) + 1
            self.nota_local("el detector local ve un celular (%.2f)" % r["celular"])
            self.adelantar("celular (detector local %.2f)" % r.get("p_celular", r["celular"]))
            self.disparo_celular_pendiente = True
            # Keep this exact photo: hiding the phone before the review does not help
            self.foto_disparo = (frame.copy(), time.time(), r)

        # Nobody in the chair for a while
        if r["personas"] == 0:
            if self.sin_persona_desde is None:
                self.sin_persona_desde = time.time()
            elif time.time() - self.sin_persona_desde > dcfg.get("segundos_ausente", 45) \
                    and not self.ausencia_disparada:
                self.ausencia_disparada = True
                self.stats["disparos_ausencia"] = self.stats.get("disparos_ausencia", 0) + 1
                self.nota_local("el detector local no ve a nadie hace %d s" % (time.time() - self.sin_persona_desde))
                self.adelantar("nadie en la silla (detector local)")
            self.racha_persona = 0
        else:
            # One isolated false positive does not reset the absence: needs 2 samples in a row
            self.racha_persona = self.racha_persona + 1
            if self.racha_persona >= 2:
                self.sin_persona_desde = None
                self.ausencia_disparada = False

    # ------------------------------------------------------------------ reviews
    def preparar_revision(self, ventanas):
        """Take screen + camera. Returns the job dict, or None if skipped."""
        tmp = self.sesion.tmp
        marca = datetime.datetime.now().strftime("%H%M%S")
        png = os.path.join(tmp, "pantalla_%s.png" % marca)
        jpg = os.path.join(tmp, "pantalla_%s.jpg" % marca)
        if not pantalla.capturar(png):
            log.warning("No pude capturar la pantalla")
            self.programar()
            return None
        h = pantalla.dhash(png)
        pantalla.reducir_jpeg(png, jpg)
        os.remove(png)

        # Skip: same window and the screen did not change
        clave = ""
        for v in ventanas:
            clave = clave + v["direccion"] + v["titulo"]
        saltear = False
        disparada = self.motivo_disparo != ""
        if self.cfg["general"].get("saltear_revisiones", True) and self.ultimo_hash is not None and not disparada:
            dist = pantalla.distancia(h, self.ultimo_hash)
            if clave == self.ultima_clave and dist <= self.cfg["umbrales"]["hash_distancia"] \
                    and self.salteos_seguidos < self.max_salteos() \
                    and self.tapada_desde is None and self.congeladas == 0:
                saltear = True
        self.ultimo_hash = h
        self.ultima_clave = clave

        if saltear:
            self.salteos_seguidos = self.salteos_seguidos + 1
            self.stats["salteos"] = self.stats["salteos"] + 1
            log.info("Pantalla sin cambios: salteo la revisión (%d seguidas)", self.salteos_seguidos)
            os.remove(jpg)
            self.programar()
            return None
        self.salteos_seguidos = 0

        # Camera photo
        foto = None
        nota = ""
        if self.camara is None:
            nota = "deshabilitada"
        else:
            res, frame = self.nivel0_camara()
            if frame is None:
                nota = "no disponible (ocupada por otra app)"
            else:
                self.camara.fijar_referencia()
                foto = os.path.join(tmp, "camara_%s.jpg" % marca)
                self.camara.guardar_jpeg(frame, foto)
                nota = "brillo %.0f/255" % res["brillo"]
                if res["tapada"]:
                    nota = nota + ", posiblemente tapada o negra"
                if res["congelada"]:
                    nota = nota + ", imagen idéntica a la anterior (¿congelada?)"
                if self.ultimo_local:
                    nota = nota + ". Detector local (orientativo, puede fallar): %d persona(s), celular %.2f" % (
                        self.ultimo_local.get("personas", 0),
                        self.ultimo_local.get("p_celular", self.ultimo_local.get("celular", 0.0)))

        # Evidence photo from the local phone trigger (if recent)
        evidencia = None
        if self.foto_disparo is not None and self.camara is not None:
            frame_d, cuando, local_d = self.foto_disparo
            self.foto_disparo = None
            hace = int(time.time() - cuando)
            # A photo taken before the last punishment belongs to an episode already punished
            if hace <= 120 and cuando > self.castigos.ultima_distraccion:
                ruta_d = os.path.join(tmp, "camara_%s_evidencia.jpg" % marca)
                self.camara.guardar_jpeg(frame_d, ruta_d)
                evidencia = (ruta_d, hace)
                # The learning label refers to the trigger photo, not to the current one
                local_evidencia = dict(local_d)

        # From now on, changes are measured against this review
        self.ultima_revision_t = time.time()
        self.vistas = set()
        for v in ventanas:
            self.vistas.add(v["clase"] + v["titulo"])
        self.disparadas = set()
        motivo = self.motivo_disparo
        if motivo == "":
            motivo = "periódica"
        self.motivo_disparo = ""
        self.cam_disparo = False
        cambio_max = self.cambio_max
        self.cambio_max = 0.0
        self.stats["motivos"][motivo.split(":")[0].split(" (")[0]] = \
            self.stats["motivos"].get(motivo.split(":")[0].split(" (")[0], 0) + 1

        ahora = datetime.datetime.now()
        ctx = {
            "materia": self.clase["materia"],
            "descripcion": self.clase.get("descripcion", ""),
            "tema": self.tema,
            "hora": ahora.strftime("%H:%M"),
            "minutos": int((ahora - self.sesion.inicio).total_seconds() / 60),
            "ventanas": ventanas,
            "camara_nota": nota,
            "historial": "; ".join(self.historial),
            "eventos_locales": "; ".join(self.eventos_locales),
            "tipicas": self.tipicas(),
            "sp": sp.texto_contexto(sp.leer()) if self.origen == "horario" else "",
            "personal": self.cfg.get("personal", {}),
            "plan": self.plan.contexto() if self.plan is not None else "",
            "reincidencias": self.castigos.reincidencias,
        }
        local_foto = dict(self.ultimo_local) if foto else {}
        if evidencia is not None:
            local_foto = local_evidencia
        por_celular = self.disparo_celular_pendiente
        self.disparo_celular_pendiente = False
        return {"local": local_foto, "por_celular": por_celular, "evidencia": evidencia,
                "ventanas": ventanas, "pantalla": jpg, "camara": foto, "ctx": ctx,
                "motivo": motivo, "cambio_max": round(cambio_max, 3)}

    def terminar_revision(self, resultado, llamadas):
        t = self.trabajo
        # Captures: kept in capturas/ if guardar_capturas (his choice), otherwise deleted
        guardar = self.cfg["general"].get("guardar_capturas", False)
        archivos = []
        rutas = {"pantalla": t["pantalla"], "camara": t["camara"]}
        if t.get("evidencia"):
            rutas["evidencia"] = t["evidencia"][0]
        for clave in rutas:
            ruta = rutas[clave]
            if ruta and os.path.exists(ruta):
                if guardar:
                    if not self.carpeta_capturas:
                        self.carpeta_capturas = os.path.join(self.sesion.carpeta, "capturas")
                        os.makedirs(self.carpeta_capturas, exist_ok=True)
                    destino = os.path.join(self.carpeta_capturas, os.path.basename(ruta))
                    shutil.move(ruta, destino)
                    archivos.append(os.path.relpath(destino, self.sesion.carpeta))
                else:
                    os.remove(ruta)

        for info in llamadas:
            self.registrar_llamada(info)

        if resultado is None:
            self.fallas_seguidas = self.fallas_seguidas + 1
            self.stats["fallas"] = self.stats["fallas"] + 1
            self.sesion.evento("sistema", que="claude_fallo", error=llamadas[-1]["error"])
            if self.fallas_seguidas == 3:
                self.acciones.notificar("Vigilante", "Claude no responde. Sigo vigilando solo en local.")
            self.programar()
            return

        self.fallas_seguidas = 0
        self.stats["revisiones"] = self.stats["revisiones"] + 1
        ver = resultado["veredicto"]
        self.stats["veredictos"][ver] = self.stats["veredictos"].get(ver, 0) + 1
        hora = datetime.datetime.now().strftime("%H:%M")
        self.historial.append("%s %s (pantalla: %s; cámara: %s)" % (hora, ver, resultado.get("pantalla_ve", "")[:60],
                                                                    resultado.get("camara_ve", "")[:60]))
        # Window Claude blamed (index in the visible list), or None
        culpable = None
        idx = resultado.get("ventana_culpable", -1)
        if isinstance(idx, int) and 0 <= idx < len(t["ventanas"]):
            culpable = t["ventanas"][idx]
        self.sesion.evento("revision", veredicto=ver, confianza=resultado["confianza"],
                           pantalla_ve=resultado.get("pantalla_ve"), camara_ve=resultado.get("camara_ve"),
                           explicacion=resultado["explicacion"], accion=resultado["accion"],
                           modelo=resultado["modelo"], haiku=resultado.get("haiku"),
                           motivo=t["motivo"], cambio_camara=t["cambio_max"], capturas=archivos,
                           celular_en_mano=resultado.get("celular_en_mano"),
                           culpable=culpable["clase"] if culpable else "",
                           titulo=culpable["titulo"] if culpable else "")

        self.aprender(t, resultado)

        # Every review shows up in the notifications, so the trail is visible
        quien = resultado["modelo"]
        if resultado.get("haiku"):
            quien = "haiku → " + quien
        self.acciones.notificar("Vigilante: %s (%.0f%%, %s)" % (ver, resultado["confianza"] * 100, quien),
                                "Pantalla: %s\nCámara: %s" % (resultado.get("pantalla_ve", ""),
                                                              resultado.get("camara_ve", "")))

        if ver == "concentrado" or ver == "musica":
            # Suspicious windows he had open are fine for now: no more triggers for them
            for v in t["ventanas"]:
                if v.get("clasificacion") == "sospechosa":
                    self.aprobadas.add(v["clase"] + v["titulo"])
        if ver in ("concentrado", "musica") and self.racha_celular > 0:
            # The detector sees a phone but Claude says it is fine (e.g. lying on the desk)
            self.celular_ignorar_hasta = time.time() + self.cfg.get("detector", {}).get("ignorar_minutos", 5) * 60
        if ver == "concentrado":
            self.subir_confianza()
            self.racha = self.racha + 1
            iv = self.cfg["intervalos"]
            if self.racha >= iv["racha_para_ampliar"] and self.rango_max + self.extra < iv["revision_tope"]:
                self.extra = self.extra + iv["ampliar_segundos"]
                log.info("Racha de %d: amplío el rango (+%d s)", self.racha, self.extra)
        elif ver == "musica":
            # Choosing music: tolerated N times, then a warning popup. Never closes the tab.
            mcfg = self.cfg.get("musica", {})
            if time.time() - self.ultima_musica > mcfg.get("olvido_minutos", 15) * 60:
                self.musica_vistas = 0
            self.ultima_musica = time.time()
            self.musica_vistas = self.musica_vistas + 1
            tolerancia = mcfg.get("tolerancia", 1)
            if self.musica_vistas <= tolerancia:
                self.acciones.notificar("Vigilante: música (%d/%d)" % (self.musica_vistas, tolerancia),
                                        "Te vi eligiendo música. Pasa, pero no te quedes en YouTube.")
                self.sesion.evento("local", que="musica_tolerada", vez=self.musica_vistas)
            else:
                mensaje = resultado["mensaje"] or "Ya van %d veces cambiando música. Dejá una playlist y volvé." \
                    % self.musica_vistas
                self.acciones.popup(1 if self.musica_vistas == tolerancia + 1 else 2, "MÚSICA OTRA VEZ", mensaje)
                self.sesion.evento("accion", reincidencia=self.castigos.reincidencias, origen=resultado["modelo"],
                                   accion="advertencia música (%da vez)" % self.musica_vistas, ventana="",
                                   titulo="", mensaje=mensaje)
                self.confianza = max(0.0, self.confianza - 0.25)
        elif ver == "dudoso":
            # Even Sonnet could not tell: look again a bit sooner, no punishment
            self.confianza = max(0.0, self.confianza - 0.25)
        else:
            self.racha = 0
            self.extra = 0
            if ver not in ("distraido", "trampa"):
                culpable = None
            # Same incident as the last punishment (still closing it): do not punish twice
            gracia = self.cfg.get("confianza", {}).get("gracia_segundos", 40)
            mismo = culpable is not None and culpable["titulo"] == self.ultimo_castigado \
                and time.time() - self.ultimo_castigo_local < gracia + 5
            if mismo:
                log.info("Mismo incidente que el castigo anterior: no lo cuento de nuevo")
                self.acciones.notificar("Vigilante", "Todavía tenés abierto: %s. Cerralo." % culpable["titulo"][:60],
                                        urgente=True)
                self.programar()
                return
            self.bajar_confianza(1.0 if ver == "trampa" else
                                 self.cfg.get("confianza", {}).get("baja_falta", 0.5), ver)
            if culpable is not None:
                self.ultimo_castigado = culpable["titulo"]
                self.ultimo_castigo_local = time.time()
            if ver == "trampa":
                self.trampa("Claude: " + resultado["explicacion"])
            confirmado = resultado["modelo"] == self.cfg["modelos"]["escalamiento"] \
                and not resultado.get("sin_confirmar")
            if ver not in ("distraido", "trampa"):
                culpable = None
            self.castigos.aplicar(culpable, resultado["mensaje"], resultado["modelo"], confirmado)
        self.programar()

    # ------------------------------------------------------------------ super productivity
    def seguir_sp(self):
        """Follow the SP state. Returns True (watch), False (break: do not watch) or None (end)."""
        spcfg = self.cfg.get("superproductivity", {})
        modo, minutos, limite, estado = sp.estado_vigilancia(self.cfg)
        max_pausa = spcfg.get("max_pausa_minutos", 30)

        if modo == "nada":
            self.fin_sp = "terminó"
            if estado and estado.get("evento"):
                self.fin_sp = "terminó (%s)" % estado["evento"]
            log.info("Super Productivity: %s", self.fin_sp)
            return None
        if modo != "vigilar" and minutos > max_pausa:
            self.fin_sp = "abandonó la sesión: %s de %d min" % (modo, minutos)
            log.warning("Super Productivity: %s", self.fin_sp)
            self.sesion.evento("trampa", motivo=self.fin_sp)
            self.stats["trampas"] = self.stats["trampas"] + 1
            self.acciones.notificar("Vigilante", "Sesión cerrada: " + self.fin_sp, urgente=True)
            return None

        if modo == "vigilar":
            if self.en_pausa:
                log.info("Super Productivity: volviste, sigo vigilando")
                self.sesion.evento("sistema", que="sp_vuelve")
                self.proxima = time.time() + 10
            self.en_pausa = False
            self.recordatorios = 0
            # The task may change in the middle of the session
            if estado and estado.get("tarea") and estado["tarea"].get("titulo") != self.clase["materia"]:
                nueva = sp.clase_desde_tarea(estado["tarea"], estado.get("duracion_min"))
                self.clase["materia"] = nueva["materia"]
                self.clase["descripcion"] = nueva["descripcion"]
                log.info("Tarea nueva: %s", self.clase["materia"])
            return True

        # Break or pause: not watched, but past the limit you have to come back
        if not self.en_pausa:
            log.info("Super Productivity: %s (hasta %d min), no vigilo", modo, limite)
            self.sesion.evento("sistema", que="sp_" + modo, limite=limite)
            self.en_pausa = True
            self.recordatorios = 0
        cada = spcfg.get("recordar_cada_minutos", 2) * 60
        if minutos > limite and time.time() - self.ultimo_recordatorio > cada:
            self.ultimo_recordatorio = time.time()
            self.recordatorios = self.recordatorios + 1
            pasado = int(minutos - limite)
            if self.recordatorios == 1:
                self.descansos_extendidos = self.descansos_extendidos + 1
                self.sesion.evento("local", que="descanso_extendido", modo=modo, limite=limite)
            nivel = min(3, self.recordatorios)
            textos = {
                1: "Se terminó el %s (%d min). Volvé a \"%s\"." % (modo, limite, self.clase["materia"]),
                2: "Ya te pasaste %d min del %s. %s no se estudia solo." % (pasado, modo, self.clase["materia"]),
                3: "Van %d min de más. A los %d min de pausa la sesión cuenta como abandonada." % (pasado, max_pausa),
            }
            self.acciones.popup(nivel, "VOLVÉ", textos[nivel])
            if nivel >= 3:
                self.acciones.sonar()
            log.warning("Recordatorio #%d: %s pasado del límite (%d min)", self.recordatorios, modo, pasado)
        return False

    def publicar_estado(self, activo):
        ultimo = ""
        if len(self.historial) > 0:
            ultimo = self.historial[-1]
        estado = "vigilando"
        if not activo:
            estado = "descanso"
            if self.plan is None or self.plan.tipo() != "descanso":
                estado = "pausa"
        escribir_estado({
            "estado": estado, "modo": self.origen, "materia": self.clase["materia"],
            "inicio": self.sesion.inicio.strftime("%H:%M"), "fin": self.fin.strftime("%H:%M"),
            "plan": self.plan.contexto() if self.plan is not None else "",
            "ultimo": ultimo, "reincidencias": self.castigos.reincidencias,
            "proxima_s": max(0, int(self.proxima - time.time())), "carpeta": self.sesion.carpeta,
            "confianza": round(self.confianza, 2),
            "local": self.ultimo_local,
        })

    def seguir_plan(self, segundos):
        """Advance the plan. Returns False when the session must end.

        If SP's focus timer is running, the plan follows it (counts the sessions SP
        completes); otherwise it uses its own timer.
        """
        p = self.plan
        estado = sp.leer()
        foco_sp = "inactivo"
        if estado:
            foco_sp = estado.get("foco", "inactivo")
        # Follow SP's timer only for pomodoro plans with SP in Pomodoro mode (a flow plan keeps its
        # own minutes even if SP's Flowtime is running, since Flowtime has no end)
        sp_pomodoro = estado is not None and estado.get("modo_foco") == "Pomodoro" \
            and p.eleccion["tipo"] == "pomodoro"
        if foco_sp in ("sesion", "descanso", "pausa") and sp_pomodoro:
            if p.base_sp is None:
                p.base_sp = estado.get("sesiones_completas", 0)
                log.info("Plan sincronizado con el timer de Super Productivity")
            if foco_sp == "sesion":
                p.foco_total = p.foco_total + segundos
            # Our own blocks are not used: stay on a focus block (SP decides breaks)
            p.idx = 0
            p.transcurrido = 0.0
            p.hechas_sp = estado.get("sesiones_completas", 0) - p.base_sp
            if p.hechas_sp >= p.objetivo_sp:
                r = "fin"
            else:
                r = "sigue"
        else:
            r = p.avanzar(segundos)
        if r == "cambio":
            n, total = p.numero_foco()
            if p.tipo() == "descanso":
                texto = "Terminaste el %s %d de %d. Descansá %d min, te aviso cuando vuelvas." % (
                    "pomodoro" if p.eleccion["tipo"] == "pomodoro" else "bloque", n - 1, total,
                    p.bloques[p.idx][1])
                log.info("Plan: descanso de %d min", p.bloques[p.idx][1])
                self.acciones.popup(1, "DESCANSO", texto)
                self.sesion.evento("sistema", que="plan_descanso", minutos=p.bloques[p.idx][1])
            else:
                texto = "Arranca el pomodoro %d de %d (%d min). Volvé a \"%s\"." % (
                    n, total, p.bloques[p.idx][1], self.clase["materia"])
                log.info("Plan: vuelve el foco (%d de %d)", n, total)
                self.acciones.popup(2, "VOLVÉ", texto)
                self.sesion.evento("sistema", que="plan_foco", bloque=n)
                self.proxima = time.time() + 20
        elif r == "fin":
            self.acciones.sonar()
            log.info("Plan cumplido: %s", p.resumen())
            self.sesion.evento("sistema", que="plan_cumplido", resumen=p.resumen())
            eleccion = planmod.preguntar("seguir", self.clase["materia"], p.resumen())
            tarea_id = estado.get("tarea", {}).get("id") if estado and estado.get("tarea") else None
            if eleccion is None or eleccion.get("tipo") == "terminar":
                self.plan_cumplido = True
                self.fin_sp = "cumplió el plan (%s)" % p.resumen()
                # Stop the task's time tracking in SP (plugins cannot cancel SP's focus timer)
                sp_cmd.enviar([{"op": "startTask", "taskId": None}], espera=10)
                return False
            p.extender(eleccion, self.cfg)
            # If SP's focus timer is in use, SP keeps cycling by itself; otherwise our timer continues
            log.info("Sigue: %s", planmod.describir(eleccion))
            self.sesion.evento("plan", plan=planmod.describir(eleccion), extension=True)
            self.proxima = time.time() + 20
        return True

    # ------------------------------------------------------------------ level 3
    def capturar_clase(self):
        """Save a capture of the class window (Meet) if the slide changed."""
        marca = datetime.datetime.now().strftime("%H%M%S")
        png = os.path.join(self.sesion.tmp, "clase_%s.png" % marca)
        if not pantalla.capturar_clase(png):
            return
        h = pantalla.dhash(png)
        if self.hash_captura is not None and pantalla.distancia(h, self.hash_captura) <= 4:
            # Same slide as before: do not store it (saves tokens in the summary)
            os.remove(png)
            return
        self.hash_captura = h
        jpg = os.path.join(self.sesion.diapositivas, marca + ".jpg")
        pantalla.reducir_jpeg(png, jpg, ancho=1280, calidad=75)
        os.remove(png)
        self.capturas.append(jpg)
        log.info("Captura de la clase guardada (%d)", len(self.capturas))

    def registrar_llamada(self, info):
        m = info["modelo"]
        self.stats["llamadas"][m] = self.stats["llamadas"].get(m, 0) + 1
        self.stats["tokens_in"] = self.stats["tokens_in"] + info["tokens_in"]
        self.stats["tokens_out"] = self.stats["tokens_out"] + info["tokens_out"]
        self.sesion.evento("llamada", **info)

    def lanzar_sintesis(self):
        nuevas = self.capturas[self.capturas_sintetizadas:]
        if len(nuevas) == 0:
            return
        self.capturas_sintetizadas = len(self.capturas)
        elegidas = sintesis.elegir(nuevas, 6)
        log.info("Síntesis del tema con %d capturas nuevas", len(elegidas))
        self.futuro_sintesis = self.pool_sintesis.submit(sintesis.actualizar_tema, self.cfg, self.clase,
                                                         self.tema, self.puntos, elegidas)

    def terminar_sintesis(self):
        res, info = self.futuro_sintesis.result()
        self.futuro_sintesis = None
        self.registrar_llamada(info)
        if res is None:
            log.warning("La síntesis falló: %s", info["error"])
            return
        self.tema = res["tema"]
        self.puntos = res["puntos_clave"]
        log.info("Tema actualizado: %s", self.tema)
        self.sesion.evento("sintesis", tema=self.tema, puntos=self.puntos)

    def subtemas(self):
        """Subtask titles of the parent task (when studying its "General" subtask)."""
        self.datos_sp = None
        if self.origen != "superproductivity":
            return []
        self.datos_sp = sp_cmd.exportar()
        if not self.datos_sp or not self.clase.get("tarea_id"):
            return []
        por_id = {t["id"]: t for t in self.datos_sp["tareas"]}
        actual = por_id.get(self.clase["tarea_id"])
        if actual is None or not actual["padre"]:
            return []
        return [t["titulo"] for t in self.datos_sp["tareas"]
                if t["padre"] == actual["padre"] and t["titulo"] != "General"]

    def repartir_general(self):
        """Studied on "General": Claude splits today's minutes among the sibling subtasks."""
        if self.origen != "superproductivity" or not self.clase.get("tarea_id"):
            return ""
        if not self.clase.get("tarea_titulo", "").endswith("> General"):
            return ""
        datos = getattr(self, "datos_sp", None) or sp_cmd.exportar()
        if not datos:
            return ""
        por_id = {t["id"]: t for t in datos["tareas"]}
        general = por_id.get(self.clase["tarea_id"])
        if general is None or not general["padre"]:
            return ""
        hoy = datetime.date.today().isoformat()
        minutos = general.get("tiempo_por_dia_min", {}).get(hoy, 0)
        if self.plan is not None:
            # Only what was studied in this session (not earlier General time of the day)
            minutos = min(minutos, round(self.plan.foco_total / 60))
        hermanas = [t for t in datos["tareas"] if t["padre"] == general["padre"] and t["id"] != general["id"]]
        if minutos < 1 or not hermanas:
            return ""
        linea = []
        for e in self.sesion.eventos():
            if e["tipo"] == "revision":
                linea.append("%s %s" % (e["hora"][:5], e.get("pantalla_ve") or ""))
        res, info = sintesis.repartir_tiempo(self.cfg, por_id[general["padre"]]["titulo"],
                                             [t["titulo"] for t in hermanas], minutos, linea, self.tema)
        self.registrar_llamada(info)
        if res is None:
            return ""
        hacia = []
        partes = []
        for r in res["reparto"]:
            destino = [t for t in hermanas if t["titulo"] == r["subtarea"]]
            if destino and r["minutos"] >= 1:
                hacia.append({"taskId": destino[0]["id"], "ms": int(r["minutos"] * 60000)})
                partes.append("%s: %d min" % (r["subtarea"], round(r["minutos"])))
        if not hacia:
            return ""
        out = sp_cmd.enviar([{"op": "moverTiempo", "desde": general["id"], "dia": hoy, "hacia": hacia}], espera=20)
        if out is None or not out[0].get("ok"):
            log.warning("No pude mover el tiempo en SP: %s", out)
            return "Reparto propuesto (no se pudo aplicar en SP): " + "; ".join(partes)
        texto = "Tiempo repartido desde General: " + "; ".join(partes) + ". " + res["explicacion"]
        log.info(texto)
        self.sesion.evento("reparto", reparto=partes, explicacion=res["explicacion"])
        self.acciones.notificar("Vigilante: tiempo repartido", "; ".join(partes))
        return texto

    def distracciones_texto(self):
        lista = []
        for e in self.sesion.eventos():
            if e["tipo"] == "revision" and e["veredicto"] not in ("concentrado", "dudoso"):
                lista.append("%s %s (%s)" % (e["hora"][:5], e["veredicto"], (e.get("pantalla_ve") or "")[:60]))
            elif e["tipo"] == "local":
                lista.append("%s %s %s" % (e["hora"][:5], e.get("que", ""), (e.get("titulo") or "")[:40]))
        return lista

    def evaluar(self):
        """Final quiz: generate, show, grade, show result. Returns (preguntas, respuestas, correccion)."""
        if len(self.capturas) == 0 and not self.tema:
            log.warning("Sin capturas ni resumen: no hay evaluación")
            return [], [], None
        if not preferencia("evaluacion", True):
            log.info("Evaluación desactivada en la app")
            return [], [], None
        n = 6
        if self.modo_test:
            n = 4
        if self.origen == "superproductivity":
            spcfg = self.cfg.get("superproductivity", {})
            if not spcfg.get("evaluacion", True):
                return [], [], None
            n = spcfg.get("preguntas", 3)
        self.acciones.notificar("Vigilante", "Terminó la clase. Preparando tu evaluación...")
        elegidas = sintesis.elegir(self.capturas, 12)
        gen, info = sintesis.generar_evaluacion(self.cfg, self.clase, self.tema, self.puntos, elegidas,
                                                self.distracciones_texto(), "", n, self.subtemas())
        self.registrar_llamada(info)
        if gen is None:
            log.warning("No se pudo generar la evaluación: %s", info["error"])
            return [], [], None
        preguntas = gen["preguntas"]
        entrada = os.path.join(self.sesion.carpeta, "evaluacion_preguntas.json")
        salida = os.path.join(self.sesion.carpeta, "evaluacion_respuestas.json")
        with open(entrada, "w") as f:
            json.dump(preguntas, f, ensure_ascii=False, indent=1)
        gui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "evaluacion_gui.py")
        subprocess.run(["/usr/bin/python3", gui, "preguntas", entrada, salida])
        respuestas = []
        if os.path.exists(salida):
            with open(salida) as f:
                respuestas = json.load(f)
        if len([r for r in respuestas if r]) == 0:
            self.sesion.evento("trampa", motivo="cerró la evaluación sin responder")
            self.stats["trampas"] = self.stats["trampas"] + 1

        resumen = "concentrado %s; distracciones: %s" % (
            reporte.texto_porcentaje(self.stats), "; ".join(self.distracciones_texto()) or "ninguna")
        corr, info = sintesis.corregir(self.cfg, self.clase, preguntas, respuestas, resumen, self.tipicas())
        self.registrar_llamada(info)
        if corr is None:
            log.warning("No se pudo corregir: %s", info["error"])
            return preguntas, respuestas, None

        # Remember his typical distractions for the next classes
        with open(os.path.join(self.carpeta_base, "distracciones_tipicas.txt"), "w") as f:
            f.write(corr["distracciones_tipicas"])

        detalle = []
        i = 0
        while i < len(preguntas):
            r = corr["resultados"][i] if i < len(corr["resultados"]) else {"puntaje": 0, "explicacion": ""}
            detalle.append({"enunciado": preguntas[i]["enunciado"],
                            "respuesta": respuestas[i] if i < len(respuestas) else "",
                            "puntaje": r["puntaje"], "explicacion": r["explicacion"]})
            i = i + 1
        ruta = os.path.join(self.sesion.carpeta, "evaluacion_resultado.json")
        with open(ruta, "w") as f:
            json.dump({"nota": corr["nota"], "comentario_nota": corr["comentario_nota"],
                       "comentario_patrones": corr["comentario_patrones"], "detalle": detalle},
                      f, ensure_ascii=False, indent=1)
        self.sesion.evento("evaluacion", nota=corr["nota"])
        subprocess.Popen(["/usr/bin/python3", gui, "resultado", ruta], start_new_session=True)
        return preguntas, respuestas, corr

    def paso(self, tick, cada_cam):
        """One tick of the watcher (level 0 + reviews + level 3)."""
        ventanas = self.nivel0_ventana()

        # Camera pixel checks every few ticks (not while a review is being prepared)
        self.tick = self.tick + 1
        if self.camara is not None and self.tick % cada_cam == 0 and self.futuro is None:
            self.nivel0_camara()

        self.castigos.actualizar_reset()

        # Level 3: class captures and periodic topic summary (background)
        if time.time() - self.ultima_diapo > self.cada_captura:
            self.ultima_diapo = time.time()
            self.capturar_clase()
        if self.futuro_sintesis is not None:
            if self.futuro_sintesis.done():
                self.terminar_sintesis()
        elif time.time() - self.ultima_sintesis > self.cada_sintesis:
            self.ultima_sintesis = time.time()
            self.lanzar_sintesis()

        if self.futuro is not None:
            if self.futuro.done():
                resultado, llamadas = self.futuro.result()
                self.futuro = None
                self.terminar_revision(resultado, llamadas)
                self.trabajo = None
        elif time.time() >= self.proxima:
            trabajo = self.preparar_revision(ventanas)
            if trabajo is not None:
                self.trabajo = trabajo
                self.futuro = self.pool.submit(revision.revisar, self.cfg, trabajo["ctx"],
                                               trabajo["pantalla"], trabajo["camara"], False,
                                               trabajo["evidencia"])
        time.sleep(tick)

    # ------------------------------------------------------------------ loop
    def correr(self):
        log.info("Clase: %s (hasta %s). Carpeta: %s", self.clase["materia"],
                 self.fin.strftime("%H:%M"), self.sesion.carpeta)
        self.sesion.evento("inicio", materia=self.clase["materia"], test=self.modo_test)
        self.acciones.notificar("Vigilante", "Empieza %s. Te estoy mirando." % self.clase["materia"])
        tick = self.cfg["general"]["tick_segundos"]
        # Study sessions: camera open, sample every few seconds. Classes: open/close, less often.
        muestreo = self.cfg["camara"].get("muestreo_segundos", 3)
        if self.origen != "superproductivity":
            muestreo = self.cfg["camara"].get("muestreo_segundos_clase", 10)
        cada_cam = max(1, round(muestreo / tick))

        # Study session: ask how long he commits to study
        if self.origen == "superproductivity":
            eleccion = self.plan_inicial
            if eleccion is None:
                eleccion = planmod.pedido_de_la_app()
            if eleccion is None:
                eleccion = planmod.preguntar("inicio", self.clase["materia"])
            if eleccion is None or eleccion.get("tipo") == "terminar":
                eleccion = {"tipo": "pomodoro", "cantidad": 1}
                log.info("Sin respuesta: uso 1 pomodoro")
            self.plan = planmod.Plan(eleccion, self.cfg)
            log.info("Plan: %s %s", planmod.describir(eleccion), self.plan.bloques)
            self.sesion.evento("plan", plan=planmod.describir(eleccion))
            self.proxima = time.time() + 10
        ultimo_t = time.time()

        while True:
            if datetime.datetime.now() >= self.fin:
                break
            if DETENER["pedido"]:
                self.detenido = True
                self.fin_sp = "detenido por el usuario"
                log.warning("Detenido por el usuario")
                self.sesion.evento("sistema", que="detenido_por_usuario")
                break

            # Study session driven by Super Productivity: follow its state
            activo = True
            if self.origen == "superproductivity":
                activo = self.seguir_sp()
                if activo is None:
                    break
            # Follow the study plan (only time while not paused in SP counts)
            ahora_t = time.time()
            paso_t = ahora_t - ultimo_t
            ultimo_t = ahora_t
            if self.plan is not None:
                # Checked also during SP breaks (the last pomodoro ends right into a break);
                # time only counts while SP lets us watch
                tiempo = 0.0
                if activo:
                    tiempo = paso_t
                    if self.plan.tipo() == "descanso":
                        activo = False
                if not self.seguir_plan(tiempo):
                    break

            self.publicar_estado(activo)
            if not activo:
                time.sleep(tick)
            else:
                self.paso(tick, cada_cam)

        # Wait for a review still running, so its photo is deleted
        if self.futuro is not None:
            resultado, llamadas = self.futuro.result()
            self.terminar_revision(resultado, llamadas)
        self.pool.shutdown()
        if self.futuro_sintesis is not None:
            self.terminar_sintesis()
        self.pool_sintesis.shutdown()
        if self.camara is not None:
            self.camara.cerrar()
        self.cerrar()

    def cerrar(self):
        self.stats["fin_sp"] = self.fin_sp
        self.stats["descansos_extendidos"] = self.descansos_extendidos
        self.stats["musica_vistas"] = self.musica_vistas
        if self.plan is not None:
            self.stats["plan"] = planmod.describir(self.plan.eleccion)
            self.stats["plan_resumen"] = self.plan.resumen()
            self.stats["plan_cumplido"] = self.plan_cumplido
        self.sesion.evento("fin", origen=self.origen, fin_sp=self.fin_sp)
        # Last summary with the captures the periodic one did not see.
        # Run directly (the background pool is already shut down). Skipped if there
        # is no quiz, since only the quiz needs it (saves one Sonnet call).
        hay_eval = True
        if self.origen == "superproductivity":
            hay_eval = self.cfg.get("superproductivity", {}).get("evaluacion", True)
        if hay_eval and not self.detenido and self.capturas_sintetizadas < len(self.capturas):
            nuevas = sintesis.elegir(self.capturas[self.capturas_sintetizadas:], 6)
            self.capturas_sintetizadas = len(self.capturas)
            log.info("Síntesis final con %d capturas", len(nuevas))
            res, info = sintesis.actualizar_tema(self.cfg, self.clase, self.tema, self.puntos, nuevas)
            self.registrar_llamada(info)
            if res is not None:
                self.tema = res["tema"]
                self.puntos = res["puntos_clave"]
                self.sesion.evento("sintesis", tema=self.tema, puntos=self.puntos)
        if self.detenido:
            preguntas, respuestas, correccion = [], [], None
        else:
            preguntas, respuestas, correccion = self.evaluar()
        shutil.rmtree(self.sesion.tmp, ignore_errors=True)
        if not self.detenido:
            self.stats["reparto"] = self.repartir_general()
        # End-of-session audit: Opus (app switch) or Sonnet reviews everything and tunes the system
        if self.cfg["general"].get("auditoria", True) and preferencia("auditoria", True):
            texto_aud, info_aud = auditoria.auditar(self.cfg, self.sesion, self.stats, self.carpeta_capturas,
                                                    preferencia("auditoria_opus", False))
            if info_aud is not None:
                self.registrar_llamada(info_aud)
            self.stats["auditoria"] = texto_aud
        ruta_rep = reporte.generar(self.sesion, self.stats, self.tema, self.puntos,
                                   preguntas, correccion, respuestas)
        log.info("Reporte: %s", ruta_rep)
        ruta = os.path.join(self.sesion.carpeta, "estadisticas.json")
        with open(ruta, "w") as f:
            json.dump(self.stats, f, indent=2, ensure_ascii=False)
        pct = reporte.texto_porcentaje(self.stats)
        log.info("Fin. Concentrado %s. Revisiones %d, salteos %d, llamadas %s, trampas %d.",
                 pct, self.stats["revisiones"], self.stats["salteos"], self.stats["llamadas"],
                 self.stats["trampas"])
        self.acciones.notificar("Vigilante", "Terminó: %s. Concentrado %s." % (self.clase["materia"], pct))


def main():
    p = argparse.ArgumentParser(prog="vigilante")
    p.add_argument("--config", help="ruta de config.toml")
    p.add_argument("--test", action="store_true", help="simula una clase corta, sin castigos fuertes")
    p.add_argument("--minutos", type=int, default=5, help="duración de la clase de prueba")
    p.add_argument("--castigos", action="store_true", help="en --test, aplicar castigos reales")
    p.add_argument("--solo-sp", action="store_true",
                   help="solo sesiones de foco de Super Productivity (ignora el horario)")
    p.add_argument("--sin-castigos", action="store_true", help="castigos fuertes simulados (para probar)")
    p.add_argument("--clase", help="empezar YA una clase con esta materia (modo clase virtual)")
    p.add_argument("--descripcion", default="", help="con --clase: de qué trata la materia")
    p.add_argument("--plan", help='con --solo-sp: plan ya elegido, ej {"tipo":"pomodoro","cantidad":2}')
    p.add_argument("--una-vez", action="store_true", help="terminar después de una sesión")
    a = p.parse_args()
    cfg = cfgmod.cargar(a.config)
    signal.signal(signal.SIGTERM, _pedir_detener)
    signal.signal(signal.SIGINT, _pedir_detener)

    if a.clase:
        # Virtual class started from the app: now, for --minutos
        clase = cfgmod.clase_de_prueba(a.minutos)
        clase["materia"] = a.clase
        clase["descripcion"] = a.descripcion or "Clase virtual por Google Meet."
        for c in cfg.get("clases", []):
            if c["materia"] == a.clase:
                clase["descripcion"] = c.get("descripcion", clase["descripcion"])
                if c.get("modelo_evaluacion"):
                    clase["modelo_evaluacion"] = c["modelo_evaluacion"]
        Vigilante(cfg, clase, False, not a.sin_castigos).correr()
        escribir_estado({"estado": "terminado"})
        return
    plan_cli = None
    if a.plan:
        plan_cli = json.loads(a.plan)

    if a.test:
        clase = cfgmod.clase_de_prueba(a.minutos)
        Vigilante(cfg, clase, True, a.castigos).correr()
        return

    # Real mode: wait for a class from the schedule or a Super Productivity focus session
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)-10s %(message)s")
    spcfg = cfg.get("superproductivity", {})
    usar_sp = spcfg.get("activo", False) or a.solo_sp
    log.info("Esperando: %d clases en el horario%s", len(cfg.get("clases", [])),
             ", y sesiones de foco de Super Productivity" if usar_sp else "")
    reales = not a.sin_castigos
    # Only a play/focus that starts AFTER the watcher is launched counts (so "Detener" + relaunch
    # does not resume the same session). Updated when each session ends.
    fin_ultima = time.time() * 1000
    while True:
        clase = None
        if not a.solo_sp:
            clase = cfgmod.clase_actual(cfg)
        if clase is None and usar_sp:
            modo, minutos, limite, estado = sp.estado_vigilancia(cfg)
            # Do not restart on the same tracking/focus that just ended: it needs a new play or focus
            nuevo = max(estado.get("trackeando_desde") or 0, estado.get("foco_desde") or 0) > fin_ultima \
                if estado else False
            if modo == "vigilar" and nuevo and sp.tarea_cuenta(cfg, estado.get("tarea")):
                clase = sp.clase_desde_tarea(estado.get("tarea"), estado.get("duracion_min"))
                log.info("Super Productivity: empieza a vigilar (%s)", clase["materia"])
        if DETENER["pedido"]:
            break
        if clase is not None:
            Vigilante(cfg, clase, False, reales, plan_cli).correr()
            plan_cli = None
            fin_ultima = time.time() * 1000
            if a.una_vez or DETENER["pedido"]:
                break
            # Do not restart right away on the same SP state
            time.sleep(5)
        else:
            escribir_estado({"estado": "esperando", "modo": "superproductivity" if a.solo_sp else "horario"})
            time.sleep(5)
    escribir_estado({"estado": "terminado"})


if __name__ == "__main__":
    main()
