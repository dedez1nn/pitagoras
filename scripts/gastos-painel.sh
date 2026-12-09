#!/usr/bin/env bash
# Abre o painel: sobe o servidor local se ainda não estiver de pé e abre o
# cliente nativo (cliente/, Rust + Slint). Navegador só com GASTOS_WEB=1.
#
# Genérico — não depende de Waybar nem de Hyprland. É o que o gastos.desktop
# usa em qualquer ambiente Linux, e a integração opcional de Waybar reaproveita
# este mesmo script como alvo do clique na barra.
set -uo pipefail

# Lançadores de menu e barras de status não herdam o PATH do shell
# interativo; resolve por caminho absoluto, caindo para o PATH se o binário
# estiver instalado em outro lugar.
GASTOS_BIN="${GASTOS_BIN:-$HOME/.local/bin/pitagoras}"
[ -x "$GASTOS_BIN" ] || GASTOS_BIN="$(command -v pitagoras 2>/dev/null || true)"
if [ ! -x "$GASTOS_BIN" ]; then
    notify-send -a pitagoras -u critical "pitagoras não encontrado" \
        "rode scripts/instalar.sh no repositório" 2>/dev/null || true
    exit 1
fi

PORTA=${GASTOS_PORTA:-8777}
URL="http://127.0.0.1:$PORTA"

aviso() { notify-send -a pitagoras -u critical -i dialog-error "painel" "$1" 2>/dev/null || true; }

if ! curl -sf -o /dev/null --max-time 1 "$URL"; then
    setsid "$GASTOS_BIN" painel --porta "$PORTA" --sem-navegador >/dev/null 2>&1 &
    no_ar=0
    for _ in $(seq 1 40); do
        if curl -sf -o /dev/null --max-time 1 "$URL"; then no_ar=1; break; fi
        sleep 0.15
    done
    if [ "$no_ar" -eq 0 ]; then
        aviso "o servidor não subiu na porta $PORTA"
        exit 1
    fi
fi

# Painel web, só quando pedido: o servidor continua servindo a página em
# $URL, mas o cliente nativo é a janela do dia a dia.
if [ -n "${GASTOS_WEB:-}" ]; then
    xdg-open "$URL" >/dev/null 2>&1 && exit 0
    aviso "não consegui abrir $URL no navegador"
    exit 1
fi

# Cliente nativo: uma fração da memória de uma janela de navegador, falando
# com o mesmo servidor que acabou de ser garantido acima.
CLIENTE="${GASTOS_CLIENTE:-$HOME/.local/bin/pitagoras-cliente}"
[ -x "$CLIENTE" ] || CLIENTE="$(command -v pitagoras-cliente 2>/dev/null || true)"
if [ -z "$CLIENTE" ] || [ ! -x "$CLIENTE" ]; then
    aviso "cliente nativo não instalado: rode scripts/instalar.sh (precisa do Rust, cargo)"
    exit 1
fi
GASTOS_PORTA="$PORTA" setsid "$CLIENTE" >/dev/null 2>&1 &
exit 0
