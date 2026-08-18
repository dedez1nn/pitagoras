#!/usr/bin/env bash
# Módulo custom/gastos da waybar: imprime o JSON do ciclo atual.
#
# A waybar é iniciada junto com a sessão e não herda o PATH do shell
# interativo, então ~/.local/bin não está lá. O binário é resolvido por
# caminho absoluto, com o PATH como segunda opção.
#
# Falha silenciosa com um texto neutro — um erro aqui não pode derrubar a barra.
set -uo pipefail

GASTOS_BIN="${GASTOS_BIN:-$HOME/.local/bin/gastos}"
[ -x "$GASTOS_BIN" ] || GASTOS_BIN="$(command -v gastos 2>/dev/null || true)"

if [ -n "$GASTOS_BIN" ] && [ -x "$GASTOS_BIN" ]; then
    saida=$("$GASTOS_BIN" waybar 2>/dev/null) || saida=''
else
    saida=''
fi

if [ -z "$saida" ]; then
    printf '{"text":"󰄨 —","tooltip":"gastos indisponível","class":"vazio"}\n'
else
    printf '%s\n' "$saida"
fi
