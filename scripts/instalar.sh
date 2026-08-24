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
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

info() { printf '  %s\n' "$*"; }

echo "instalando o comando gastos a partir de $RAIZ"

mkdir -p "$BIN"
sed "s|^GASTOS_RAIZ=.*|GASTOS_RAIZ=\"\${GASTOS_RAIZ:-$RAIZ}\"|" \
    "$RAIZ/scripts/gastos" > "$BIN/gastos"
chmod +x "$BIN/gastos"
info "comando: $BIN/gastos"

# --------------------------------------------- entrada no menu (Linux)
# Registra "Pitágoras" no menu de aplicativos de qualquer ambiente gráfico
# (GNOME, KDE, XFCE...) — não depende de Waybar nem de Hyprland. O painel
# já roda em qualquer SO; isto só resolve o "onde eu clico" no Linux.
mkdir -p "$APPS"
sed -e "s|^Exec=.*|Exec=$RAIZ/scripts/gastos-painel.sh|" \
    -e "s|^Icon=.*|Icon=$RAIZ/scripts/gastos-pitagoras.png|" \
    "$RAIZ/scripts/gastos.desktop" > "$APPS/gastos.desktop"
chmod 644 "$APPS/gastos.desktop"
if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$APPS/gastos.desktop" \
        && info "menu: $APPS/gastos.desktop (válido)" \
        || info "menu: $APPS/gastos.desktop (aviso do validador acima, não bloqueia)"
else
    info "menu: $APPS/gastos.desktop"
fi
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" 2>/dev/null || true

echo
echo "pronto. \`$BIN/gastos\` já funciona — confira com: gastos resumo"
echo "(garanta que $BIN está no seu PATH)"
echo "e \"Pitágoras\" já aparece no menu de aplicativos"
echo
echo "usa Waybar? a integração opcional fica em:"
echo "  integrations/waybar/instalar.sh"
