"""Level 0 screen side (Hyprland / Wayland): active window, screenshots, dHash."""

import json
import subprocess

from PIL import Image


def ventana_activa():
    """Return dict with class, title and pid of the focused window (or empty values)."""
    v = {"clase": "", "titulo": "", "pid": 0, "direccion": ""}
    try:
        out = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True,
                             text=True, timeout=5).stdout
        d = json.loads(out)
        v["clase"] = d.get("class", "") or ""
        v["titulo"] = d.get("title", "") or ""
        v["pid"] = d.get("pid", 0) or 0
        v["direccion"] = d.get("address", "") or ""
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        # No window focused (empty workspace) or hyprctl failed
        pass
    return v


def ventanas_visibles():
    """Windows on the workspaces shown right now (one per monitor).

    Returns a list of dicts (clase, titulo, pid, direccion, enfocada, monitor).
    The focused one goes first.
    """
    lista = []
    try:
        mons = json.loads(subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True,
                                         text=True, timeout=5).stdout)
        clientes = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True,
                                             text=True, timeout=5).stdout)
        foco = ventana_activa()["direccion"]
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return lista
    activos = []
    for m in mons:
        activos.append(m["activeWorkspace"]["id"])
    for c in clientes:
        visible = c.get("mapped", True) and not c.get("hidden", False)
        en_pantalla = c["workspace"]["id"] in activos or c.get("pinned", False)
        if visible and en_pantalla and c.get("class", "").lower() != "vigilante-popup":
            v = {"clase": c.get("class", ""), "titulo": c.get("title", ""), "pid": c.get("pid", 0),
                 "direccion": c.get("address", ""), "enfocada": c.get("address") == foco,
                 "monitor": c.get("monitor", 0)}
            if v["enfocada"]:
                lista.insert(0, v)
            else:
                lista.append(v)
    return lista


def capturar(ruta):
    """Full screen capture with grim. Returns True if it worked."""
    try:
        r = subprocess.run(["grim", "-t", "png", "-l", "0", ruta], capture_output=True, timeout=10)
        return r.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def capturar_clase(ruta):
    """Capture only the class window (Meet) at full resolution if it is visible;
    otherwise the full screen. Returns True if it worked."""
    for v in ventanas_visibles():
        if "meet" in v["titulo"].lower():
            try:
                clientes = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True,
                                                     text=True, timeout=5).stdout)
                for c in clientes:
                    if c.get("address") == v["direccion"]:
                        x, y = c["at"]
                        w, h = c["size"]
                        r = subprocess.run(["grim", "-t", "png", "-l", "0", "-g",
                                            "%d,%d %dx%d" % (x, y, w, h), ruta], capture_output=True, timeout=10)
                        return r.returncode == 0
            except (subprocess.SubprocessError, json.JSONDecodeError, OSError, KeyError):
                pass
    return capturar(ruta)


def reducir_jpeg(ruta_entrada, ruta_salida, ancho=1024, calidad=70):
    """Downscale an image to `ancho` px wide and save as compressed JPEG."""
    img = Image.open(ruta_entrada).convert("RGB")
    if img.width > ancho:
        alto = int(img.height * ancho / img.width)
        img = img.resize((ancho, alto), Image.LANCZOS)
    img.save(ruta_salida, "JPEG", quality=calidad, optimize=True)


def dhash(ruta, tam=16):
    """Perceptual difference hash: similar screens give hashes with small distance."""
    img = Image.open(ruta).convert("L").resize((tam + 1, tam), Image.LANCZOS)
    px = list(img.getdata())
    bits = 0
    fila = 0
    while fila < tam:
        col = 0
        while col < tam:
            izq = px[fila * (tam + 1) + col]
            der = px[fila * (tam + 1) + col + 1]
            bits = (bits << 1) | (1 if izq > der else 0)
            col = col + 1
        fila = fila + 1
    return bits


def distancia(h1, h2):
    """Number of different bits between two hashes."""
    return bin(h1 ^ h2).count("1")


def clasificar(cfg, ventana):
    """Compare the window against the lists.

    Returns "prohibida", "sospechosa", "permitida" or "desconocida".
    Prohibited title wins over allowed app (Instagram inside Chrome is prohibited).
    """
    listas = cfg["listas"]
    clase = ventana["clase"].lower()
    titulo = ventana["titulo"].lower()

    for a in listas["apps_prohibidas"]:
        if a in clase:
            return "prohibida"
    for t in listas["titulos_prohibidos"]:
        if t in titulo:
            return "prohibida"
    for t in listas.get("titulos_musica", []):
        if t in titulo:
            # Music tab (nightcore, playlists...): no triggers; Claude still sees it in reviews
            return "musica"
    for t in listas["titulos_sospechosos"]:
        if t in titulo:
            return "sospechosa"
    for t in listas["titulos_permitidos"]:
        if t in titulo:
            return "permitida"
    for a in listas["apps_permitidas"]:
        if a in clase:
            return "permitida"
    return "desconocida"
