#!/usr/bin/env bash
# Integração opcional: avisos grandes do Pitágoras (toast e overlay) em
# Quickshell. Copia a config para ~/.config/quickshell/pitagoras, registra o
# autostart no Hyprland (Lua e .conf, o que existir) e sobe agora.
# Idempotente; faz backup com timestamp dos arquivos de config que altera.
set -euo pipefail
AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CARIMBO="$(date +%Y%m%d-%H%M%S)"
UC="$HOME/.config/hypr/UserConfigs"

command -v qs >/dev/null 2>&1 || { echo "quickshell (qs) não encontrado" >&2; exit 1; }

mkdir -p "$HOME/.config/quickshell/pitagoras"
install -m 644 "$AQUI/pitagoras/shell.qml" "$HOME/.config/quickshell/pitagoras/shell.qml"
echo "  config: ~/.config/quickshell/pitagoras/shell.qml"

if [ -f "$UC/Startup_Apps.lua" ] && ! grep -q 'qs -c pitagoras' "$UC/Startup_Apps.lua"; then
    cp -p "$UC/Startup_Apps.lua" "$UC/Startup_Apps.lua.bak-$CARIMBO"
    python3 - "$UC/Startup_Apps.lua" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
i = s.rindex("end)")
s = s[:i] + '    hl.exec_cmd("qs -c pitagoras")\n' + s[i:]
open(p, "w", encoding="utf-8").write(s)
PY
    echo "  autostart: Startup_Apps.lua"
fi
if [ -f "$UC/Startup_Apps.conf" ] && ! grep -q 'qs -c pitagoras' "$UC/Startup_Apps.conf"; then
    cp -p "$UC/Startup_Apps.conf" "$UC/Startup_Apps.conf.bak-$CARIMBO"
    printf 'exec-once = qs -c pitagoras\n' >> "$UC/Startup_Apps.conf"
    echo "  autostart: Startup_Apps.conf"
fi

# O Quickshell recarrega sozinho ao mudar o shell.qml; só sobe se não estiver rodando.
# (`qs list` sai com 0 mesmo sem instância, então olha a saída.)
if ! qs -c pitagoras list 2>/dev/null | grep -q '^Instance'; then
    setsid -f qs -c pitagoras >/dev/null 2>&1
    echo "  iniciado"
fi
