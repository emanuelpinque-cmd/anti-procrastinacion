"""Bitácora: activity log for the whole day (local, free: no camera, no Claude).

Runs always (systemd user service), separate from the watcher. Every 5 s it writes the
active window and whether you are touching the PC (keyboard/mouse activity, never WHAT
you type). Each day is summarized into blocks:

    estudio       study apps/pages, or a watcher session running
    ocio          YouTube (not music), social media... in the active window
    musica        a music tab in the active window (nightcore, YouTube Music)
    muerto        "dead time": jumping between windows without staying anywhere
    ausente       no keyboard/mouse for 5+ min (PC left on), unless watching a video
    otro          everything else (terminal, file manager, settings...)

Files (not in git): ~/.local/share/vigilante/bitacora/
    crudo/YYYY-MM-DD.jsonl   raw samples (deleted after 7 days)
    dias/YYYY-MM-DD.json     daily summary (kept)
    dias/YYYY-MM-DD.md       readable daily summary

    uv run python -m vigilante.bitacora            # run the logger
    uv run python -m vigilante.bitacora hoy        # summary of today so far
    uv run python -m vigilante.bitacora resumen 2026-11-30
"""

import datetime
import glob
import json
import os
import select
import struct
import subprocess
import sys
import threading
import time

from . import config as cfgmod
from . import plan_diario

BASE = os.path.expanduser("~/.local/share/vigilante/bitacora")
CRUDO = os.path.join(BASE, "crudo")
DIAS = os.path.join(BASE, "dias")
ESTADO_VIGILANTE = os.path.expanduser("~/.local/state/vigilante/estado_vigilante.json")
APRENDIDAS = os.path.join(BASE, "clasificaciones.json")   # patterns Haiku already classified

MUESTRA_S = 5
CATEGORIAS = ["estudio", "ocio", "musica", "muerto", "otro", "ausente"]


# ---------------------------------------------------------------------- input activity
class Actividad:
    """Last time the keyboard or mouse was used. Reads raw evdev events (only their
    existence, never the keys) from the keyboard/mouse devices. User is in group 'input'."""

    def __init__(self):
        self.ultima = time.time()
        self.fds = {}
        hilo = threading.Thread(target=self._bucle, daemon=True)
        hilo.start()

    def _abrir_dispositivos(self):
        rutas = glob.glob("/dev/input/by-id/*-event-kbd") + glob.glob("/dev/input/by-id/*-event-mouse")
        for ruta in rutas:
            real = os.path.realpath(ruta)
            if real not in self.fds:
                try:
                    self.fds[real] = os.open(real, os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    pass

    def _bucle(self):
        ultima_busqueda = 0.0
        while True:
            # Re-scan now and then (USB devices can be plugged in later)
            if time.time() - ultima_busqueda > 60:
                self._abrir_dispositivos()
                ultima_busqueda = time.time()
            if not self.fds:
                time.sleep(5)
            else:
                listos, _, _ = select.select(list(self.fds.values()), [], [], 5)
                for fd in listos:
                    try:
                        datos = os.read(fd, 24 * 64)
                    except OSError:
                        datos = b""
                    if datos:
                        self.ultima = time.time()
                    else:
                        # Device gone: forget it
                        for ruta, f in list(self.fds.items()):
                            if f == fd:
                                os.close(fd)
                                del self.fds[ruta]

    def inactivo_s(self):
        return int(time.time() - self.ultima)


# ---------------------------------------------------------------------- hyprland
def preparar_hyprland():
    """A service does not inherit HYPRLAND_INSTANCE_SIGNATURE: find the live instance.
    Called again whenever hyprctl fails (Hyprland started later, or was restarted)."""
    base = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid()), "hypr")
    actual = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if actual and os.path.exists(os.path.join(base, actual, ".socket.sock")):
        return
    candidatas = []
    for nombre in os.listdir(base) if os.path.isdir(base) else []:
        socket = os.path.join(base, nombre, ".socket.sock")
        if os.path.exists(socket):
            candidatas.append((os.path.getmtime(os.path.join(base, nombre)), nombre))
    if candidatas:
        candidatas.sort()
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = candidatas[-1][1]


def ventana_activa():
    try:
        d = json.loads(subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True,
                                      timeout=5).stdout)
        return d.get("class", "") or "", d.get("title", "") or "", bool(d.get("fullscreen"))
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return "", "", False


def sesion_vigilante():
    """(materia, estado) of the watcher session running now, or ('', '')."""
    try:
        with open(ESTADO_VIGILANTE) as f:
            d = json.load(f)
        if d.get("materia") and d.get("estado") in ("vigilando", "pausa", "descanso") \
                and time.time() - d.get("ts", 0) < 60:
            return d["materia"], d["estado"]
    except (OSError, json.JSONDecodeError):
        pass
    return "", ""


# ---------------------------------------------------------------------- logger
def pendientes():
    """Days with raw data but no summary (PC was off at midnight): summarize them now."""
    hoy = datetime.date.today().isoformat()
    for ruta in sorted(glob.glob(os.path.join(CRUDO, "*.jsonl"))):
        fecha = os.path.basename(ruta)[:10]
        if fecha < hoy and not os.path.exists(os.path.join(DIAS, fecha + ".json")):
            resumir(fecha)


def registrar():
    preparar_hyprland()
    os.makedirs(CRUDO, exist_ok=True)
    pendientes()
    limpiar()
    try:
        cerrados = plan_diario.cerrar_pendientes(cfgmod.cargar(), cargar_muestras)
        if cerrados:
            print("plan: días cerrados al arrancar:", cerrados, flush=True)
    except Exception as e:
        print("cerrar pendientes falló:", e, flush=True)
    actividad = Actividad()
    ultimo_dia = datetime.date.today()
    ultima_clasificacion = time.time()
    supervisor = plan_diario.Supervisor()
    ultima_revision_plan = 0.0
    hoy_muestras = cargar_muestras(datetime.date.today().isoformat())
    while True:
        # Daily plan: every minute, nag if behind (popups) and close the day at the deadline
        if time.time() - ultima_revision_plan > 60:
            ultima_revision_plan = time.time()
            try:
                cfg = cfgmod.cargar()
                cat = clasificar(hoy_muestras[-1], cfg) if hoy_muestras else "otro"
                supervisor.revisar(cfg, hoy_muestras, MUESTRA_S, cat, actividad.inactivo_s())
            except Exception as e:
                print("plan diario falló:", e, flush=True)
        # A few times a day (every `clasificar_cada_horas`): ask Haiku about unknown windows that already
        # add up to 10+ minutes today. Only calls Claude if there is something new.
        cada = cfgmod.cargar().get("bitacora", {}).get("clasificar_cada_horas", 4) * 3600
        if time.time() - ultima_clasificacion > cada:
            ultima_clasificacion = time.time()
            try:
                cfg = cfgmod.cargar()
                aprender_desconocidos(datetime.date.today().isoformat(), cfg,
                                      cfg.get("bitacora", {}).get("clasificar_minimo_min", 10))
            except Exception as e:  # never let the logger die because of this
                print("clasificar falló:", e, flush=True)
        hoy = datetime.date.today()
        if hoy != ultimo_dia:
            # Close yesterday (and any older pending day) if the 22:00 check did not run
            try:
                plan_diario.cerrar_pendientes(cfgmod.cargar(), cargar_muestras)
            except Exception as e:
                print("cerrar plan falló:", e, flush=True)
            hoy_muestras = []
            # New day: classify yesterday's long unknown windows, summarize it and clean old raw files
            try:
                cfg = cfgmod.cargar()
                aprender_desconocidos(ultimo_dia.isoformat(), cfg,
                                      cfg.get("bitacora", {}).get("clasificar_minimo_min", 10))
            except Exception as e:
                print("clasificar falló:", e, flush=True)
            resumir(ultimo_dia.isoformat())
            limpiar()
            ultimo_dia = hoy
        clase, titulo, pantalla_completa = ventana_activa()
        if not clase and not titulo:
            # hyprctl failed or no window focused: maybe Hyprland is (re)starting
            preparar_hyprland()
        muestra = {"t": int(time.time()), "c": clase, "w": titulo[:160], "i": actividad.inactivo_s()}
        if pantalla_completa:
            muestra["fs"] = 1
        sesion, estado_sesion = sesion_vigilante()
        if sesion:
            muestra["s"] = sesion[:80]
            muestra["e"] = estado_sesion
        with open(os.path.join(CRUDO, hoy.isoformat() + ".jsonl"), "a") as f:
            f.write(json.dumps(muestra, ensure_ascii=False) + "\n")
        hoy_muestras.append(muestra)
        time.sleep(MUESTRA_S)


def cargar_muestras(fecha):
    muestras = []
    ruta = os.path.join(CRUDO, fecha + ".jsonl")
    if os.path.exists(ruta):
        with open(ruta) as f:
            for linea in f:
                try:
                    muestras.append(json.loads(linea))
                except json.JSONDecodeError:
                    pass
    return muestras


def limpiar(dias=7):
    """Raw samples older than N days are deleted (the daily summary stays)."""
    limite = datetime.date.today() - datetime.timedelta(days=dias)
    for ruta in glob.glob(os.path.join(CRUDO, "*.jsonl")):
        try:
            fecha = datetime.date.fromisoformat(os.path.basename(ruta)[:10])
        except ValueError:
            continue
        resumen = os.path.join(DIAS, fecha.isoformat() + ".json")
        if fecha < limite and os.path.exists(resumen):
            os.remove(ruta)


# ---------------------------------------------------------------------- classification
def _contiene(texto, lista):
    texto = texto.lower()
    for x in lista:
        if x.lower() in texto:
            return True
    return False


def _sin_navegador(titulo):
    """'Page - Google Chrome' -> 'Page' (the browser name is not useful to classify)."""
    for sufijo in (" - Google Chrome", " — Mozilla Firefox", " - Mozilla Firefox", " - Chromium"):
        if titulo.endswith(sufijo):
            return titulo[:-len(sufijo)]
    return titulo


def cargar_aprendidas():
    try:
        with open(APRENDIDAS) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"patrones": {}, "titulos": {}}


_APRENDIDAS = {"datos": None, "ts": 0}


def aprendidas():
    """Cached for 60 s (the file changes only when Haiku classifies something new)."""
    if _APRENDIDAS["datos"] is None or time.time() - _APRENDIDAS["ts"] > 60:
        _APRENDIDAS["datos"] = cargar_aprendidas()
        _APRENDIDAS["ts"] = time.time()
    return _APRENDIDAS["datos"]


def clasificar(m, cfg):
    """Category of one sample (before the dead-time pass)."""
    b = cfg.get("bitacora", {})
    listas = cfg.get("listas", {})
    viendo_video = m.get("fs") and _contiene(m["w"], ["youtube", "netflix", "twitch", "prime video", "disney"])
    if m["i"] >= b.get("ausente_s", 300) and not viendo_video:
        return "ausente"
    if m.get("s"):
        return "estudio"
    if _contiene(m["w"], listas.get("titulos_musica", [])) or "music.youtube" in m["w"].lower() \
            or "youtube music" in m["w"].lower():
        return "musica"
    if _contiene(m["w"], b.get("ocio_titulos", [])) or _contiene(m["c"], b.get("ocio_apps", [])):
        return "ocio"
    if _contiene(m["w"], b.get("estudio_titulos", [])) or _contiene(m["c"], b.get("estudio_apps", [])):
        return "estudio"
    # Learned by Haiku: exact title first, then general patterns
    ap = aprendidas()
    clave = m["c"] + "|" + _sin_navegador(m["w"])
    if clave in ap["titulos"]:
        return ap["titulos"][clave]
    for patron, cat in ap["patrones"].items():
        if patron.lower() in m["w"].lower() or patron.lower() == m["c"].lower():
            return cat
    return "otro"


ESQUEMA_CLASIFICAR = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "categoria": {"type": "string", "enum": ["estudio", "ocio", "musica", "otro"]},
                    "patron": {"type": "string"},
                },
                "required": ["n", "categoria", "patron"],
            },
        },
    },
    "required": ["items"],
}


def aprender_desconocidos(fecha, cfg, minimo_min=10):
    """Windows still 'otro' that add up to `minimo_min` minutes today -> ask Haiku (text only, no
    screenshots) whether they are study or leisure, and remember the answer for good."""
    from . import claude_cli
    ruta = os.path.join(CRUDO, fecha + ".jsonl")
    if not os.path.exists(ruta):
        return 0
    tiempo = {}
    with open(ruta) as f:
        for linea in f:
            try:
                m = json.loads(linea)
            except json.JSONDecodeError:
                continue
            if m.get("w") and clasificar(m, cfg) == "otro":
                clave = m["c"] + "|" + _sin_navegador(m["w"])
                tiempo[clave] = tiempo.get(clave, 0) + MUESTRA_S
    ap = cargar_aprendidas()
    pendientes = [k for k, s in sorted(tiempo.items(), key=lambda x: -x[1])
                  if s >= minimo_min * 60 and k not in ap["titulos"] and k not in ap.get("revisados", {})][:15]
    if not pendientes:
        return 0
    per = cfg.get("personal", {})
    materias = [c["materia"] for c in cfg.get("clases", [])]
    lineas = ["%d. app=%s | título=%s | %d min hoy" % (i, k.split("|", 1)[0], k.split("|", 1)[1][:120],
                                                       tiempo[k] // 60) for i, k in enumerate(pendientes)]
    texto = ("Clasificá estas ventanas en las que un estudiante pasó tiempo hoy.\n"
             "Él: %s. Materias/temas: %s. Objetivos: %s.\n"
             "Categorías: estudio (material de la facultad, programar sus proyectos, documentación, trámites "
             "de la carrera), ocio (entretenimiento, redes, videos que no son de estudio, compras, juegos), "
             "musica (reproducir música), otro (herramientas del sistema, configuración, cosas neutras).\n"
             "'patron': un texto corto y general que identifique al sitio o app para clasificar futuras "
             "ventanas parecidas (ej. el dominio o el nombre de la app). Vacío si el título es demasiado "
             "específico o ambiguo.\n\n%s" % (
                 per.get("quien", "estudiante"), ", ".join(materias) or "sus materias",
                 "; ".join(per.get("objetivos", [])), "\n".join(lineas)))
    m = cfg["modelos"]
    res, info = claude_cli.consultar(m["rutina"], "Clasificás actividad de una PC. Respondé solo el JSON pedido.",
                                     texto, [], ESQUEMA_CLASIFICAR, m.get("timeout_segundos", 90))
    if res is None:
        return 0
    ap.setdefault("revisados", {})
    nuevos = 0
    for it in res["items"]:
        if 0 <= it["n"] < len(pendientes):
            clave = pendientes[it["n"]]
            ap["titulos"][clave] = it["categoria"]
            ap["revisados"][clave] = fecha
            patron = it["patron"].strip()
            # Only reasonably specific patterns (avoid things like "a" or "google")
            if len(patron) >= 5 and patron.lower() not in ("google", "chrome", "google chrome", "firefox"):
                ap["patrones"][patron] = it["categoria"]
            nuevos = nuevos + 1
    os.makedirs(BASE, exist_ok=True)
    with open(APRENDIDAS, "w") as f:
        json.dump(ap, f, ensure_ascii=False, indent=1)
    _APRENDIDAS["datos"] = None
    with open(os.path.join(BASE, "consumo.jsonl"), "a") as f:
        f.write(json.dumps({"ts": int(time.time()), "uso": "clasificar", "tokens_in": info["tokens_in"],
                            "tokens_out": info["tokens_out"], "items": nuevos}) + "\n")
    return nuevos


def _marcar_tiempo_muerto(muestras, cats, cfg):
    """Dead time: windows of 3+ minutes jumping between windows (many switches, no study)."""
    b = cfg.get("bitacora", {})
    ventana = b.get("muerto_ventana_s", 180)
    cambios_min = b.get("muerto_cambios", 6)
    n = len(muestras)
    i = 0
    while i < n:
        # Count window switches in the next `ventana` seconds
        j = i
        cambios = 0
        hay_estudio = False
        while j + 1 < n and muestras[j + 1]["t"] - muestras[i]["t"] <= ventana:
            if (muestras[j + 1]["c"], muestras[j + 1]["w"]) != (muestras[j]["c"], muestras[j]["w"]):
                cambios = cambios + 1
            if cats[j] == "estudio":
                hay_estudio = True
            j = j + 1
        if cambios >= cambios_min and not hay_estudio:
            k = i
            while k <= j:
                if cats[k] in ("otro", "ocio"):
                    cats[k] = "muerto"
                k = k + 1
        i = i + 1
    return cats


def _bloques(muestras, cats, minimo_s=120):
    """Consecutive samples of the same category -> blocks; tiny blocks are merged into neighbors."""
    bloques = []
    for m, c in zip(muestras, cats):
        if bloques and bloques[-1]["cat"] == c and m["t"] - bloques[-1]["fin"] <= 3 * MUESTRA_S:
            bloques[-1]["fin"] = m["t"]
            bloques[-1]["ventanas"][m["w"] or m["c"]] = bloques[-1]["ventanas"].get(m["w"] or m["c"], 0) + 1
        else:
            bloques.append({"cat": c, "inicio": m["t"], "fin": m["t"], "ventanas": {m["w"] or m["c"]: 1}})
    # Merge blocks shorter than `minimo_s` into the previous one
    limpios = []
    for bl in bloques:
        if limpios and bl["fin"] - bl["inicio"] < minimo_s:
            limpios[-1]["fin"] = bl["fin"]
            for w, k in bl["ventanas"].items():
                limpios[-1]["ventanas"][w] = limpios[-1]["ventanas"].get(w, 0) + k
        elif limpios and limpios[-1]["cat"] == bl["cat"]:
            limpios[-1]["fin"] = bl["fin"]
            for w, k in bl["ventanas"].items():
                limpios[-1]["ventanas"][w] = limpios[-1]["ventanas"].get(w, 0) + k
        else:
            limpios.append(bl)
    for bl in limpios:
        top = sorted(bl["ventanas"].items(), key=lambda x: -x[1])[:3]
        bl["principal"] = [w for w, _ in top]
        bl["min"] = round((bl["fin"] - bl["inicio"] + MUESTRA_S) / 60)
        del bl["ventanas"]
    return limpios


def resumir(fecha, cfg=None):
    """Build the daily summary (json + md). Returns the summary dict or None."""
    if cfg is None:
        cfg = cfgmod.cargar()
    ruta = os.path.join(CRUDO, fecha + ".jsonl")
    if not os.path.exists(ruta):
        return None
    muestras = []
    with open(ruta) as f:
        for linea in f:
            try:
                muestras.append(json.loads(linea))
            except json.JSONDecodeError:
                pass
    if not muestras:
        return None
    cats = [clasificar(m, cfg) for m in muestras]
    cats = _marcar_tiempo_muerto(muestras, cats, cfg)
    totales = {c: 0 for c in CATEGORIAS}
    for c in cats:
        totales[c] = totales[c] + MUESTRA_S
    totales_min = {c: round(s / 60) for c, s in totales.items()}
    bloques = _bloques(muestras, cats)

    # Dead time and leisure moments, with what came right before (patterns)
    momentos = []
    i = 0
    while i < len(bloques):
        bl = bloques[i]
        if bl["cat"] in ("muerto", "ocio") and bl["min"] >= 5:
            antes = bloques[i - 1] if i > 0 else None
            momentos.append({
                "hora": datetime.datetime.fromtimestamp(bl["inicio"]).strftime("%H:%M"),
                "cat": bl["cat"], "min": bl["min"], "que": bl["principal"][:2],
                "antes": "%s (%s)" % (antes["cat"], (antes["principal"] or [""])[0][:50]) if antes else "",
            })
        i = i + 1

    resumen = {"fecha": fecha, "totales_min": totales_min, "bloques": [
        {"inicio": datetime.datetime.fromtimestamp(b["inicio"]).strftime("%H:%M"),
         "fin": datetime.datetime.fromtimestamp(b["fin"]).strftime("%H:%M"),
         "cat": b["cat"], "min": b["min"], "principal": b["principal"]} for b in bloques],
        "momentos": momentos}
    os.makedirs(DIAS, exist_ok=True)
    with open(os.path.join(DIAS, fecha + ".json"), "w") as f:
        json.dump(resumen, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DIAS, fecha + ".md"), "w") as f:
        f.write(markdown(resumen))
    return resumen


ICONOS = {"estudio": "📚", "ocio": "📺", "musica": "🎵", "muerto": "🌀", "otro": "💻", "ausente": "💤"}


def markdown(r):
    t = r["totales_min"]
    activo = sum(v for k, v in t.items() if k != "ausente")
    L = ["# Bitácora — %s" % r["fecha"], ""]
    L.append("| | Minutos | % del tiempo activo |")
    L.append("|---|---|---|")
    for c in ["estudio", "ocio", "musica", "muerto", "otro"]:
        L.append("| %s %s | %d | %d%% |" % (ICONOS[c], c, t[c], round(100 * t[c] / activo) if activo else 0))
    L.append("| %s ausente (PC prendida sin uso) | %d | — |" % (ICONOS["ausente"], t["ausente"]))
    L.append("")
    if r["momentos"]:
        L.append("## Ocio y tiempo muerto (5 min o más)")
        L.append("")
        for m in r["momentos"]:
            L.append("- **%s** %s %s %d min: %s — antes: %s" % (m["hora"], ICONOS[m["cat"]], m["cat"], m["min"],
                                                                 " / ".join(x[:60] for x in m["que"]), m["antes"]))
        L.append("")
    L.append("## El día")
    L.append("")
    L.append("```")
    for b in r["bloques"]:
        L.append("%s-%s  %s %-8s %4d min  %s" % (b["inicio"], b["fin"], ICONOS[b["cat"]], b["cat"], b["min"],
                                                 (b["principal"] or [""])[0][:70]))
    L.append("```")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    orden = sys.argv[1] if len(sys.argv) > 1 else "registrar"
    if orden == "registrar":
        registrar()
    elif orden == "hoy":
        r = resumir(datetime.date.today().isoformat())
        print(plan_diario.texto_estado())
        print()
        print(markdown(r) if r else "Todavía no hay datos de hoy.")
    elif orden == "clasificar":
        n = aprender_desconocidos(datetime.date.today().isoformat(), cfgmod.cargar(),
                                  int(sys.argv[2]) if len(sys.argv) > 2 else 10)
        print("clasificadas:", n)
        print(json.dumps(cargar_aprendidas(), ensure_ascii=False, indent=1)[:1500])
    elif orden == "resumen":
        r = resumir(sys.argv[2])
        print(markdown(r) if r else "No hay datos de ese día.")
