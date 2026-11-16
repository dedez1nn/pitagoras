#!/usr/bin/env bash
# Integração opcional: aura (borda das janelas) no Hyprland. Roda por timer
# systemd --user e também é disparada pelo lançamento rápido da waybar.
# Idempotente. Para desfazer: veja docs/desktop.md.
set -euo pipefail
AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="$HOME/.config/hypr/scripts"
UNITS="$HOME/.config/systemd/user"

mkdir -p "$DEST" "$UNITS"
install -m 755 "$AQUI/gastos-aura.sh" "$DEST/gastos-aura.sh"
install -m 644 "$AQUI/pitagoras-aura.service" "$UNITS/pitagoras-aura.service"
install -m 644 "$AQUI/pitagoras-aura.timer" "$UNITS/pitagoras-aura.timer"
systemctl --user daemon-reload
systemctl --user enable --now pitagoras-aura.timer
# ------------------------------------------------ special workspace "grana"
install -m 755 "$AQUI/gastos-grana.sh" "$DEST/gastos-grana.sh"
CARIMBO="$(date +%Y%m%d-%H%M%S)"
KB="$HOME/.config/hypr/configs"
GRANA='gastos-grana.sh'
if [ -f "$KB/Keybinds.lua" ] && ! grep -q "$GRANA" "$KB/Keybinds.lua"; then
    cp -p "$KB/Keybinds.lua" "$KB/Keybinds.lua.bak-$CARIMBO"
    printf '\n-- Pitágoras: painel como scratchpad (special workspace "grana")\nhl.bind(mainMod .. " + SHIFT + X", hl.dsp.exec_cmd(os.getenv("HOME") .. "/.config/hypr/scripts/gastos-grana.sh"))\n' >> "$KB/Keybinds.lua"
    echo "atalho Super+Shift+X: Keybinds.lua"
fi
if [ -f "$KB/Keybinds.conf" ] && ! grep -q "$GRANA" "$KB/Keybinds.conf"; then
    cp -p "$KB/Keybinds.conf" "$KB/Keybinds.conf.bak-$CARIMBO"
    printf '\nbindd = $mainMod SHIFT, X, painel do Pitágoras (scratchpad), exec, $HOME/.config/hypr/scripts/gastos-grana.sh\n' >> "$KB/Keybinds.conf"
    echo "atalho Super+Shift+X: Keybinds.conf"
fi

echo "aura instalada: $DEST/gastos-aura.sh + timer pitagoras-aura (5 min)"
