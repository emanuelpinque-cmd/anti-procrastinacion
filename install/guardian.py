#!/usr/bin/python3
"""Vigilante guardian: system service (root) that keeps the user-side services alive.

Every 20 s, while the user has a session:
  - the bitácora user service (daily plan + popups) must be enabled and running.
    If it was stopped, disabled or masked -> it is brought back and logged as TRAMPA.
  - if a watcher session was running and its process disappeared without finishing
    (killed), it is logged as TRAMPA.
Log: /var/log/vigilante/guardian.log (root-owned; the user can read it, not edit it).

Installed by instalar/instalar_guardian.sh into /usr/local/lib/vigilante/guardian.py.
Uses only the standard library (system python3).
"""

import datetime
import json
import os
import pwd
import subprocess
import time

USUARIO = os.environ.get("VIGILANTE_USUARIO", "")
SERVICIO = "vigilante-bitacora.service"
LOG_DIR = "/var/log/vigilante"
LOG = os.path.join(LOG_DIR, "guardian.log")


def anotar(texto):
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(LOG, "a") as f:
        f.write("%s %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), texto))


def systemctl_usuario(*args):
    """systemctl --user for the user's manager, run from root."""
    return subprocess.run(["systemctl", "--user", "-M", USUARIO + "@"] + list(args),
                          capture_output=True, text=True, timeout=20)


def hay_sesion(uid):
    return os.path.isdir("/run/user/%d" % uid) and os.path.exists("/run/user/%d/bus" % uid)


def revisar_bitacora():
    estado = systemctl_usuario("is-enabled", SERVICIO).stdout.strip()
    if estado == "masked":
        anotar("TRAMPA: la bitácora estaba enmascarada (mask). Desenmascarada y relanzada.")
        systemctl_usuario("unmask", SERVICIO)
    activo = systemctl_usuario("is-active", SERVICIO).stdout.strip()
    if activo != "active":
        if estado not in ("enabled", "static", "alias", "linked", "enabled-runtime"):
            anotar("TRAMPA: la bitácora estaba deshabilitada (%s). Rehabilitada." % estado)
            systemctl_usuario("enable", SERVICIO)
        else:
            anotar("TRAMPA: la bitácora no estaba corriendo (%s). Relanzada." % activo)
        systemctl_usuario("start", SERVICIO)


def revisar_vigilante(home, recordado):
    """A watcher session whose process vanished while 'vigilando' = killed."""
    ruta = os.path.join(home, ".local/state/vigilante/estado_vigilante.json")
    try:
        with open(ruta) as f:
            d = json.load(f)
    except (OSError, json.JSONDecodeError):
        return recordado
    pid = d.get("pid", 0)
    if d.get("materia") and d.get("estado") in ("vigilando", "pausa", "descanso") and pid:
        vivo = os.path.exists("/proc/%d" % pid)
        if not vivo and recordado != pid:
            anotar("TRAMPA: el vigilante (pid %d) desapareció en plena sesión de %r." % (pid, d.get("materia")))
            return pid
    return recordado


def main():
    info = pwd.getpwnam(USUARIO)
    anotar("guardián iniciado")
    recordado = 0
    while True:
        try:
            if hay_sesion(info.pw_uid):
                revisar_bitacora()
                recordado = revisar_vigilante(info.pw_dir, recordado)
        except Exception as e:   # the guardian itself must never die
            anotar("error: %s" % e)
        time.sleep(20)


if __name__ == "__main__":
    main()
