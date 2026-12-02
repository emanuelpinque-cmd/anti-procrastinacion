"""Session folder, event log (JSONL) and logging setup."""

import datetime
import json
import logging
import os


def setup_logging(folder):
    os.makedirs(folder, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)-10s %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)
    file_handler = logging.FileHandler(os.path.join(folder, "vigilante.log"))
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)


class Session:
    """One class session: folder with events, captures and reports."""

    def __init__(self, base_folder, lesson):
        now = datetime.datetime.now()
        name = now.strftime("%Y-%m-%d_%H%M") + "_" + lesson["materia"].replace(" ", "-")
        self.folder = os.path.join(base_folder, name)
        self.tmp = os.path.join(self.folder, "tmp")            # deleted images (camera)
        self.slides = os.path.join(self.folder, "diapositivas")
        os.makedirs(self.tmp, exist_ok=True)
        os.makedirs(self.slides, exist_ok=True)
        self.lesson = lesson
        self.start = now
        self.events_path = os.path.join(self.folder, "eventos.jsonl")

    def add_event(self, kind, **data):
        """Append one event. kind: local, revision, escalamiento, accion, trampa, sistema...
        The kwargs passed by callers are persisted JSON keys (they stay in Spanish)."""
        e = {"hora": datetime.datetime.now().strftime("%H:%M:%S"), "tipo": kind}
        e.update(data)
        with open(self.events_path, "a") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return e

    def read_events(self):
        events = []
        if os.path.exists(self.events_path):
            with open(self.events_path) as f:
                for line in f:
                    events.append(json.loads(line))
        return events
