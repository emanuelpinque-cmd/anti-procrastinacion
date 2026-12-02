#!/bin/bash
# Removes the guardian and puts the bitácora back as a normal user service
set -e
# The user who ran sudo (or the first argument)
USUARIO=${1:-$SUDO_USER}
if [ -z "$USUARIO" ] || [ "$USUARIO" = root ]; then echo "Usar: sudo bash $0 [usuario]"; exit 1; fi
HOME_U=$(getent passwd "$USUARIO" | cut -d: -f6)
systemctl disable --now vigilante-guardian.service || true
rm -f /etc/systemd/system/vigilante-guardian.service
systemctl daemon-reload
systemctl --global disable vigilante-bitacora.service || true
rm -f /etc/systemd/user/vigilante-bitacora.service
if [ -f $HOME_U/.config/systemd/user/vigilante-bitacora.service.bak ]; then
    mv $HOME_U/.config/systemd/user/vigilante-bitacora.service.bak $HOME_U/.config/systemd/user/vigilante-bitacora.service
fi
sudo -u $USUARIO XDG_RUNTIME_DIR=/run/user/$(id -u $USUARIO) systemctl --user daemon-reload
sudo -u $USUARIO XDG_RUNTIME_DIR=/run/user/$(id -u $USUARIO) systemctl --user enable --now vigilante-bitacora.service
rm -rf /usr/local/lib/vigilante
echo "Guardián desinstalado (el log /var/log/vigilante queda)."
