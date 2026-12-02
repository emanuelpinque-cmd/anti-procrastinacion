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

from .i18n import tr

COCO_PERSON = 0
COCO_PHONE = 67
SIZE = 640
STRIDES = [8, 16, 32]


class Detector:
    def __init__(self, model_path, threshold=0.35):
        self.net = cv2.dnn.readNet(model_path)
        self.threshold = threshold
        # Grid and stride for each of the 8400 outputs (same order as the model)
        grids = []
        steps = []
        for s in STRIDES:
            n = SIZE // s
            xv, yv = np.meshgrid(np.arange(n), np.arange(n))
            grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
            steps.append(np.full((n * n, 1), s))
        self.grid = np.concatenate(grids, 0).astype(np.float32)
        self.step = np.concatenate(steps, 0).astype(np.float32)

    def _prepare(self, frame):
        """Letterbox to 640x640 (pad 114), keep the scale to map boxes back."""
        height, width = frame.shape[:2]
        scale = min(SIZE / height, SIZE / width)
        resized = cv2.resize(frame, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_LINEAR)
        canvas = np.full((SIZE, SIZE, 3), 114, dtype=np.uint8)
        canvas[:resized.shape[0], :resized.shape[1]] = resized
        blob = canvas.transpose(2, 0, 1)[np.newaxis].astype(np.float32)
        return blob, scale

    def detect(self, frame):
        """Returns list of (coco_class, score, (x, y, w, h)) after NMS."""
        blob, scale = self._prepare(frame)
        self.net.setInput(blob)
        output = self.net.forward()[0]
        # Decode: centers and sizes on the grid
        xy = (output[:, :2] + self.grid) * self.step
        wh = np.exp(output[:, 2:4]) * self.step
        scores = output[:, 4:5] * output[:, 5:]
        classes = np.argmax(scores, axis=1)
        best = scores[np.arange(len(classes)), classes]
        keep = best > self.threshold
        if not np.any(keep):
            return []
        xy = xy[keep]
        wh = wh[keep]
        classes = classes[keep]
        best = best[keep]
        boxes = np.concatenate([xy - wh / 2, wh], 1) / scale
        indices = cv2.dnn.NMSBoxesBatched(boxes.tolist(), best.tolist(), classes.tolist(), self.threshold, 0.45)
        result = []
        for i in np.array(indices).flatten():
            result.append((int(classes[i]), float(best[i]), tuple(int(v) for v in boxes[i])))
        return result

    def summarize(self, frame):
        """{'personas': n, 'celular': best phone score, 'f': features for the learned filter, 'ms': time} (persisted keys).
        Persons count only above 0.5 (weak boxes are noise); phones are kept from 0.15 for the filter."""
        from .learning import features_from_detections
        t0 = time.time()
        dets = self.detect(frame)
        people = 0
        phone = 0.0
        for coco_class, score, _ in dets:
            if coco_class == COCO_PERSON and score >= 0.5:
                people = people + 1
            if coco_class == COCO_PHONE and score > phone:
                phone = score
        return {"personas": people, "celular": round(phone, 2), "f": features_from_detections(dets),
                "ms": int((time.time() - t0) * 1000)}


def default_model_path():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "models", "yolox_s.onnx")


if __name__ == "__main__":
    import sys
    from .camera import Camera

    n = 10
    if len(sys.argv) > 1:
        n = int(sys.argv[1])
    det = Detector(default_model_path())
    cam = Camera({})
    i = 0
    while True:
        frame, error = cam.capture()
        if frame is None:
            print(tr("cámara:", "camera:"), error)
        else:
            print(det.summarize(frame), flush=True)
        i = i + 1
        if i >= n:
            break
        time.sleep(1)
