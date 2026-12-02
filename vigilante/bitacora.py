"""Compatibility shim: the module was renamed to activity_log.py.

The installed systemd unit (root-owned, copied by the installer) still runs
`python -m vigilante.bitacora registrar`, so this module must keep working exactly as before.
The activity log CLI accepts the old Spanish verbs (registrar, hoy, resumen, clasificar) as aliases.
"""

from .activity_log import *  # noqa: F401,F403
from .activity_log import main

if __name__ == "__main__":
    main()
