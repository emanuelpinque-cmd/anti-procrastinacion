"""Local object detector (YOLOX-S, COCO, OpenCV DNN on the CPU): free trigger for Claude.

It does NOT judge: it only tells the watcher "there seems to be a phone" or "nobody
in the chair", so a Claude review is brought forward. Claude always decides.

Model: models/yolox_s.onnx (OpenCV Zoo, object_detection_yolox_2022nov.onnx).
Pre/post-processing follows the OpenCV Zoo YOLOX demo.

Manual test:  uv run python -m vigilante.detector 10   (10 camera samples)
"""

import os
import time

import cv2
import numpy as np

COCO_PERSONA = 0
COCO_CELULAR = 67
TAM = 640
STRIDES = [8, 16, 32]


class Detector:
    def __init__(self, ruta_modelo, umbral=0.35):
        self.red = cv2.dnn.readNet(ruta_modelo)
        self.umbral = umbral
        # Grid and stride for each of the 8400 outputs (same order as the model)
        grillas = []
        pasos = []
        for s in STRIDES:
            n = TAM // s
            xv, yv = np.meshgrid(np.arange(n), np.arange(n))
            grillas.append(np.stack((xv, yv), 2).reshape(-1, 2))
            pasos.append(np.full((n * n, 1), s))
        self.grilla = np.concatenate(grillas, 0).astype(np.float32)
        self.paso = np.concatenate(pasos, 0).astype(np.float32)

    def _preparar(self, frame):
        """Letterbox to 640x640 (pad 114), keep the scale to map boxes back."""
        alto, ancho = frame.shape[:2]
        escala = min(TAM / alto, TAM / ancho)
        nuevo = cv2.resize(frame, (int(ancho * escala), int(alto * escala)), interpolation=cv2.INTER_LINEAR)
        lienzo = np.full((TAM, TAM, 3), 114, dtype=np.uint8)
        lienzo[:nuevo.shape[0], :nuevo.shape[1]] = nuevo
        blob = lienzo.transpose(2, 0, 1)[np.newaxis].astype(np.float32)
        return blob, escala

    def detectar(self, frame):
        """Returns list of (clase_coco, score, (x, y, w, h)) after NMS."""
        blob, escala = self._preparar(frame)
        self.red.setInput(blob)
        salida = self.red.forward()[0]
        # Decode: centers and sizes on the grid
        xy = (salida[:, :2] + self.grilla) * self.paso
        wh = np.exp(salida[:, 2:4]) * self.paso
        puntajes = salida[:, 4:5] * salida[:, 5:]
        clases = np.argmax(puntajes, axis=1)
        mejor = puntajes[np.arange(len(clases)), clases]
        cuales = mejor > self.umbral
        if not np.any(cuales):
            return []
        xy = xy[cuales]
        wh = wh[cuales]
        clases = clases[cuales]
        mejor = mejor[cuales]
        cajas = np.concatenate([xy - wh / 2, wh], 1) / escala
        indices = cv2.dnn.NMSBoxesBatched(cajas.tolist(), mejor.tolist(), clases.tolist(), self.umbral, 0.45)
        resultado = []
        for i in np.array(indices).flatten():
            resultado.append((int(clases[i]), float(mejor[i]), tuple(int(v) for v in cajas[i])))
        return resultado

    def resumen(self, frame):
        """{'personas': n, 'celular': best phone score, 'f': features for the learned filter, 'ms': time}.
        Persons count only above 0.5 (weak boxes are noise); phones are kept from 0.15 for the filter."""
        from .aprendizaje import caracteristicas
        t0 = time.time()
        dets = self.detectar(frame)
        personas = 0
        celular = 0.0
        for clase, score, _ in dets:
            if clase == COCO_PERSONA and score >= 0.5:
                personas = personas + 1
            if clase == COCO_CELULAR and score > celular:
                celular = score
        return {"personas": personas, "celular": round(celular, 2), "f": caracteristicas(dets),
                "ms": int((time.time() - t0) * 1000)}


def ruta_modelo_por_defecto():
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(raiz, "models", "yolox_s.onnx")


if __name__ == "__main__":
    import sys
    from .camara import Camara

    n = 10
    if len(sys.argv) > 1:
        n = int(sys.argv[1])
    det = Detector(ruta_modelo_por_defecto())
    cam = Camara({})
    i = 0
    while True:
        frame, error = cam.capturar()
        if frame is None:
            print("cámara:", error)
        else:
            print(det.resumen(frame), flush=True)
        i = i + 1
        if i >= n:
            break
        time.sleep(1)
