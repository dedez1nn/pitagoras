#!/usr/bin/env bash
# Instala só o comando `gastos` — universal, sem tocar em nada de desktop.
#
# Cria ~/.local/bin/gastos apontando para este repositório. O pacote não tem
# dependências, então roda com o Python do sistema — sem venv para ativar, o
# que importa porque integrações ambiente (waybar, por exemplo) chamam o
# binário a cada poucos segundos e não herdam o PATH do shell interativo.
#
# Alternativa equivalente, se preferir o caminho padrão do Python:
# `pipx install .` (ou `pip install -e .`) — o pyproject.toml já expõe o
# entry point `gastos`. Este script existe porque o wrapper com `sed` é mais
# simples de auditar e não depende de pipx estar instalado.
#
# Integrações com um ambiente específico (Waybar/Hyprland, por exemplo) são
# opcionais e vivem em integrations/<nome>/instalar.sh — rode este script
# primeiro, o `gastos` isolado já funciona por linha de comando sem nenhuma
# delas.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN="$HOME/.local/bin"

info() { printf '  %s\n' "$*"; }

echo "instalando o comando gastos a partir de $RAIZ"

mkdir -p "$BIN"
sed "s|^GASTOS_RAIZ=.*|GASTOS_RAIZ=\"\${GASTOS_RAIZ:-$RAIZ}\"|" \
    "$RAIZ/scripts/gastos" > "$BIN/gastos"
chmod +x "$BIN/gastos"
info "comando: $BIN/gastos"

echo
echo "pronto. \`$BIN/gastos\` já funciona — confira com: gastos resumo"
echo "(garanta que $BIN está no seu PATH)"
echo
echo "usa Waybar? a integração opcional fica em:"
echo "  integrations/waybar/instalar.sh"
