#!/usr/bin/env bash
# Liga o gastos ao desktop: comando no PATH, módulo na waybar, atalho no Hyprland.
#
# Idempotente — rodar de novo não duplica nada. Todo arquivo de config tocado
# ganha um backup com timestamp antes da primeira alteração.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WAYBAR="$HOME/.config/waybar"
HYPR="$HOME/.config/hypr/configs"
BIN="$HOME/.local/bin"
CARIMBO="$(date +%Y%m%d-%H%M%S)"
SINAL=6
# Super+G e Super+Shift+G já estavam ocupados no tema (toggle group / game
# mode). X estava livre. Troque aqui se preferir outra tecla.
TECLA="${GASTOS_TECLA:-X}"
# Como o painel se comporta na tela: "tiled" entra no layout do Hyprland como
# qualquer outra janela; "flutuante" abre centrado por cima, estilo widget.
JANELA="${GASTOS_JANELA:-tiled}"

info() { printf '  %s\n' "$*"; }
backup() {
    local alvo; alvo="$(readlink -f "$1")"
    cp -p "$alvo" "$alvo.bak-$CARIMBO"
    info "backup: $(basename "$alvo").bak-$CARIMBO"
}

echo "instalando a partir de $RAIZ"

# ---------------------------------------------------------- comando
mkdir -p "$BIN"
sed "s|^GASTOS_RAIZ=.*|GASTOS_RAIZ=\"\${GASTOS_RAIZ:-$RAIZ}\"|" \
    "$RAIZ/scripts/gastos" > "$BIN/gastos"
chmod +x "$BIN/gastos"
info "comando: $BIN/gastos"

# ------------------------------------------------ scripts da waybar
for s in gastos-waybar.sh gastos-add.sh gastos-painel.sh; do
    install -m 755 "$RAIZ/scripts/$s" "$WAYBAR/$s"
done
info "scripts: $WAYBAR/gastos-*.sh"

# --------------------------------------------- módulo em UserModules
if grep -q '"custom/gastos"' "$WAYBAR/UserModules"; then
    info "módulo custom/gastos: já presente"
else
    backup "$WAYBAR/UserModules"
    # Entra logo após a primeira chave de abertura do objeto.
    python3 - "$WAYBAR/UserModules" "$SINAL" <<'PY'
import sys
caminho, sinal = sys.argv[1], sys.argv[2]
texto = open(caminho, encoding="utf-8").read()
bloco = f'''
"custom/gastos": {{
    "exec": "$HOME/.config/waybar/gastos-waybar.sh",
    "return-type": "json",
    "interval": 300,
    "signal": {sinal},
    "exec-on-event": true,
    "tooltip": true,
    "on-click": "$HOME/.config/waybar/gastos-painel.sh",
    "on-click-right": "$HOME/.config/waybar/gastos-add.sh",
    "on-click-middle": "pkill -RTMIN+{sinal} waybar"
}},
'''
i = texto.index("{")
open(caminho, "w", encoding="utf-8").write(texto[:i+1] + bloco + texto[i+1:])
PY
    info "módulo custom/gastos: adicionado (sinal RTMIN+$SINAL)"
fi

# --------------------------------------------- posição na barra
CONFIG="$(readlink -f "$WAYBAR/config")"
if grep -q '"custom/gastos"' "$CONFIG"; then
    info "posição na barra: já configurada"
else
    backup "$WAYBAR/config"
    python3 - "$CONFIG" <<'PY'
import re, sys
caminho = sys.argv[1]
texto = open(caminho, encoding="utf-8").read()
# Entra no começo da modules-right, à esquerda do custom/updates.
m = re.search(r'("modules-right"\s*:\s*\[)', texto)
if not m:
    sys.exit("modules-right não encontrado")
i = m.end()
open(caminho, "w", encoding="utf-8").write(
    texto[:i] + '\n    "custom/gastos",' + texto[i:])
PY
    info "posição na barra: início da modules-right"
fi

# --------------------------------------------- estilo
ESTILO="$(readlink -f "$WAYBAR/style.css")"
if grep -q 'custom-gastos' "$ESTILO"; then
    info "estilo: já presente"
else
    backup "$WAYBAR/style.css"
    cat >> "$ESTILO" <<'CSS'

/* ---- GASTOS (ciclo da fatura) ---- */

#custom-gastos {
    padding: 0 8px;
    font-weight: 500;
    transition: all 0.20s ease;
}

#custom-gastos.good {
    color: rgba(120, 255, 180, 0.95);
}

#custom-gastos.warn {
    color: rgba(255, 190, 110, 0.95);
}

#custom-gastos.crit {
    color: rgba(255, 100, 100, 0.95);
}

#custom-gastos.vazio {
    color: rgba(255, 255, 255, 0.45);
}
CSS
    info "estilo: cores de estado adicionadas"
fi

# --------------------------------------------- atalho do Hyprland
KEYS="$HYPR/Keybinds.conf"
if grep -q 'gastos-add.sh' "$KEYS"; then
    info "atalho Super+$TECLA: já presente"
elif grep -qiE "^[[:space:]]*bind[a-z]*[[:space:]]*=[^,]*,[[:space:]]*$TECLA[[:space:]]*," "$KEYS"; then
    info "atalho Super+$TECLA: JÁ OCUPADO — rode com GASTOS_TECLA=<tecla> para escolher outra"
else
    backup "$KEYS"
    cat >> "$KEYS" <<HYPR

# lançamento rápido de gasto (rofi)
bindd = \$mainMod, $TECLA, lançar gasto, exec, \$HOME/.config/waybar/gastos-add.sh
HYPR
    info "atalho: Super+$TECLA → lançamento rápido"
fi

# --------------------------------------------- janela do painel
REGRAS="$HYPR/WindowRules.conf"
if grep -q 'Gastos-Painel' "$REGRAS"; then
    info "regra de janela: já presente (edite $REGRAS para mudar)"
else
    if [ "$JANELA" = "tiled" ]; then
        info "regra de janela: nenhuma — o painel entra no tiling (padrão)"
    else
        backup "$REGRAS"
        # Chromium/Brave no Wayland ignoram o --class no modo --app e derivam o
        # app_id do host da URL. Casar por título não resolve: a regra é
        # avaliada quando a janela abre, antes de a página definir o <title>.
        # Por isso as duas classes.
        cat >> "$REGRAS" <<'HYPR'

# painel de gastos: janela flutuante, centrada
windowrule {
    name = Gastos-Painel
    match:class = ^(gastos-painel)$
    float = on
    center = on
    size = (monitor_w*0.72) (monitor_h*0.82)
}
windowrule {
    name = Gastos-Painel-Chromium
    match:class = ^(brave|chromium|google-chrome)-127\.0\.0\.1.*$
    float = on
    center = on
    size = (monitor_w*0.72) (monitor_h*0.82)
}
HYPR
        info "regra de janela: painel flutuante e centrado"
    fi
fi

echo
echo "pronto. recarregue a barra com:  pkill -SIGUSR2 waybar"
echo "e o Hyprland com:                hyprctl reload"
