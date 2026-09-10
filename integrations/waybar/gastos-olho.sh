#!/usr/bin/env bash
# Botão (ícone de olho) ao lado do módulo da waybar: alterna
# esconder/mostrar o saldo.
#
# O ícone é gastos-olho.png (glifo de olho normal, nf-md-eye), não mais
# gastos-pitagoras.png: com o custom/gastos também usando o ícone do
# Pitágoras (veio depois desta integração), os dois lado a lado ficavam
# com a mesma figura repetida. Continua estático de propósito — ver
# decisões abaixo.
#
# Módulo de imagem (image#gastos-olho): sem argumento, imprime
# "$caminho_do_icone\n$tooltip" — contrato do módulo image da waybar, que
# não é JSON como o custom/gastos. Com --toggle (on-click), vira o flag e
# sinaliza a waybar para redesenhar os dois módulos na hora.
set -uo pipefail

# A waybar/Hyprland não herdam o PATH do shell interativo; resolve por caminho
# absoluto, caindo para o PATH se o binário estiver instalado em outro lugar.
GASTOS_BIN="${GASTOS_BIN:-$HOME/.local/bin/pitagoras}"
[ -x "$GASTOS_BIN" ] || GASTOS_BIN="$(command -v pitagoras 2>/dev/null || true)"

ICONE="$HOME/.config/waybar/gastos-olho.png"
SINAL=${GASTOS_SINAL_WAYBAR:-6}

if [ "${1:-}" = "--toggle" ]; then
    [ -n "$GASTOS_BIN" ] && [ -x "$GASTOS_BIN" ] && "$GASTOS_BIN" oculto --toggle
    pkill -RTMIN+"$SINAL" waybar 2>/dev/null || true
    exit 0
fi

tooltip="ocultar saldo"
if [ -n "$GASTOS_BIN" ] && [ -x "$GASTOS_BIN" ]; then
    tooltip="$("$GASTOS_BIN" oculto 2>/dev/null || echo "$tooltip")"
fi

printf '%s\n%s\n' "$ICONE" "$tooltip"
