"""Level 0 screen side (Hyprland / Wayland): active window, screenshots, dHash."""

import json
import subprocess

from PIL import Image


def active_window():
    """Return dict with class, title and pid of the focused window (or empty values)."""
    v = {"window_class": "", "title": "", "pid": 0, "address": ""}
    try:
        out = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True,
                             text=True, timeout=5).stdout
        d = json.loads(out)
        v["window_class"] = d.get("class", "") or ""
        v["title"] = d.get("title", "") or ""
        v["pid"] = d.get("pid", 0) or 0
        v["address"] = d.get("address", "") or ""
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        # No window focused (empty workspace) or hyprctl failed
        pass
    return v


def visible_windows():
    """Windows on the workspaces shown right now (one per monitor).

    Returns a list of dicts (window_class, title, pid, address, focused, monitor).
    The focused one goes first.
    """
    result = []
    try:
        monitors = json.loads(subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True,
                                             text=True, timeout=5).stdout)
        clients = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True,
                                            text=True, timeout=5).stdout)
        focused = active_window()["address"]
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return result
    active_workspaces = []
    for m in monitors:
        active_workspaces.append(m["activeWorkspace"]["id"])
    for c in clients:
        visible = c.get("mapped", True) and not c.get("hidden", False)
        on_screen = c["workspace"]["id"] in active_workspaces or c.get("pinned", False)
        if visible and on_screen and c.get("class", "").lower() != "vigilante-popup":
            v = {"window_class": c.get("class", ""), "title": c.get("title", ""), "pid": c.get("pid", 0),
                 "address": c.get("address", ""), "focused": c.get("address") == focused,
                 "monitor": c.get("monitor", 0)}
            if v["focused"]:
                result.insert(0, v)
            else:
                result.append(v)
    return result


def capture(path):
    """Full screen capture with grim. Returns True if it worked."""
    try:
        r = subprocess.run(["grim", "-t", "png", "-l", "0", path], capture_output=True, timeout=10)
        return r.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def capture_lesson(path):
    """Capture only the class window (Meet) at full resolution if it is visible;
    otherwise the full screen. Returns True if it worked."""
    for v in visible_windows():
        if "meet" in v["title"].lower():
            try:
                clients = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True,
                                                    text=True, timeout=5).stdout)
                for c in clients:
                    if c.get("address") == v["address"]:
                        x, y = c["at"]
                        w, h = c["size"]
                        r = subprocess.run(["grim", "-t", "png", "-l", "0", "-g",
                                            "%d,%d %dx%d" % (x, y, w, h), path], capture_output=True, timeout=10)
                        return r.returncode == 0
            except (subprocess.SubprocessError, json.JSONDecodeError, OSError, KeyError):
                pass
    return capture(path)


def downscale_jpeg(input_path, output_path, width=1024, quality=70):
    """Downscale an image to `width` px wide and save as compressed JPEG."""
    img = Image.open(input_path).convert("RGB")
    if img.width > width:
        height = int(img.height * width / img.width)
        img = img.resize((width, height), Image.LANCZOS)
    img.save(output_path, "JPEG", quality=quality, optimize=True)


def dhash(path, size=16):
    """Perceptual difference hash: similar screens give hashes with small distance."""
    img = Image.open(path).convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(img.getdata())
    bits = 0
    row = 0
    while row < size:
        col = 0
        while col < size:
            left = px[row * (size + 1) + col]
            right = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
            col = col + 1
        row = row + 1
    return bits


def hash_distance(h1, h2):
    """Number of different bits between two hashes."""
    return bin(h1 ^ h2).count("1")


def classify_window(cfg, window):
    """Compare the window against the lists.

    Returns "forbidden", "suspicious", "allowed" or "unknown".
    Prohibited title wins over allowed app (Instagram inside Chrome is prohibited).
    """
    lists = cfg["lists"]
    window_class = window["window_class"].lower()
    title = window["title"].lower()

    for a in lists["forbidden_apps"]:
        if a in window_class:
            return "forbidden"
    for t in lists["forbidden_titles"]:
        if t in title:
            return "forbidden"
    for t in lists.get("music_titles", []):
        if t in title:
            # Music tab (nightcore, playlists...): no triggers; Claude still sees it in reviews
            return "music"
    for t in lists["suspicious_titles"]:
        if t in title:
            return "suspicious"
    for t in lists["allowed_titles"]:
        if t in title:
            return "allowed"
    for a in lists["allowed_apps"]:
        if a in window_class:
            return "allowed"
    return "unknown"
