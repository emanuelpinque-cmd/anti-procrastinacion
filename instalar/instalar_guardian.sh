#!/bin/bash
# Installs the vigilante guardian (run with: sudo bash instalar_guardian.sh)
# Each step is printed. Undo with: sudo bash desinstalar_guardian.sh
set -e
AQUI="$(cd "$(dirname "$0")" && pwd)"
# The user who ran sudo (or the first argument)
USUARIO=${1:-$SUDO_USER}
if [ -z "$USUARIO" ] || [ "$USUARIO" = root ]; then echo "Usar: sudo bash $0 [usuario]"; exit 1; fi
HOME_U=$(getent passwd "$USUARIO" | cut -d: -f6)

echo "1) Guardián en /usr/local/lib/vigilante/guardian.py (de root, no editable por el usuario)"
install -d -m 755 /usr/local/lib/vigilante
install -m 755 -o root -g root "$AQUI/guardian.py" /usr/local/lib/vigilante/guardian.py

echo "2) Log de root en /var/log/vigilante (el usuario lo puede leer, no editar)"
install -d -m 755 -o root -g root /var/log/vigilante

echo "3) Unidad de la bitácora como unidad global de usuario en /etc/systemd/user (de root)"
sed "s#@RAIZ@#$(dirname "$AQUI")#g" "$AQUI/vigilante-bitacora.service" > /etc/systemd/user/vigilante-bitacora.service
chmod 644 /etc/systemd/user/vigilante-bitacora.service
# The user's own copy (in ~/.config) would shadow the global one: disable and back it up
sudo -u $USUARIO XDG_RUNTIME_DIR=/run/user/$(id -u $USUARIO) systemctl --user disable vigilante-bitacora.service || true
if [ -f $HOME_U/.config/systemd/user/vigilante-bitacora.service ]; then
    mv $HOME_U/.config/systemd/user/vigilante-bitacora.service $HOME_U/.config/systemd/user/vigilante-bitacora.service.bak
fi
systemctl --global enable vigilante-bitacora.service
sudo -u $USUARIO XDG_RUNTIME_DIR=/run/user/$(id -u $USUARIO) systemctl --user daemon-reload
sudo -u $USUARIO XDG_RUNTIME_DIR=/run/user/$(id -u $USUARIO) systemctl --user restart vigilante-bitacora.service

echo "4) Servicio de sistema vigilante-guardian (root, se reinicia solo)"
sed "s/@USUARIO@/$USUARIO/" "$AQUI/vigilante-guardian.service" > /etc/systemd/system/vigilante-guardian.service
chmod 644 /etc/systemd/system/vigilante-guardian.service
systemctl daemon-reload
systemctl enable --now vigilante-guardian.service

echo
echo "Listo. Estado:"
systemctl is-active vigilante-guardian.service
sudo -u $USUARIO XDG_RUNTIME_DIR=/run/user/$(id -u $USUARIO) systemctl --user is-active vigilante-bitacora.service
tail -3 /var/log/vigilante/guardian.log
