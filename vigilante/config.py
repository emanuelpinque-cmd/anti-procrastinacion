"""Config loading and class schedule helpers."""

import datetime
import os
import tomllib

DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]

# Project root (folder that contains vigilante/)
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ruta_config_por_defecto():
    # Production path first (root owned), then the dev copy in the project
    if os.path.exists("/etc/anti-procrastinacion/config.toml"):
        return "/etc/anti-procrastinacion/config.toml"
    return os.path.join(RAIZ, "config.toml")


def cargar(ruta=None):
    if ruta is None:
        ruta = ruta_config_por_defecto()
    with open(ruta, "rb") as f:
        cfg = tomllib.load(f)
    # Personal/local values (not in git) override the public config, section by section
    local = os.path.join(os.path.dirname(ruta), "config.local.toml")
    if os.path.exists(local):
        with open(local, "rb") as f:
            for seccion, valores in tomllib.load(f).items():
                if isinstance(valores, dict) and isinstance(cfg.get(seccion), dict):
                    cfg[seccion].update(valores)
                else:
                    cfg[seccion] = valores
    cfg["_ruta"] = ruta
    # Tweaks made by the end-of-session audit (kept apart, can be undone by deleting the file)
    from .auditoria import aplicar_ajustes
    return aplicar_ajustes(cfg)


def _hora(texto):
    h, m = texto.split(":")
    return datetime.time(int(h), int(m))


def clase_actual(cfg, ahora=None):
    """Return the [[clases]] entry happening now, or None."""
    if ahora is None:
        ahora = datetime.datetime.now()
    dia = DIAS[ahora.weekday()]
    hora = ahora.time()
    for c in cfg.get("clases", []):
        if c["dia"] == dia and _hora(c["inicio"]) <= hora < _hora(c["fin"]):
            return c
    return None


def clase_de_prueba(minutos=5):
    """Fake class used by --test: starts now and lasts N minutes."""
    ahora = datetime.datetime.now()
    fin = ahora + datetime.timedelta(minutes=minutos)
    return {
        "dia": DIAS[ahora.weekday()],
        "inicio": ahora.strftime("%H:%M"),
        "fin": fin.strftime("%H:%M"),
        "fin_dt": fin,
        "materia": "Prueba",
        "descripcion": "Clase simulada para probar el vigilante. El usuario debería estar "
                       "mirando material de estudio o este proyecto.",
    }


def fin_de_clase(clase):
    """datetime when the class ends (today)."""
    if "fin_dt" in clase:
        return clase["fin_dt"]
    hoy = datetime.date.today()
    return datetime.datetime.combine(hoy, _hora(clase["fin"]))
