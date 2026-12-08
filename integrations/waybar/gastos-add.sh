#!/usr/bin/env bash
# Lançamento rápido via rofi.
#
# Uma linha só: "lanchonete 23,45 lazer". A categoria pode ser omitida — o parser
# chuta pelo histórico. Depois de lançar, sinaliza a waybar para atualizar na
# hora em vez de esperar o próximo intervalo.
set -uo pipefail

# A waybar/Hyprland não herdam o PATH do shell interativo; resolve por caminho
# absoluto, caindo para o PATH se o binário estiver instalado em outro lugar.
GASTOS_BIN="${GASTOS_BIN:-$HOME/.local/bin/pitagoras}"
[ -x "$GASTOS_BIN" ] || GASTOS_BIN="$(command -v pitagoras 2>/dev/null || true)"
if [ ! -x "$GASTOS_BIN" ]; then
    notify-send -a pitagoras -u critical "pitagoras não encontrado" \
        "rode scripts/instalar.sh no repositório" 2>/dev/null || true
    exit 1
fi

SINAL=${GASTOS_SINAL_WAYBAR:-6}

atualiza_barra() {
    pkill -RTMIN+$SINAL waybar 2>/dev/null || true
    # Aura do Hyprland (integrations/hyprland), se estiver instalada.
    local aura="$HOME/.config/hypr/scripts/gastos-aura.sh"
    [ -x "$aura" ] && "$aura" >/dev/null 2>&1 &
    # Avisos grandes (integrations/quickshell), se estiverem rodando.
    qs -c pitagoras ipc call pitagoras verificar >/dev/null 2>&1 &
}

resumo=$("$GASTOS_BIN" resumo 2>/dev/null | sed -n '1p')
# listview desabilitada: é um campo de entrada, não um seletor — sem isso o
# tema abre uma lista vazia ocupando meia tela.
linha=$(rofi -dmenu -p "gasto" \
    -mesg "${resumo:-novo lançamento}" \
    -theme-str 'window {width: 44em;} listview {enabled: false;} inputbar {children: [prompt,entry];} entry {placeholder: "lanchonete 23,45 lazer";}' \
    < /dev/null) || exit 0

[ -z "${linha// }" ] && exit 0

resposta=$("$GASTOS_BIN" add --json "$linha" 2>/dev/null)

# Lê um campo do JSON sem depender de jq.
campo() {
    printf '%s' "$resposta" | python3 -c "
import json, sys
try:
    print(json.load(sys.stdin).get('$1', ''))
except Exception:
    print('')
" 2>/dev/null
}

if [ "$(campo ok)" = "True" ]; then
    notify-send -a pitagoras -i emblem-default "lançado" \
        "$(campo texto)
$(campo detalhe)" 2>/dev/null || true
    atualiza_barra
else
    erro="$(campo erro)"
    notify-send -a pitagoras -u critical -i dialog-error "não lançado" \
        "${erro:-não foi possível lançar}" 2>/dev/null || true
fi
