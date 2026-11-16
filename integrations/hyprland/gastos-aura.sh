#!/usr/bin/env bash
# Aura: a borda da janela ativa no Hyprland assume a cor do estado do mês.
#
#   good/vazio/oculto -> borda original do tema (o Pitágoras não aparece)
#   warn              -> âmbar
#   crit              -> vermelho
#
# Lê `pitagoras status --json` (o núcleo não sabe que isto existe) e aplica
# com `hyprctl eval`, que vale só até o próximo reload do Hyprland. Por
# isso o timer roda de tempos em tempos: reaplica sozinho depois de um reload.
# Com o saldo oculto a borda volta ao normal, senão a cor entregaria o estado.
set -uo pipefail

GASTOS_BIN="${GASTOS_BIN:-$HOME/.local/bin/pitagoras}"
[ -x "$GASTOS_BIN" ] || GASTOS_BIN="$(command -v pitagoras 2>/dev/null || true)"
DADOS="${XDG_DATA_HOME:-$HOME/.local/share}/gastos"
ORIGINAL="$DADOS/aura-borda-original"
COR_WARN="${GASTOS_AURA_WARN:-rgba(f0a43aff)}"
COR_CRIT="${GASTOS_AURA_CRIT:-rgba(ff6a5cff)}"

command -v hyprctl >/dev/null 2>&1 || exit 0
[ -n "$GASTOS_BIN" ] && [ -x "$GASTOS_BIN" ] || exit 0
mkdir -p "$DADOS"

estado=$("$GASTOS_BIN" status --json 2>/dev/null | python3 -c "
import json, sys
try:
    print(json.load(sys.stdin).get('estado', 'vazio'))
except Exception:
    print('vazio')
")

# O Hyprland 0.56 com config em Lua não aceita `hyprctl keyword`: a troca é
# feita com `hyprctl eval`. O getoption devolve a cor como "AARRGGBB 0deg"
# (ou várias, se for gradiente); aqui isso vira a tabela Lua equivalente.
lua_borda() {
    python3 -c "
import sys
cores = sys.argv[1:]
ang = 0
cs = []
for c in cores:
    if c.endswith('deg'):
        ang = int(float(c[:-3]))
    else:
        cs.append('rgba(%s%s)' % (c[2:8], c[0:2]))
print('hl.config({general={col={active_border={colors={%s},angle=%d}}}})'
      % (','.join('\"%s\"' % c for c in cs), ang))
" "$@"
}

aplicar_hex() {  # \$1 = rgba(rrggbbaa)
    hyprctl eval "hl.config({general={col={active_border=\"$1\"}}})" >/dev/null
}

# Guarda a borda do tema antes da primeira troca, para poder voltar a ela.
# Se o arquivo já existe, a borda atual pode ser a nossa e não é lida de novo.
guardar_original() {
    [ -s "$ORIGINAL" ] && return
    hyprctl getoption general:col.active_border -j 2>/dev/null | python3 -c "
import json, sys
try:
    print(json.load(sys.stdin)['gradient'])
except Exception:
    pass
" > "$ORIGINAL"
}

case "$estado" in
    warn) guardar_original; aplicar_hex "$COR_WARN" ;;
    crit) guardar_original; aplicar_hex "$COR_CRIT" ;;
    *)
        if [ -s "$ORIGINAL" ]; then
            # shellcheck disable=SC2046
            hyprctl eval "$(lua_borda $(cat "$ORIGINAL"))" >/dev/null
            rm -f "$ORIGINAL"
        fi
        ;;
esac
printf '%s\n' "$estado" > "$DADOS/aura"
