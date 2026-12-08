#!/usr/bin/env bash
# Instala só o comando `pitagoras` — universal, sem tocar em nada de desktop.
#
# Cria ~/.local/bin/pitagoras apontando para este repositório. O pacote não
# tem dependências, então roda com o Python do sistema — sem venv para
# ativar, o que importa porque integrações ambiente (waybar, por exemplo)
# chamam o binário a cada poucos segundos e não herdam o PATH do shell
# interativo.
#
# Alternativa equivalente, se preferir o caminho padrão do Python:
# `pipx install .` (ou `pip install -e .`) — o pyproject.toml já expõe o
# entry point `pitagoras`. Este script existe porque o wrapper com `sed` é
# mais simples de auditar e não depende de pipx estar instalado.
#
# Integrações com um ambiente específico (Waybar/Hyprland, por exemplo) são
# opcionais e vivem em integrations/<nome>/instalar.sh — rode este script
# primeiro, o `pitagoras` isolado já funciona por linha de comando sem
# nenhuma delas.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN="$HOME/.local/bin"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

info() { printf '  %s\n' "$*"; }

echo "instalando o comando pitagoras a partir de $RAIZ"

mkdir -p "$BIN"
sed "s|^GASTOS_RAIZ=.*|GASTOS_RAIZ=\"\${GASTOS_RAIZ:-$RAIZ}\"|" \
    "$RAIZ/scripts/gastos" > "$BIN/pitagoras"
chmod +x "$BIN/pitagoras"
info "comando: $BIN/pitagoras"

# ------------------------------------------------ cliente nativo (opcional)
# A janela do Pitágoras em Rust (cliente/). Só compila se houver cargo; sem
# ele, o menu e a barra continuam abrindo o painel no navegador. A primeira
# compilação leva alguns minutos; as seguintes, segundos.
if command -v cargo >/dev/null 2>&1; then
    info "compilando o cliente nativo (cliente/)..."
    if cargo build --release --manifest-path "$RAIZ/cliente/Cargo.toml" --quiet; then
        install -m 755 "$RAIZ/cliente/target/release/pitagoras-cliente" "$BIN/pitagoras-cliente"
        info "cliente: $BIN/pitagoras-cliente"
    else
        info "cliente: a compilação falhou, o menu segue abrindo o painel web"
    fi
else
    info "cliente: cargo não encontrado, o menu segue abrindo o painel web"
fi

# --------------------------------------------- entrada no menu (Linux)
# Registra "Pitágoras" no menu de aplicativos de qualquer ambiente gráfico
# (GNOME, KDE, XFCE...) — não depende de Waybar nem de Hyprland. O painel
# já roda em qualquer SO; isto só resolve o "onde eu clico" no Linux.
mkdir -p "$APPS"
sed -e "s|^Exec=.*|Exec=$RAIZ/scripts/gastos-painel.sh|" \
    -e "s|^Icon=.*|Icon=$RAIZ/scripts/gastos-pitagoras.png|" \
    "$RAIZ/scripts/gastos.desktop" > "$APPS/pitagoras.desktop"
chmod 644 "$APPS/pitagoras.desktop"
if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$APPS/pitagoras.desktop" \
        && info "menu: $APPS/pitagoras.desktop (válido)" \
        || info "menu: $APPS/pitagoras.desktop (aviso do validador acima, não bloqueia)"
else
    info "menu: $APPS/pitagoras.desktop"
fi
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" 2>/dev/null || true

echo
echo "pronto. \`$BIN/pitagoras\` já funciona — confira com: pitagoras resumo"
echo "(garanta que $BIN está no seu PATH)"
echo "e \"Pitágoras\" já aparece no menu de aplicativos"
echo
echo "usa Waybar? a integração opcional fica em:"
echo "  integrations/waybar/instalar.sh"
