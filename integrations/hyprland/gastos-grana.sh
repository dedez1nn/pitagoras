#!/usr/bin/env bash
# Special workspace "grana": o painel do Pitágoras como scratchpad.
# O mesmo atalho mostra e esconde, por cima do que estiver aberto. Se o painel
# ainda não existe, abre e já manda para o scratchpad.
#
# Usa `hyprctl eval` (Lua), porque o Hyprland 0.56 com config Lua não aceita
# os dispatchers antigos. O painel é achado pela classe da janela: o Brave no
# modo --app deriva o app_id do host (brave-127.0.0.1__...), e os outros
# navegadores respeitam --class=gastos-painel.
set -uo pipefail

PAINEL="${GASTOS_PAINEL_SH:-$HOME/.config/waybar/gastos-painel.sh}"
ESPECIAL="grana"

endereco() {
    hyprctl clients -j 2>/dev/null | python3 -c "
import json, sys
try:
    for c in json.load(sys.stdin):
        cls = c.get('class', '')
        if cls == 'gastos-painel' or cls.startswith('brave-127.0.0.1'):
            print(c['address']); break
except Exception:
    pass
"
}

alternar() { hyprctl eval "hl.dispatch(hl.dsp.workspace.toggle_special(\"$ESPECIAL\"))" >/dev/null; }

end=$(endereco)
if [ -z "$end" ]; then
    setsid "$PAINEL" >/dev/null 2>&1 &
    for _ in $(seq 1 60); do
        end=$(endereco); [ -n "$end" ] && break
        sleep 0.2
    done
    [ -z "$end" ] && { notify-send -a pitagoras "painel" "a janela não apareceu" 2>/dev/null; exit 1; }
fi

# Já está no scratchpad? Então só alterna. Senão, move, deixa flutuante e centraliza.
onde=$(hyprctl clients -j | python3 -c "
import json, sys
for c in json.load(sys.stdin):
    if c['address'] == '$end':
        print(c['workspace']['name']); break
")
if [ "$onde" != "special:$ESPECIAL" ]; then
    w="address:$end"
    hyprctl eval "hl.dispatch(hl.dsp.window.move({workspace=\"special:$ESPECIAL\",window=\"$w\",follow=false}))" >/dev/null
    hyprctl eval "hl.dispatch(hl.dsp.window.float({action=\"enable\",window=\"$w\"}))" >/dev/null
    hyprctl eval "hl.dispatch(hl.dsp.window.resize({x=1180,y=760,exact=true,window=\"$w\"}))" >/dev/null
    hyprctl eval "hl.dispatch(hl.dsp.window.center({window=\"$w\"}))" >/dev/null
    # mostra o scratchpad se ele ainda não está aberto
    ativo=$(hyprctl monitors -j | python3 -c "
import json, sys
print(any(m['specialWorkspace']['name'] == 'special:$ESPECIAL' for m in json.load(sys.stdin)))")
    [ "$ativo" = "True" ] || alternar
else
    alternar
fi
