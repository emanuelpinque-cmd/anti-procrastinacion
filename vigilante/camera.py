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


class Camera:
    def __init__(self, camera_cfg, keep_open=False):
        # Persistent mode (study sessions): the camera stays open and each sample is instant.
        # Classes keep open/close per sample so Meet can take the camera.
        self.keep_open = keep_open
        self.cap = None
        self.device = camera_cfg.get("dispositivo", "/dev/video0")
        self.width = camera_cfg.get("ancho", 640)
        self.height = camera_cfg.get("alto", 360)
        # Frames thrown away after opening, while auto-exposure settles
        self.discard_frames = camera_cfg.get("frames_descarte", 4)
        self.covered_brightness = camera_cfg.get("brillo_tapada", 12)
        self.covered_contrast = camera_cfg.get("contraste_tapada", 5)
        self.frozen_diff = camera_cfg.get("diff_congelada", 0.4)
        self.previous_frame = None
        # Frame of the last Claude review: a big change against it triggers a new review
        self.reference = None
        self.claude_width = camera_cfg.get("ancho_claude", 480)

    def _open(self):
        cap = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def close(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def capture(self):
        """Grab one good frame. Returns (frame_bgr, None) or (None, "ocupada").

        Persistent mode: keep the camera open and read the newest frame.
        Otherwise: open, grab, release.
        """
        if self.keep_open:
            if self.cap is None or not self.cap.isOpened():
                self.cap = self._open()
                if not self.cap.isOpened():
                    self.cap = None
                    return None, "ocupada"
                # First frames are dark while auto-exposure settles
                i = 0
                while i < self.discard_frames:
                    self.cap.read()
                    i = i + 1
            # grab() twice drops the old buffered frame, so we get a fresh one
            self.cap.grab()
            ok, frame = self.cap.read()
            if not ok or frame is None:
                self.close()
                return None, "ocupada"
            return frame, None
        cap = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
        if not cap.isOpened():
            return None, "ocupada"
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        frame = None
        i = 0
        while True:
            ok, f = cap.read()
            if ok:
                frame = f
            i = i + 1
            if i > self.discard_frames:
                break
        cap.release()
        if frame is None:
            # Opened but gave no image: usually another app holds the stream
            return None, "ocupada"
        return frame, None

    def analyze(self, frame):
        """Pixel checks on one frame."""
        res = {"tapada": False, "congelada": False}

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        brightness = float(gray.mean())
        contrast = float(gray.std())
        res["brillo"] = round(brightness, 1)
        res["contraste"] = round(contrast, 1)

        # Covered or black: very dark AND almost no detail (a finger, tape, lens cap).
        # A dark room still has some contrast, so both conditions are required.
        if brightness < self.covered_brightness and contrast < self.covered_contrast:
            res["tapada"] = True

        # Frozen: a real sensor always has noise between two samples.
        # A virtual camera repeating the same image gives ~0 difference.
        small = cv2.resize(gray, (160, 90)).astype(np.float32)
        # Change against the last reviewed frame (blurred, so sensor noise does not count)
        smooth = cv2.GaussianBlur(small, (9, 9), 0)
        # Normalize brightness/contrast: auto-exposure and the screen glow do not count,
        # only changes in shapes (moving, leaving, a phone in the hands).
        smooth = (smooth - smooth.mean()) / (smooth.std() + 1.0)
        res["cambio_ref"] = None
        if self.reference is not None:
            res["cambio_ref"] = round(float(np.abs(smooth - self.reference).mean()), 3)
        self.smooth = smooth
        if self.previous_frame is not None:
            diff = float(np.abs(small - self.previous_frame).mean())
            res["diff"] = round(diff, 2)
            if diff < self.frozen_diff:
                res["congelada"] = True
        self.previous_frame = small
        return res

    def sample(self):
        """Capture + analyze. Returns (result_dict, frame_or_None)."""
        frame, error = self.capture()
        if error is not None:
            return {"error": error}, None
        res = self.analyze(frame)
        return res, frame

    def set_reference(self):
        """The last analyzed frame becomes the reference (call it when Claude reviews)."""
        if self.previous_frame is not None:
            self.reference = self.smooth

    def save_jpeg(self, frame, path, quality=70):
        """Save the photo for Claude, scaled down to claude_width px wide."""
        height, width = frame.shape[:2]
        if width > self.claude_width:
            new_height = int(height * self.claude_width / width)
            frame = cv2.resize(frame, (self.claude_width, new_height), interpolation=cv2.INTER_AREA)
        cv2.imwrite(path, frame, [cv2.IMWRITE_JPEG_QUALITY, quality])


if __name__ == "__main__":
    # Manual test: prints N samples, one per second.
    # Try covering the lens to see brightness/contrast drop.
    import sys

    cam = Camera({})
    # The first sample is the reference, like a Claude review.
    # Move, grab the phone, leave... and look at cambio_ref (a persisted key) to choose disparadores.camara_umbral
    n = 10
    if len(sys.argv) > 1:
        n = int(sys.argv[1])
    i = 0
    while True:
        t0 = time.time()
        res, frame = cam.sample()
        print(round(time.time() - t0, 2), "s", res, flush=True)
        if i == 0:
            cam.set_reference()
        i = i + 1
        if i >= n:
            break
        time.sleep(1)
