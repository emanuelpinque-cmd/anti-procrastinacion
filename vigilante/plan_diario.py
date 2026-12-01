"""Daily study plan: X verified minutes per day, enforced with nagging popups.

Runs inside the bitácora service (always on). Only VERIFIED study counts: minutes in
which the watcher was really watching (study sessions or classes, state "vigilando").

During the day (from hora_inicio to hora_limite), if you are behind the expected pace,
not in a session and at the PC, it nags with popups. They get more frequent and harder
as the deadline approaches, and harder if you are in leisure (YouTube, Instagram...).
The popup also opens the Vigilante app so you can start right away.

At hora_limite the day is closed: what is missing becomes debt (+interest) for tomorrow.

Files: ~/.local/share/vigilante/plan_diario.json   (history + current debt)
       ~/.local/state/vigilante/plan_hoy.json      (today's progress, read by the app)
"""

import datetime
import json
import os
import subprocess
import time

BASE = os.path.expanduser("~/.local/share/vigilante")
HISTORIAL = os.path.join(BASE, "plan_diario.json")
PLAN_CONFIG = os.path.join(BASE, "plan_config.json")   # targets raised from the app (never lower than config)
HOY = os.path.expanduser("~/.local/state/vigilante/plan_hoy.json")
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POPUP = os.path.join(RAIZ, "vigilante", "popup.py")
APP = os.path.join(RAIZ, "vigilante", "app.py")
DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
DEUDA_TITULO = "Deuda de estudio"


# ---------------------------------------------------------------------- Super Productivity
def _sp_abierto():
    r = subprocess.run(["pgrep", "-f", "[s]uper-productivity"], capture_output=True)
    return r.returncode == 0


class DatosSP:
    """Today's study tasks from Super Productivity (via the plugin), refreshed every 10 min."""

    def __init__(self):
        self.datos = None
        self.ts = 0.0

    def obtener(self, forzar=False):
        if not forzar and time.time() - self.ts < 600:
            return self.datos
        self.ts = time.time()
        if not _sp_abierto():
            return self.datos
        try:
            from . import sp_cmd
            antes = os.path.getmtime(sp_cmd.EXPORT) if os.path.exists(sp_cmd.EXPORT) else 0
            r = sp_cmd.enviar([{"op": "exportar"}], espera=10)
            if r is not None and os.path.exists(sp_cmd.EXPORT) and os.path.getmtime(sp_cmd.EXPORT) > antes:
                with open(sp_cmd.EXPORT) as f:
                    self.datos = json.load(f)
        except (OSError, json.JSONDecodeError):
            pass
        return self.datos


def tareas_de_hoy(cfg, datos):
    """Study tasks planned for today in SP (parent tasks with dueDay today or the 'Today' tag)."""
    if not datos:
        return []
    hoy = datetime.date.today().isoformat()
    etiquetas = [e.lower() for e in cfg.get("superproductivity", {}).get("etiquetas_estudio", ["estudio"])]
    lista = []
    for t in datos["tareas"]:
        if t["hecha"] or t["padre"]:
            continue
        de_hoy = t.get("dueDay") == hoy or "Today" in t["etiquetas"]
        estudio = any(e.lower() in etiquetas for e in t["etiquetas"])
        if de_hoy and estudio:
            lista.append({"id": t["id"], "titulo": t["titulo"], "estimado": t.get("estimado_min", 0)})
    return lista


def minutos_por_tarea(muestras, segundos_muestra):
    """Verified minutes per task title (the watcher writes 'Parent > Subtask'; we group by parent)."""
    por = {}
    for m in muestras:
        if m.get("s") and m.get("e", "vigilando") == "vigilando":
            titulo = m["s"].split(" > ")[0]
            por[titulo] = por.get(titulo, 0) + segundos_muestra
    return {t: round(s / 60) for t, s in por.items()}


def actualizar_deuda_en_sp(deuda_min, fecha_origen):
    """Debt as a task in SP for tomorrow (or mark it done when paid)."""
    try:
        from . import sp_cmd
        if not _sp_abierto():
            return False
        datos = sp_cmd.exportar()
        if datos is None:
            return False
        abiertas = [t for t in datos["tareas"] if t["titulo"].startswith(DEUDA_TITULO) and not t["hecha"]]
        manana = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        comandos = []
        if deuda_min > 0:
            titulo = "%s: %d min" % (DEUDA_TITULO, deuda_min)
            notas = "Lo que faltó del plan diario del %s (+interés). Se paga con estudio verificado." % fecha_origen
            if abiertas:
                comandos.append({"op": "updateTask", "taskId": abiertas[0]["id"],
                                 "cambios": {"title": titulo, "timeEstimate": deuda_min * 60000,
                                             "dueDay": manana, "notes": notas}})
            else:
                comandos.append({"op": "addTask", "title": titulo, "etiquetas": ["estudio"],
                                 "estimado_min": deuda_min, "dueDay": manana, "notes": notas})
        else:
            for t in abiertas:
                comandos.append({"op": "updateTask", "taskId": t["id"], "cambios": {"isDone": True}})
        if comandos:
            sp_cmd.enviar(comandos, espera=15)
        return True
    except (OSError, json.JSONDecodeError):
        return False


def _hora(texto, fecha):
    h, m = texto.split(":")
    return datetime.datetime.combine(fecha, datetime.time(int(h), int(m)))


def cargar():
    try:
        with open(HISTORIAL) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"deuda_min": 0, "dias": {}}


def guardar(datos):
    os.makedirs(BASE, exist_ok=True)
    with open(HISTORIAL, "w") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)


def objetivo(cfg, fecha, datos, tareas_sp=None):
    """Base minutes for that weekday + debt carried from previous days.
    With objetivo_desde_sp: the base is the sum of today's SP study estimates (between base and 2x base)."""
    pcfg = cfg.get("plan_diario", {})
    base = pcfg.get("objetivo_min", {}).get(DIAS[fecha.weekday()], 0)
    # Targets set in the app: they can only raise the config value
    try:
        with open(PLAN_CONFIG) as f:
            base = max(base, int(json.load(f).get("objetivo_min", {}).get(DIAS[fecha.weekday()], 0)))
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    # Claude's own floor (periodic evaluation): on weekdays the target never goes below it,
    # whatever the config or SP say
    if fecha.weekday() < 5:
        from .evaluacion_periodica import piso_actual
        base = max(base, piso_actual())
    if pcfg.get("objetivo_desde_sp", False) and tareas_sp and base > 0:
        suma = sum(t["estimado"] for t in tareas_sp if not t["titulo"].startswith(DEUDA_TITULO))
        if suma > 0:
            base = min(2 * base, max(base, suma))
    dia = datos["dias"].get(fecha.isoformat())
    if dia is not None:
        return dia["objetivo"], dia["deuda_entrada"]
    return base + datos.get("deuda_min", 0), datos.get("deuda_min", 0)


def minutos_verificados(muestras, segundos_muestra):
    """Samples taken while the watcher was really watching (state 'vigilando')."""
    n = 0
    for m in muestras:
        if m.get("s") and m.get("e", "vigilando") == "vigilando":
            n = n + 1
    return round(n * segundos_muestra / 60)


def cerrar_dia(cfg, fecha, hecho):
    """End of the day: what is missing becomes debt (with interest) for tomorrow."""
    pcfg = cfg.get("plan_diario", {})
    datos = cargar()
    if fecha.isoformat() in datos["dias"] and datos["dias"][fecha.isoformat()].get("cerrado"):
        return datos["dias"][fecha.isoformat()]
    # Days before the plan started are free: no target, no debt (bug fixed 2026-12-01: the midnight
    # close did not check `desde` and charged 120 min of debt for a free day)
    if fecha.isoformat() < pcfg.get("desde", "2000-01-01"):
        datos["dias"][fecha.isoformat()] = {"objetivo": 0, "deuda_entrada": 0, "hecho": hecho, "resultado": "libre",
                                            "deuda_salida": 0, "racha": 0, "cerrado": True}
        guardar(datos)
        return datos["dias"][fecha.isoformat()]
    obj, deuda_entrada = objetivo(cfg, fecha, datos)
    falta = max(0, obj - hecho)
    if falta > 0:
        deuda = min(pcfg.get("deuda_maxima_min", 120), round(falta * (1 + pcfg.get("interes", 0.25))))
        resultado = "no cumplido" if hecho < obj * 0.5 else "parcial"
    else:
        deuda = 0
        resultado = "cumplido"
    racha = 0
    if resultado == "cumplido":
        anterior = datos["dias"].get((fecha - datetime.timedelta(days=1)).isoformat())
        racha = (anterior or {}).get("racha", 0) + 1
    datos["dias"][fecha.isoformat()] = {"objetivo": obj, "deuda_entrada": deuda_entrada, "hecho": hecho,
                                        "resultado": resultado, "deuda_salida": deuda, "racha": racha,
                                        "cerrado": True}
    datos["deuda_min"] = deuda
    guardar(datos)
    return datos["dias"][fecha.isoformat()]


def cerrar_pendientes(cfg, muestras_de):
    """Close every unclosed day from the plan start up to yesterday (PC was off at 22:00 or at midnight).
    Turning the PC off no longer skips the debt. muestras_de(fecha) -> raw bitácora samples of that day."""
    pcfg = cfg.get("plan_diario", {})
    desde = pcfg.get("desde", "")
    if not desde:
        return []
    datos = cargar()
    fecha = datetime.date.fromisoformat(desde)
    ayer = datetime.date.today() - datetime.timedelta(days=1)
    cerrados = []
    ultimo = None
    while fecha <= ayer:
        if not datos["dias"].get(fecha.isoformat(), {}).get("cerrado"):
            hecho = minutos_verificados(muestras_de(fecha.isoformat()), 5)
            ultimo = cerrar_dia(cfg, fecha, hecho)
            cerrados.append(fecha.isoformat())
            datos = cargar()
        fecha = fecha + datetime.timedelta(days=1)
    if ultimo is not None and pcfg.get("deuda_en_sp", True):
        actualizar_deuda_en_sp(ultimo["deuda_salida"], cerrados[-1])
    return cerrados


def _entorno_grafico():
    """Display variables as the user session has them NOW (the service may predate Hyprland)."""
    env = dict(os.environ)
    try:
        out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True,
                             timeout=5).stdout
        for linea in out.splitlines():
            clave, _, valor = linea.partition("=")
            if clave in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE",
                         "XDG_RUNTIME_DIR"):
                env[clave] = valor
    except (subprocess.SubprocessError, OSError):
        pass
    return env


def _app_abierta():
    r = subprocess.run(["pgrep", "-f", "^/usr/bin/python3 " + APP], capture_output=True)
    return r.returncode == 0


class Supervisor:
    """Checked every minute by the bitácora service."""

    def __init__(self):
        self.sp = DatosSP()
        self.ultimo_aviso = 0.0
        self.avisos = 0
        self.felicitado = ""
        self.popup = None

    def revisar(self, cfg, muestras_hoy, segundos_muestra, ahora_cat, inactivo_s):
        pcfg = cfg.get("plan_diario", {})
        if not pcfg.get("activo", True):
            return None
        hoy = datetime.date.today()
        ahora = datetime.datetime.now()
        datos = cargar()
        datos_sp = self.sp.obtener()
        tareas_sp = tareas_de_hoy(cfg, datos_sp)
        self.fotos_y_evaluacion(cfg, datos_sp)
        obj, deuda = objetivo(cfg, hoy, datos, tareas_sp)
        if hoy.isoformat() < pcfg.get("desde", "2000-01-01"):
            obj = 0   # the plan has not started yet: the day is free
            deuda = 0
        hecho = minutos_verificados(muestras_hoy, segundos_muestra)
        inicio = _hora(pcfg.get("hora_inicio", "10:00"), hoy)
        limite = _hora(pcfg.get("hora_limite", "22:00"), hoy)
        fraccion = 0.0
        if ahora > inicio:
            fraccion = min(1.0, (ahora - inicio).total_seconds() / max(1, (limite - inicio).total_seconds()))
        esperado = round(obj * fraccion * pcfg.get("tolerancia_ritmo", 0.8))
        en_sesion = bool(muestras_hoy) and bool(muestras_hoy[-1].get("s")) \
            and time.time() - muestras_hoy[-1]["t"] < 30
        por_tarea = minutos_por_tarea(muestras_hoy, segundos_muestra)
        tareas = [{"titulo": t["titulo"], "estimado": t["estimado"], "hecho": por_tarea.get(t["titulo"], 0)}
                  for t in tareas_sp]
        estado = {"fecha": hoy.isoformat(), "objetivo": obj, "deuda": deuda, "hecho": hecho, "tareas": tareas,
                  "esperado": esperado, "limite": pcfg.get("hora_limite", "22:00"), "ts": int(time.time()),
                  "racha": (datos["dias"].get((hoy - datetime.timedelta(days=1)).isoformat()) or {}).get("racha", 0)}
        os.makedirs(os.path.dirname(HOY), exist_ok=True)
        with open(HOY, "w") as f:
            json.dump(estado, f)

        # The plan starts on the configured date (no nagging or debt before that)
        if hoy.isoformat() < pcfg.get("desde", "2000-01-01"):
            return estado

        # Close the day at the deadline
        if ahora >= limite:
            if not datos["dias"].get(hoy.isoformat(), {}).get("cerrado"):
                r = cerrar_dia(cfg, hoy, hecho)
                if cfg.get("plan_diario", {}).get("deuda_en_sp", True):
                    actualizar_deuda_en_sp(r["deuda_salida"], hoy.isoformat())
                self._popup(1 if r["resultado"] == "cumplido" else 2,
                            "PLAN DE HOY: " + r["resultado"].upper(),
                            "Hiciste %d de %d min verificados. %s" % (
                                hecho, obj, "¡Racha de %d días!" % r["racha"] if r["racha"] else
                                "Mañana arrancás con %d min de deuda." % r["deuda_salida"]))
            return estado
        if obj <= 0 or ahora < inicio:
            return estado
        if hecho >= obj:
            if self.felicitado != hoy.isoformat():
                self.felicitado = hoy.isoformat()
                self._popup(1, "¡PLAN CUMPLIDO!", "Hiciste %d de %d min. El resto del día es tuyo, sin culpa." % (hecho, obj))
            return estado
        # Not nagging: in a session, away from the PC, or on pace
        if en_sesion or inactivo_s >= cfg.get("bitacora", {}).get("ausente_s", 300) or hecho >= esperado:
            self.avisos = 0
            return estado

        # Behind: nag. More often as the deadline approaches, and twice as often in leisure.
        restante_min = max(1, (limite - ahora).total_seconds() / 60)
        falta = obj - hecho
        cada = max(pcfg.get("recordar_minimo_min", 10),
                   pcfg.get("recordar_cada_min", 30) * min(1.0, restante_min / (falta * 2)))
        if ahora_cat in ("ocio", "muerto"):
            cada = cada / 2
        if time.time() - self.ultimo_aviso < cada * 60:
            return estado
        self.ultimo_aviso = time.time()
        self.avisos = self.avisos + 1
        nivel = 1
        if self.avisos >= 2 or ahora_cat in ("ocio", "muerto"):
            nivel = 2
        if restante_min < falta * 1.5 or self.avisos >= 4:
            nivel = 3
        donde = ""
        if ahora_cat == "ocio":
            donde = " Y en este momento estás en ocio."
        elif ahora_cat == "muerto":
            donde = " Y en este momento estás saltando entre ventanas sin hacer nada."
        sugerida = ""
        pendientes = [t for t in tareas if t["estimado"] > t["hecho"]]
        if pendientes:
            t = max(pendientes, key=lambda x: x["estimado"] - x["hecho"])
            sugerida = " Te toca: %s (%d de %d min)." % (t["titulo"], t["hecho"], t["estimado"])
        texto = ("Llevás %d de %d min de estudio verificado (deuda incluida: %d). Te faltan %d y quedan %d min "
                 "hasta las %s.%s%s Abrí Vigilante y arrancá un pomodoro." % (
                     hecho, obj, deuda, falta, restante_min, pcfg.get("hora_limite", "22:00"), donde, sugerida))
        self._popup(nivel, "ESTUDIÁ" if nivel < 3 else "NO LLEGÁS", texto)
        if not _app_abierta():
            subprocess.Popen(["/usr/bin/python3", APP], env=_entorno_grafico(), stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        return estado

    def fotos_y_evaluacion(self, cfg, datos_sp):
        """Daily snapshot of SP + config (every 10 min, overwritten) and, every N days in the evening,
        Claude's periodic evaluation."""
        from . import evaluacion_periodica as ep
        if time.time() - getattr(self, "ultima_foto", 0) > 600:
            self.ultima_foto = time.time()
            ep.foto_del_dia(cfg, datos_sp)
        ecfg = cfg.get("evaluacion_periodica", {})
        vence = ep.vencimiento(cfg, cargar())
        if ecfg.get("activa", True) and vence is not None and datetime.datetime.now() >= vence \
                and time.time() - getattr(self, "ultimo_intento_eval", 0) > 3600:
            self.ultimo_intento_eval = time.time()
            r, info = ep.evaluar(cfg, ecfg.get("cada_dias", 3))
            if r is not None:
                atrasada = ""
                if (datetime.datetime.now() - vence).total_seconds() > 2 * 3600:
                    atrasada = " (Atrasada: le tocaba el %s, la PC estaba apagada.)" % vence.strftime("%d/%m %H:%M")
                nivel = 1 if r["honestidad"] == "bien" and r["nota"] >= 7 else (3 if r["honestidad"] == "trampa" else 2)
                self._popup(nivel, "EVALUACIÓN DE CLAUDE: %s/10" % r["nota"],
                            "%s Piso desde ahora: %d min por día hábil.%s" % (r["mensaje"][:400], r["piso_min_diario"],
                                                                            atrasada))

    def _popup(self, nivel, titulo, texto):
        if self.popup is not None and self.popup.poll() is None:
            self.popup.terminate()
        env = _entorno_grafico()
        self.popup = subprocess.Popen(["/usr/bin/python3", POPUP, str(nivel), titulo, texto], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        subprocess.Popen(["notify-send", "-a", "Vigilante", "-u", "critical" if nivel >= 2 else "normal",
                          titulo, texto], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def texto_estado():
    """Readable status: today + last 7 days (used by `python -m vigilante.plan_diario` and 'Mi día')."""
    L = []
    try:
        with open(HOY) as f:
            h = json.load(f)
    except (OSError, json.JSONDecodeError):
        h = None
    if h is None or h.get("fecha") != datetime.date.today().isoformat():
        L.append("Plan de hoy: sin datos (¿está corriendo la bitácora?)")
    elif h["objetivo"] <= 0:
        L.append("Plan de hoy: libre")
    else:
        estado = "cumplido ✅" if h["hecho"] >= h["objetivo"] else (
            "al día" if h["hecho"] >= h["esperado"] else "ATRASADO ⚠")
        L.append("Plan de hoy: %d / %d min de estudio verificado (%s)" % (h["hecho"], h["objetivo"], estado))
        L.append("  deuda incluida: %d min · a esta hora deberías llevar ~%d · límite %s · racha %d" % (
            h["deuda"], h["esperado"], h["limite"], h.get("racha", 0)))
    if h and h.get("tareas"):
        L.append("")
        L.append("Tareas de estudio de hoy (Super Productivity):")
        for t in h["tareas"]:
            marca = "✅" if t["estimado"] and t["hecho"] >= t["estimado"] else "  "
            L.append("  %s %-50s %3d / %3d min" % (marca, t["titulo"][:50], t["hecho"], t["estimado"]))
    datos = cargar()
    dias = sorted(datos["dias"].items())[-7:]
    if dias:
        L.append("")
        L.append("Últimos días:")
        for fecha, d in dias:
            L.append("  %s  %3d / %3d min  %-12s deuda→%d  racha %d" % (
                fecha, d["hecho"], d["objetivo"], d["resultado"], d["deuda_salida"], d["racha"]))
    L.append("")
    L.append("Deuda actual para el próximo día: %d min" % datos.get("deuda_min", 0))
    try:
        with open(os.path.join(BASE, "evaluaciones", "ultima.json")) as f:
            u = json.load(f)
        L.append("Última evaluación de Claude (%s): %s/10, honestidad %s · piso %d min/día hábil" % (
            u["fecha"], u["nota"], u["honestidad"], u["piso_min_diario"]))
    except (OSError, json.JSONDecodeError, KeyError):
        L.append("Evaluación de Claude: todavía no hubo (cada 3 días, a la noche)")
    return "\n".join(L)


if __name__ == "__main__":
    print(texto_estado())
