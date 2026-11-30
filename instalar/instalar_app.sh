#!/bin/bash
# Installs the desktop launcher, the icon and the bitácora user service (no sudo needed)
set -e
AQUI="$(cd "$(dirname "$0")" && pwd)"
RAIZ="$(dirname "$AQUI")"
mkdir -p ~/.local/share/applications ~/.local/share/icons/hicolor/scalable/apps ~/.config/systemd/user
sed "s#@RAIZ@#$RAIZ#g" "$AQUI/vigilante.desktop" > ~/.local/share/applications/vigilante.desktop
cp "$AQUI/vigilante.svg" ~/.local/share/icons/hicolor/scalable/apps/vigilante.svg
sed "s#@RAIZ@#$RAIZ#g" "$AQUI/vigilante-bitacora.service" > ~/.config/systemd/user/vigilante-bitacora.service
systemctl --user daemon-reload
systemctl --user enable --now vigilante-bitacora.service
echo "Listo: app 'Vigilante' en el lanzador y bitácora corriendo."
