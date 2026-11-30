"""Learned phone filter on top of the local detector (self-learning with Claude's labels).

YOLOX gives raw detections. From them we build a few numbers ("features") and a small
logistic regression decides "phone in use: yes/no". It learns from:
  - photos labeled by hand   (models/dataset/celular, models/dataset/sin_celular)
  - every Claude review      (Haiku answers celular_en_mano: true/false for that photo)
so false alarms (phone lying on the desk, a dark object...) are learned and stop triggering.

Files (not in git): models/aprendizaje/ejemplos.jsonl, models/aprendizaje/filtro_celular.json

    uv run python -m vigilante.aprendizaje importar   # load the labeled photo folders
    uv run python -m vigilante.aprendizaje entrenar   # train and show the accuracy
    uv run python -m vigilante.aprendizaje estado
    uv run python -m vigilante.aprendizaje sesion     # guided photo session with popups
"""

import json
import os
import time

import numpy as np

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(RAIZ, "models", "aprendizaje")
EJEMPLOS = os.path.join(DIR, "ejemplos.jsonl")
IMPORTADAS = os.path.join(DIR, "importadas.txt")   # photos already turned into examples
POPUP = os.path.join(RAIZ, "vigilante", "popup.py")
MODELO = os.path.join(DIR, "filtro_celular.json")

NOMBRES = ["celular_max", "celular_suma", "n_celulares", "dentro_persona", "altura_en_persona",
           "tamano_rel", "persona_max"]

COCO_PERSONA = 0
COCO_CELULAR = 67


def caracteristicas(detecciones):
    """Numbers that describe 'is there a phone in use' from YOLOX detections.

    detecciones: list of (clase, score, (x, y, w, h)) with a LOW threshold (0.15),
    so weak phones are also seen.
    """
    personas = [d for d in detecciones if d[0] == COCO_PERSONA]
    celulares = [d for d in detecciones if d[0] == COCO_CELULAR]
    persona_max = 0.0
    caja_p = None
    for clase, s, caja in personas:
        if s > persona_max:
            persona_max = s
            caja_p = caja
    celular_max = 0.0
    caja_c = None
    suma = 0.0
    for clase, s, caja in celulares:
        suma = suma + s
        if s > celular_max:
            celular_max = s
            caja_c = caja
    dentro = 0.0
    altura = 0.0
    tamano = 0.0
    if caja_c is not None and caja_p is not None:
        cx, cy, cw, ch = caja_c
        px, py, pw, ph = caja_p
        # Fraction of the phone box inside the person box (in the hands -> close to 1)
        ix = max(0, min(cx + cw, px + pw) - max(cx, px))
        iy = max(0, min(cy + ch, py + ph) - max(cy, py))
        dentro = (ix * iy) / max(1.0, cw * ch)
        # Vertical position of the phone center inside the person box (0 = head, 1 = bottom)
        altura = min(1.5, max(-0.5, (cy + ch / 2 - py) / max(1.0, ph)))
        tamano = min(1.0, (cw * ch) / max(1.0, pw * ph))
    return [celular_max, min(2.0, suma), min(3, len(celulares)), dentro, altura, tamano, persona_max]


def agregar(features, etiqueta, fuente, ref=None):
    """ref: name of the photo the example came from (so the audit can re-check it)."""
    os.makedirs(DIR, exist_ok=True)
    d = {"f": [round(x, 4) for x in features], "y": int(etiqueta), "fuente": fuente, "ts": int(time.time())}
    if ref:
        d["ref"] = ref
    with open(EJEMPLOS, "a") as f:
        f.write(json.dumps(d) + "\n")


def cargar_ejemplos():
    X = []
    y = []
    if os.path.exists(EJEMPLOS):
        with open(EJEMPLOS) as f:
            for linea in f:
                d = json.loads(linea)
                X.append(d["f"])
                y.append(d["y"])
    return np.array(X, dtype=np.float64), np.array(y, dtype=np.float64)


REGLA = 0.30   # plain rule: phone score >= this


def _ajustar(X, y):
    """Logistic regression with gradient descent, standardized features, balanced classes."""
    media = X.mean(0)
    desv = X.std(0) + 1e-6
    Z = (X - media) / desv
    # Balanced weights: both classes count the same
    pesos_clase = np.where(y == 1, len(y) / (2 * y.sum()), len(y) / (2 * (len(y) - y.sum())))
    w = np.zeros(Z.shape[1])
    b = 0.0
    paso = 0.1
    i = 0
    while i < 3000:
        p = 1 / (1 + np.exp(-(Z @ w + b)))
        error = (p - y) * pesos_clase
        w = w - paso * (Z.T @ error / len(y) + 0.01 * w)
        b = b - paso * error.mean()
        i = i + 1
    return w, b, media, desv


def _prob(X, w, b, media, desv):
    return 1 / (1 + np.exp(-(((X - media) / desv) @ w + b)))


def entrenar(min_ejemplos=20, umbral=0.6):
    """Train the filter and compare it, with 5-fold cross-validation (photos it did not see),
    against the plain rule. The filter is used only if it wins ("usar": true).
    Returns the saved model dict, or None if there is not enough data."""
    X, y = cargar_ejemplos()
    if len(y) < min_ejemplos or y.sum() == 0 or y.sum() == len(y):
        return None
    orden = np.random.RandomState(0).permutation(len(y))
    pliegues = np.array_split(orden, 5)
    aciertos = 0
    for prueba in pliegues:
        m = np.ones(len(y), bool)
        m[prueba] = False
        if y[m].sum() == 0 or y[m].sum() == m.sum():
            continue
        w, b, media, desv = _ajustar(X[m], y[m])
        aciertos = aciertos + int(((_prob(X[prueba], w, b, media, desv) >= umbral) == (y[prueba] == 1)).sum())
    acierto_cv = aciertos / len(y)
    acierto_regla = float(((X[:, 0] >= REGLA) == (y == 1)).mean())
    w, b, media, desv = _ajustar(X, y)
    acierto = float(((_prob(X, w, b, media, desv) >= umbral) == (y == 1)).mean())
    modelo = {"w": w.tolist(), "b": float(b), "media": media.tolist(), "desv": desv.tolist(),
              "n": int(len(y)), "positivos": int(y.sum()), "acierto": round(acierto, 3),
              "acierto_cv": round(acierto_cv, 3), "acierto_regla": round(acierto_regla, 3),
              "usar": acierto_cv > acierto_regla,
              "nombres": NOMBRES, "ts": int(time.time())}
    os.makedirs(DIR, exist_ok=True)
    with open(MODELO, "w") as f:
        json.dump(modelo, f, indent=1)
    return modelo


class Filtro:
    """Loads the trained model (if any) and gives P(phone in use)."""

    def __init__(self):
        self.modelo = None
        self.recargar()

    def recargar(self):
        try:
            with open(MODELO) as f:
                self.modelo = json.load(f)
        except (OSError, json.JSONDecodeError):
            self.modelo = None

    def listo(self):
        """True only if the trained filter beats the plain rule on unseen photos."""
        return self.modelo is not None and self.modelo.get("usar", False)

    def prob(self, features):
        m = self.modelo
        z = (np.array(features) - np.array(m["media"])) / np.array(m["desv"])
        return float(1 / (1 + np.exp(-(z @ np.array(m["w"]) + m["b"]))))


def importar_carpetas():
    """Labeled photo folders -> examples (runs the detector on each photo)."""
    import cv2
    from .detector import Detector, ruta_modelo_por_defecto
    det = Detector(ruta_modelo_por_defecto(), 0.15)
    ya = set()
    if os.path.exists(IMPORTADAS):
        with open(IMPORTADAS) as f:
            ya = set(linea.strip() for linea in f)
    total = 0
    os.makedirs(DIR, exist_ok=True)
    registro = open(IMPORTADAS, "a")
    for carpeta, etiqueta in (("celular", 1), ("sin_celular", 0)):
        ruta = os.path.join(RAIZ, "models", "dataset", carpeta)
        if not os.path.isdir(ruta):
            continue
        for nombre in sorted(os.listdir(ruta)):
            clave = carpeta + "/" + nombre
            if clave in ya:
                continue
            frame = cv2.imread(os.path.join(ruta, nombre))
            if frame is None:
                continue
            agregar(caracteristicas(det.detectar(frame)), etiqueta, "manual")
            registro.write(clave + "\n")
            total = total + 1
    registro.close()
    return total


def sesion_de_fotos(n=20, espera=8):
    """Guided photo session with popups: first using the phone, then not. Then retrain."""
    import subprocess
    import cv2
    from .camara import Camara

    def popup(nivel, titulo, texto):
        return subprocess.Popen(["/usr/bin/python3", POPUP, str(nivel), titulo, texto],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    cam = Camara({}, mantener_abierta=True)
    pasos = (("celular", "AGARRÁ EL CELULAR",
              "Usalo como lo usás normalmente (mirándolo, escribiendo). En %d s saco %d fotos." % (espera, n)),
             ("sin_celular", "DEJÁ EL CELULAR",
              "Dejalo sobre la mesa y trabajá normal (mirá la pantalla o escribí). En %d s saco %d fotos." % (espera, n)))
    from .detector import Detector, ruta_modelo_por_defecto
    det = Detector(ruta_modelo_por_defecto(), 0.15)
    descartadas = 0
    for carpeta, titulo, texto in pasos:
        p = popup(1, titulo, texto)
        time.sleep(espera)
        p.terminate()
        # The sign stays on screen while the photos are taken
        p = popup(2 if carpeta == "celular" else 1, titulo, "Sacando fotos... no cambies hasta que se cierre este cartel.")
        ruta = os.path.join(RAIZ, "models", "dataset", carpeta)
        os.makedirs(ruta, exist_ok=True)
        i = 0
        while i < n:
            frame, error = cam.capturar()
            if frame is not None:
                guardar = True
                if carpeta == "celular":
                    # If the detector does not see any phone at all, he was probably not holding it
                    puntaje = max([s for c, s, b in det.detectar(frame) if c == COCO_CELULAR] + [0.0])
                    if puntaje < 0.15:
                        guardar = False
                        descartadas = descartadas + 1
                if guardar:
                    nombre = time.strftime("%Y%m%d_%H%M%S_") + str(i) + ".jpg"
                    cv2.imwrite(os.path.join(ruta, nombre), frame)
            i = i + 1
            time.sleep(1)
        p.terminate()
    cam.cerrar()
    nuevas = importar_carpetas()
    modelo = entrenar()
    texto = "Listo: %d fotos nuevas (%d descartadas: no se veía el celular)." % (nuevas, descartadas)
    if modelo:
        texto = texto + " Filtro reentrenado con %d ejemplos (acierto %d%%)." % (modelo["n"], round(modelo["acierto"] * 100))
    subprocess.Popen(["notify-send", "-a", "Vigilante", "Sesión de fotos", texto])
    print(texto)
    return texto


if __name__ == "__main__":
    import sys
    orden = sys.argv[1] if len(sys.argv) > 1 else "estado"
    if orden == "sesion":
        sesion_de_fotos()
    if orden == "importar":
        print("ejemplos importados:", importar_carpetas())
    if orden in ("importar", "entrenar"):
        m = entrenar()
        if m is None:
            print("faltan ejemplos (hacen falta >= 20 y de las dos clases)")
        else:
            print("entrenado con %d ejemplos (%d con celular). Acierto con fotos no vistas: filtro %.0f%%, "
                  "regla simple %.0f%% -> se usa %s"
                  % (m["n"], m["positivos"], m["acierto_cv"] * 100, m["acierto_regla"] * 100,
                     "el FILTRO" if m["usar"] else "la REGLA"))
            for nombre, peso in zip(m["nombres"], m["w"]):
                print("  %-18s peso %+.2f" % (nombre, peso))
    if orden == "estado":
        X, y = cargar_ejemplos()
        print("ejemplos: %d (%d con celular)" % (len(y), int(y.sum()) if len(y) else 0))
        f = Filtro()
        if f.modelo is None:
            print("modelo: sin entrenar")
        else:
            print("filtro %.0f%% vs regla %.0f%% (fotos no vistas, %d ejemplos) -> se usa %s" % (
                f.modelo.get("acierto_cv", 0) * 100, f.modelo.get("acierto_regla", 0) * 100, f.modelo["n"],
                "el FILTRO" if f.listo() else "la REGLA"))
