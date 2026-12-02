"""Learned phone filter on top of the local detector (self-learning with Claude's labels).

YOLOX gives raw detections. From them we build a few numbers ("features") and a small
logistic regression decides "phone in use: yes/no". It learns from:
  - photos labeled by hand   (models/dataset/phone, models/dataset/no_phone)
  - every Claude review      (Haiku answers phone_in_hand: true/false for that photo)
so false alarms (phone lying on the desk, a dark object...) are learned and stop triggering.

Files (not in git): models/learning/examples.jsonl, models/learning/phone_filter.json
(the old Spanish names, models/aprendizaje/..., are still read if they exist; they are never modified)

    uv run python -m vigilante.learning import   # load the labeled photo folders
    uv run python -m vigilante.learning train    # train and show the accuracy
    uv run python -m vigilante.learning status
    uv run python -m vigilante.learning session  # guided photo session with popups
(The old Spanish verbs importar / entrenar / estado / sesion still work as aliases.)
"""

import json
import os
import time

import numpy as np

from . import compat
from .i18n import language, tr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "models", "learning")
EXAMPLES_FILE = os.path.join(DATA_DIR, "examples.jsonl")
IMPORTED_FILE = os.path.join(DATA_DIR, "imported.txt")   # photos already turned into examples
POPUP = os.path.join(ROOT, "vigilante", "popup.py")
MODEL_FILE = os.path.join(DATA_DIR, "phone_filter.json")

FEATURE_NAMES = ["phone_max", "phone_sum", "n_phones", "inside_person", "height_in_person",
           "rel_size", "person_max"]
# Spanish names of the features, only to show them in Spanish in the status output
FEATURE_NAMES_ES = {"phone_max": "celular_max", "phone_sum": "celular_suma", "n_phones": "n_celulares",
                    "inside_person": "dentro_persona", "height_in_person": "altura_en_persona",
                    "rel_size": "tamano_rel", "person_max": "persona_max"}

COCO_PERSON = 0
COCO_PHONE = 67


def features_from_detections(detections):
    """Numbers that describe 'is there a phone in use' from YOLOX detections.

    detections: list of (coco_class, score, (x, y, w, h)) with a LOW threshold (0.15),
    so weak phones are also seen.
    """
    people = [d for d in detections if d[0] == COCO_PERSON]
    phones = [d for d in detections if d[0] == COCO_PHONE]
    person_max = 0.0
    person_box = None
    for coco_class, s, box in people:
        if s > person_max:
            person_max = s
            person_box = box
    phone_max = 0.0
    phone_box = None
    total = 0.0
    for coco_class, s, box in phones:
        total = total + s
        if s > phone_max:
            phone_max = s
            phone_box = box
    inside = 0.0
    height = 0.0
    size = 0.0
    if phone_box is not None and person_box is not None:
        cx, cy, cw, ch = phone_box
        px, py, pw, ph = person_box
        # Fraction of the phone box inside the person box (in the hands -> close to 1)
        ix = max(0, min(cx + cw, px + pw) - max(cx, px))
        iy = max(0, min(cy + ch, py + ph) - max(cy, py))
        inside = (ix * iy) / max(1.0, cw * ch)
        # Vertical position of the phone center inside the person box (0 = head, 1 = bottom)
        height = min(1.5, max(-0.5, (cy + ch / 2 - py) / max(1.0, ph)))
        size = min(1.0, (cw * ch) / max(1.0, pw * ph))
    return [phone_max, min(2.0, total), min(3, len(phones)), inside, height, size, person_max]


def add_example(features, label, source, ref=None):
    """ref: name of the photo the example came from (so the audit can re-check it)."""
    os.makedirs(DATA_DIR, exist_ok=True)
    d = {"f": [round(x, 4) for x in features], "y": int(label), "source": source, "ts": int(time.time())}
    if ref:
        d["ref"] = ref
    with open(EXAMPLES_FILE, "a") as f:
        f.write(json.dumps(d) + "\n")


def read_examples():
    """All examples as dicts with English keys: the old Spanish file first, then the new one."""
    return compat.read_jsonl_lines(EXAMPLES_FILE)


def rewrite_examples(records):
    """Write ALL examples (already upgraded records) to the new file. The old file is never touched."""
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(EXAMPLES_FILE, "w") as f:
        for d in records:
            f.write(json.dumps(d) + "\n")


def photo_path(session_folder, ref):
    """Path of the photo an example came from (its `ref`), in a new or an old session folder."""
    return compat.find(session_folder, "captures/" + ref)


def load_examples():
    X = []
    y = []
    for d in read_examples():
        X.append(d["f"])
        y.append(d["y"])
    return np.array(X, dtype=np.float64), np.array(y, dtype=np.float64)


PLAIN_RULE_THRESHOLD = 0.30   # plain rule: phone score >= this


def _fit(X, y):
    """Logistic regression with gradient descent, standardized features, balanced classes."""
    mean = X.mean(0)
    std = X.std(0) + 1e-6
    Z = (X - mean) / std
    # Balanced weights: both classes count the same
    class_weights = np.where(y == 1, len(y) / (2 * y.sum()), len(y) / (2 * (len(y) - y.sum())))
    w = np.zeros(Z.shape[1])
    b = 0.0
    step = 0.1
    i = 0
    while i < 3000:
        p = 1 / (1 + np.exp(-(Z @ w + b)))
        error = (p - y) * class_weights
        w = w - step * (Z.T @ error / len(y) + 0.01 * w)
        b = b - step * error.mean()
        i = i + 1
    return w, b, mean, std


def _predict(X, w, b, mean, std):
    return 1 / (1 + np.exp(-(((X - mean) / std) @ w + b)))


def train(min_examples=20, threshold=0.6):
    """Train the filter and compare it, with 5-fold cross-validation (photos it did not see),
    against the plain rule. The filter is used only if it wins ("use": true).
    Returns the saved model dict, or None if there is not enough data."""
    X, y = load_examples()
    if len(y) < min_examples or y.sum() == 0 or y.sum() == len(y):
        return None
    order = np.random.RandomState(0).permutation(len(y))
    folds = np.array_split(order, 5)
    hits = 0
    for test in folds:
        m = np.ones(len(y), bool)
        m[test] = False
        if y[m].sum() == 0 or y[m].sum() == m.sum():
            continue
        w, b, mean, std = _fit(X[m], y[m])
        hits = hits + int(((_predict(X[test], w, b, mean, std) >= threshold) == (y[test] == 1)).sum())
    cv_accuracy = hits / len(y)
    rule_accuracy = float(((X[:, 0] >= PLAIN_RULE_THRESHOLD) == (y == 1)).mean())
    w, b, mean, std = _fit(X, y)
    accuracy = float(((_predict(X, w, b, mean, std) >= threshold) == (y == 1)).mean())
    # Keys of this dict are the persisted model format
    model = {"w": w.tolist(), "b": float(b), "mean": mean.tolist(), "std": std.tolist(),
             "n": int(len(y)), "positives": int(y.sum()), "accuracy": round(accuracy, 3),
             "accuracy_cv": round(cv_accuracy, 3), "rule_accuracy": round(rule_accuracy, 3),
             "use": cv_accuracy > rule_accuracy,
             "names": FEATURE_NAMES, "ts": int(time.time())}
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(MODEL_FILE, "w") as f:
        json.dump(model, f, indent=1)
    return model


class PhoneFilter:
    """Loads the trained model (if any) and gives P(phone in use)."""

    def __init__(self):
        self.model = None
        self.reload()

    def reload(self):
        # New file name, or the old one (filtro_celular.json) if the new one does not exist yet
        self.model = compat.read_json(MODEL_FILE, None)

    def is_ready(self):
        """True only if the trained filter beats the plain rule on unseen photos."""
        return self.model is not None and self.model.get("use", False)

    def probability(self, features):
        m = self.model
        z = (np.array(features) - np.array(m["mean"])) / np.array(m["std"])
        return float(1 / (1 + np.exp(-(z @ np.array(m["w"]) + m["b"]))))


def import_folders():
    """Labeled photo folders -> examples (runs the detector on each photo)."""
    import cv2
    from .detector import Detector, default_model_path
    det = Detector(default_model_path(), 0.15)
    already = set()
    # Old and new log of imported photos (the keys keep the folder name the photo was found in)
    for log_path in (os.path.join(ROOT, compat.old_name("models/learning/imported.txt")), IMPORTED_FILE):
        if os.path.exists(log_path):
            with open(log_path) as f:
                already = already | set(line.strip() for line in f)
    total = 0
    os.makedirs(DATA_DIR, exist_ok=True)
    imported_log = open(IMPORTED_FILE, "a")
    # Each class has a new folder name and an old (Spanish) one: read both
    folders = (("phone", 1), ("celular", 1), ("no_phone", 0), ("sin_celular", 0))
    for folder, label in folders:
        path = os.path.join(ROOT, "models", "dataset", folder)
        if not os.path.isdir(path):
            continue
        for name in sorted(os.listdir(path)):
            key = folder + "/" + name
            if key in already:
                continue
            frame = cv2.imread(os.path.join(path, name))
            if frame is None:
                continue
            add_example(features_from_detections(det.detect(frame)), label, "manual")
            imported_log.write(key + "\n")
            total = total + 1
    imported_log.close()
    return total


def photo_session(n=20, wait=8):
    """Guided photo session with popups: first using the phone, then not. Then retrain."""
    import subprocess
    import cv2
    from .camera import Camera

    def popup(level, title, text):
        return subprocess.Popen(["/usr/bin/python3", POPUP, str(level), title, text],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    cam = Camera({}, keep_open=True)
    steps = (("phone", tr("AGARRÁ EL CELULAR", "GRAB THE PHONE"),
              tr("Usalo como lo usás normalmente (mirándolo, escribiendo). En %d s saco %d fotos.",
                 "Use it the way you normally do (looking at it, typing). In %d s I take %d photos.") % (wait, n)),
             ("no_phone", tr("DEJÁ EL CELULAR", "PUT THE PHONE DOWN"),
              tr("Dejalo sobre la mesa y trabajá normal (mirá la pantalla o escribí). En %d s saco %d fotos.",
                 "Leave it on the table and work normally (look at the screen or write). In %d s I take %d photos.") % (wait, n)))
    from .detector import Detector, default_model_path
    det = Detector(default_model_path(), 0.15)
    discarded = 0
    for folder, title, text in steps:
        p = popup(1, title, text)
        time.sleep(wait)
        p.terminate()
        # The sign stays on screen while the photos are taken
        p = popup(2 if folder == "phone" else 1, title,
                  tr("Sacando fotos... no cambies hasta que se cierre este cartel.",
                     "Taking photos... do not change until this sign closes."))
        path = os.path.join(ROOT, "models", "dataset", folder)
        os.makedirs(path, exist_ok=True)
        i = 0
        while i < n:
            frame, error = cam.capture()
            if frame is not None:
                save = True
                if folder == "phone":
                    # If the detector does not see any phone at all, he was probably not holding it
                    score = max([s for c, s, b in det.detect(frame) if c == COCO_PHONE] + [0.0])
                    if score < 0.15:
                        save = False
                        discarded = discarded + 1
                if save:
                    name = time.strftime("%Y%m%d_%H%M%S_") + str(i) + ".jpg"
                    cv2.imwrite(os.path.join(path, name), frame)
            i = i + 1
            time.sleep(1)
        p.terminate()
    cam.close()
    new_photos = import_folders()
    model = train()
    text = tr("Listo: %d fotos nuevas (%d descartadas: no se veía el celular).",
              "Done: %d new photos (%d discarded: the phone was not visible).") % (new_photos, discarded)
    if model:
        text = text + tr(" Filtro reentrenado con %d ejemplos (acierto %d%%).",
                         " Filter retrained with %d examples (accuracy %d%%).") % (model["n"], round(model["accuracy"] * 100))
    subprocess.Popen(["notify-send", "-a", "Vigilante", tr("Sesión de fotos", "Photo session"), text])
    print(text)
    return text


if __name__ == "__main__":
    import sys
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    # Spanish verbs are kept as aliases of the English ones
    aliases = {"sesion": "session", "importar": "import", "entrenar": "train", "estado": "status"}
    if command in aliases:
        command = aliases[command]
    if command == "session":
        photo_session()
    if command == "import":
        print(tr("ejemplos importados:", "imported examples:"), import_folders())
    if command in ("import", "train"):
        m = train()
        if m is None:
            print(tr("faltan ejemplos (hacen falta >= 20 y de las dos clases)",
                     "not enough examples (>= 20 are needed, from both classes)"))
        else:
            print(tr("entrenado con %d ejemplos (%d con celular). Acierto con fotos no vistas: filtro %.0f%%, "
                     "regla simple %.0f%% -> se usa %s",
                     "trained with %d examples (%d with phone). Accuracy on unseen photos: filter %.0f%%, "
                     "plain rule %.0f%% -> using %s")
                  % (m["n"], m["positives"], m["accuracy_cv"] * 100, m["rule_accuracy"] * 100,
                     tr("el FILTRO", "the FILTER") if m["use"] else tr("la REGLA", "the RULE")))
            for name, weight in zip(m["names"], m["w"]):
                if language() == "es":
                    name = FEATURE_NAMES_ES.get(name, name)
                print(tr("  %-18s peso %+.2f", "  %-18s weight %+.2f") % (name, weight))
    if command == "status":
        X, y = load_examples()
        print(tr("ejemplos: %d (%d con celular)", "examples: %d (%d with phone)") % (len(y), int(y.sum()) if len(y) else 0))
        f = PhoneFilter()
        if f.model is None:
            print(tr("modelo: sin entrenar", "model: not trained"))
        else:
            print(tr("filtro %.0f%% vs regla %.0f%% (fotos no vistas, %d ejemplos) -> se usa %s",
                     "filter %.0f%% vs rule %.0f%% (unseen photos, %d examples) -> using %s") % (
                f.model.get("accuracy_cv", 0) * 100, f.model.get("rule_accuracy", 0) * 100, f.model["n"],
                tr("el FILTRO", "the FILTER") if f.is_ready() else tr("la REGLA", "the RULE")))
