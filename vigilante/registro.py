"""Session folder, event log (JSONL) and logging setup."""

import datetime
import json
import logging
import os


def configurar_logs(carpeta):
    os.makedirs(carpeta, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)-10s %(message)s", "%H:%M:%S")
    raiz = logging.getLogger()
    raiz.setLevel(logging.INFO)
    raiz.handlers.clear()
    consola = logging.StreamHandler()
    consola.setFormatter(fmt)
    raiz.addHandler(consola)
    archivo = logging.FileHandler(os.path.join(carpeta, "vigilante.log"))
    archivo.setFormatter(fmt)
    raiz.addHandler(archivo)


class Sesion:
    """One class session: folder with events, captures and reports."""

    def __init__(self, carpeta_base, clase):
        ahora = datetime.datetime.now()
        nombre = ahora.strftime("%Y-%m-%d_%H%M") + "_" + clase["materia"].replace(" ", "-")
        self.carpeta = os.path.join(carpeta_base, nombre)
        self.tmp = os.path.join(self.carpeta, "tmp")            # deleted images (camera)
        self.diapositivas = os.path.join(self.carpeta, "diapositivas")
        os.makedirs(self.tmp, exist_ok=True)
        os.makedirs(self.diapositivas, exist_ok=True)
        self.clase = clase
        self.inicio = ahora
        self.ruta_eventos = os.path.join(self.carpeta, "eventos.jsonl")

    def evento(self, tipo, **datos):
        """Append one event. tipo: local, revision, escalamiento, accion, trampa, sistema..."""
        e = {"hora": datetime.datetime.now().strftime("%H:%M:%S"), "tipo": tipo}
        e.update(datos)
        with open(self.ruta_eventos, "a") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return e

    def eventos(self):
        lista = []
        if os.path.exists(self.ruta_eventos):
            with open(self.ruta_eventos) as f:
                for linea in f:
                    lista.append(json.loads(linea))
        return lista
