"""Camera: grab a photo for Claude + cheap pixel checks (covered, frozen).

No local face detection: with a side camera and a dark room the detectors
fail, so the judging is done by Claude (Haiku, then Sonnet if unsure)
looking at the photo. Locally we only check things pixels can tell for sure:
  - covered / black: almost no light or no detail at all
  - frozen: two samples identical (a virtual camera or a still image)

The camera is opened, sampled and released on every call, so Meet (or any
other app) can take it if needed. If it is busy we report it and the
orchestrator keeps going with screen captures only.
"""

import time

import cv2
import numpy as np


class Camara:
    def __init__(self, cfg_camara, mantener_abierta=False):
        # Persistent mode (study sessions): the camera stays open and each sample is instant.
        # Classes keep open/close per sample so Meet can take the camera.
        self.mantener_abierta = mantener_abierta
        self.cap = None
        self.dispositivo = cfg_camara.get("dispositivo", "/dev/video0")
        self.ancho = cfg_camara.get("ancho", 640)
        self.alto = cfg_camara.get("alto", 360)
        # Frames thrown away after opening, while auto-exposure settles
        self.frames_descarte = cfg_camara.get("frames_descarte", 4)
        self.brillo_tapada = cfg_camara.get("brillo_tapada", 12)
        self.contraste_tapada = cfg_camara.get("contraste_tapada", 5)
        self.diff_congelada = cfg_camara.get("diff_congelada", 0.4)
        self.frame_anterior = None
        # Frame of the last Claude review: a big change against it triggers a new review
        self.referencia = None
        self.ancho_claude = cfg_camara.get("ancho_claude", 480)

    def _abrir(self):
        cap = cv2.VideoCapture(self.dispositivo, cv2.CAP_V4L2)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.ancho)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.alto)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def cerrar(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def capturar(self):
        """Grab one good frame. Returns (frame_bgr, None) or (None, "ocupada").

        Persistent mode: keep the camera open and read the newest frame.
        Otherwise: open, grab, release.
        """
        if self.mantener_abierta:
            if self.cap is None or not self.cap.isOpened():
                self.cap = self._abrir()
                if not self.cap.isOpened():
                    self.cap = None
                    return None, "ocupada"
                # First frames are dark while auto-exposure settles
                i = 0
                while i < self.frames_descarte:
                    self.cap.read()
                    i = i + 1
            # grab() twice drops the old buffered frame, so we get a fresh one
            self.cap.grab()
            ok, frame = self.cap.read()
            if not ok or frame is None:
                self.cerrar()
                return None, "ocupada"
            return frame, None
        cap = cv2.VideoCapture(self.dispositivo, cv2.CAP_V4L2)
        if not cap.isOpened():
            return None, "ocupada"
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.ancho)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.alto)
        frame = None
        i = 0
        while True:
            ok, f = cap.read()
            if ok:
                frame = f
            i = i + 1
            if i > self.frames_descarte:
                break
        cap.release()
        if frame is None:
            # Opened but gave no image: usually another app holds the stream
            return None, "ocupada"
        return frame, None

    def analizar(self, frame):
        """Pixel checks on one frame."""
        res = {"tapada": False, "congelada": False}

        gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        brillo = float(gris.mean())
        contraste = float(gris.std())
        res["brillo"] = round(brillo, 1)
        res["contraste"] = round(contraste, 1)

        # Covered or black: very dark AND almost no detail (a finger, tape, lens cap).
        # A dark room still has some contrast, so both conditions are required.
        if brillo < self.brillo_tapada and contraste < self.contraste_tapada:
            res["tapada"] = True

        # Frozen: a real sensor always has noise between two samples.
        # A virtual camera repeating the same image gives ~0 difference.
        chico = cv2.resize(gris, (160, 90)).astype(np.float32)
        # Change against the last reviewed frame (blurred, so sensor noise does not count)
        suave = cv2.GaussianBlur(chico, (9, 9), 0)
        # Normalize brightness/contrast: auto-exposure and the screen glow do not count,
        # only changes in shapes (moving, leaving, a phone in the hands).
        suave = (suave - suave.mean()) / (suave.std() + 1.0)
        res["cambio_ref"] = None
        if self.referencia is not None:
            res["cambio_ref"] = round(float(np.abs(suave - self.referencia).mean()), 3)
        self.suave = suave
        if self.frame_anterior is not None:
            diff = float(np.abs(chico - self.frame_anterior).mean())
            res["diff"] = round(diff, 2)
            if diff < self.diff_congelada:
                res["congelada"] = True
        self.frame_anterior = chico
        return res

    def muestrear(self):
        """Capture + analyze. Returns (result_dict, frame_or_None)."""
        frame, error = self.capturar()
        if error is not None:
            return {"error": error}, None
        res = self.analizar(frame)
        return res, frame

    def fijar_referencia(self):
        """The last analyzed frame becomes the reference (call it when Claude reviews)."""
        if self.frame_anterior is not None:
            self.referencia = self.suave

    def guardar_jpeg(self, frame, ruta, calidad=70):
        """Save the photo for Claude, scaled down to ancho_claude px wide."""
        alto, ancho = frame.shape[:2]
        if ancho > self.ancho_claude:
            nuevo_alto = int(alto * self.ancho_claude / ancho)
            frame = cv2.resize(frame, (self.ancho_claude, nuevo_alto), interpolation=cv2.INTER_AREA)
        cv2.imwrite(ruta, frame, [cv2.IMWRITE_JPEG_QUALITY, calidad])


if __name__ == "__main__":
    # Manual test: prints N samples, one per second.
    # Try covering the lens to see brillo/contraste drop.
    import sys

    cam = Camara({})
    # The first sample is the reference, like a Claude review.
    # Move, grab the phone, leave... and look at cambio_ref to choose disparadores.camara_umbral
    n = 10
    if len(sys.argv) > 1:
        n = int(sys.argv[1])
    i = 0
    while True:
        t0 = time.time()
        res, frame = cam.muestrear()
        print(round(time.time() - t0, 2), "s", res, flush=True)
        if i == 0:
            cam.fijar_referencia()
        i = i + 1
        if i >= n:
            break
        time.sleep(1)
