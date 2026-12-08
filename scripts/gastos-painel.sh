#!/usr/bin/env bash
# Abre o painel: sobe o servidor local se ainda não estiver de pé e abre uma
# janela dedicada do navegador (sem abas, sem barra de endereço).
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

# Cliente nativo (cliente/, Rust + Slint): é a janela padrão quando está
# instalado. Usa uma fração da memória de uma janela de navegador e fala com o
# mesmo servidor que acabou de ser garantido acima. GASTOS_WEB=1 força o painel
# no navegador, que ainda tem as abas que o cliente não trouxe (Investir,
# Relatório, importações).
CLIENTE="${GASTOS_CLIENTE:-$HOME/.local/bin/pitagoras-cliente}"
[ -x "$CLIENTE" ] || CLIENTE="$(command -v pitagoras-cliente 2>/dev/null || true)"
if [ -z "${GASTOS_WEB:-}" ] && [ -n "$CLIENTE" ] && [ -x "$CLIENTE" ]; then
    GASTOS_PORTA="$PORTA" setsid "$CLIENTE" >/dev/null 2>&1 &
    exit 0
fi

# O --class é passado por educação, mas Chromium/Brave no Wayland ignoram ele
# no modo --app e derivam o app_id do host da URL (brave-127.0.0.1__-Default).
# Só importa pra quem usa a integração opcional de Hyprland: é essa classe
# que a windowrule casa para deixar a janela flutuante — ver
# integrations/waybar/instalar.sh. Fora desse caso, a linha abaixo não muda
# nada visível.
#
# Tentei um --user-data-dir dedicado para forçar a classe: não força, e ainda
# custa dezenas de segundos de onboarding num perfil novo. Sem isso o Brave
# repassa para a instância já aberta e a janela sobe em poucos segundos.
for nav in brave chromium google-chrome-stable microsoft-edge; do
    if command -v "$nav" >/dev/null 2>&1; then
        # Sem exec: se o navegador falhar, ainda dá para avisar em vez de
        # morrer calado — um clique que não faz nada é o pior retorno possível.
        "$nav" --app="$URL" --class=gastos-painel --name=gastos-painel && exit 0
        aviso "$nav não conseguiu abrir o painel ($URL)"
        exit 1
    fi
done

if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" && exit 0
fi
aviso "nenhum navegador encontrado para abrir $URL"
exit 1
