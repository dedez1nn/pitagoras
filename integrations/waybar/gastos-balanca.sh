#!/usr/bin/env bash
# image#gastos-balanca: uma balança que inclina de verdade, em qualquer grau,
# e só aparece quando está desequilibrada.
#
# O prato esquerdo leva os gastos, o direito o que entra (recebimento). A
# inclinação é contínua: ângulo = (pct - 100) * 0.30, limitado a ±25 graus.
# Gastou menos do que entra -> o lado do gasto sobe; gastou mais -> desce.
# Abaixo de GASTOS_BALANCA_MIN graus (0,5 por padrão) a balança é considerada
# equilibrada e o módulo some (saída vazia). Com o saldo oculto também some, porque o ângulo
# e a cor entregariam o estado.
#
# Contrato do módulo image: linha 1 = caminho da imagem, linha 2 = tooltip.
# Sobre cada prato há um bloco: no dos gastos, vermelho se já passou do que
# entra e verde se não; no de entrada, o contrário (verde enquanto cobre, vermelho
# quando falta). O bloco dos gastos cresce com o gasto.
# O PNG é gerado por rsvg-convert e guardado em cache, um por grau e estado.
set -uo pipefail

GASTOS_BIN="${GASTOS_BIN:-$HOME/.local/bin/pitagoras}"
[ -x "$GASTOS_BIN" ] || GASTOS_BIN="$(command -v pitagoras 2>/dev/null || true)"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/pitagoras/balanca"
MIN="${GASTOS_BALANCA_MIN:-0.5}"

[ -n "$GASTOS_BIN" ] && [ -x "$GASTOS_BIN" ] || exit 0
command -v rsvg-convert >/dev/null 2>&1 || exit 0
mkdir -p "$CACHE"

"$GASTOS_BIN" status --json 2>/dev/null | python3 -c "
import json, math, subprocess, sys
cache, minimo = sys.argv[1], float(sys.argv[2])
try:
    st = json.load(sys.stdin)
except Exception:
    sys.exit(0)
if st.get('oculto') or st.get('estado') not in ('good', 'warn', 'crit'):
    sys.exit(0)

pct = st['pct']
ang = max(-25.0, min(25.0, (pct - 100) * 0.30))
if abs(ang) < minimo:
    sys.exit(0)
grau = round(ang)
cor = {'good': '#78ffb4', 'warn': '#ffbe6e', 'crit': '#ff6464'}[st['estado']]
VERDE, VERMELHO = '#3ddc84', '#ff4d4d'
passou = pct >= 100
c_gasto = VERMELHO if passou else VERDE
c_entra = VERMELHO if passou else VERDE
h_gasto = 3 + round(6 * min(pct, 200) / 200)   # 3 a 9
png = f'{cache}/{st[\"estado\"]}{grau:+d}-{h_gasto}{\"r\" if passou else \"v\"}.png'

import os
if not os.path.exists(png):
    a = math.radians(grau)
    cx, topo, L = 24.0, 9.0, 19.0
    lx, ly = cx - L * math.cos(a), topo + L * math.sin(a)
    rx, ry = cx + L * math.cos(a), topo - L * math.sin(a)
    def prato(x, y, fill, bloco, h):
        fundo = y + 12
        return (f'<path d=\"M{x:.2f} {y:.2f} L{x-7:.2f} {fundo:.2f} M{x:.2f} {y:.2f} L{x+7:.2f} {fundo:.2f}\" '
                f'stroke=\"#d8d8d8\" stroke-width=\"1\" fill=\"none\"/>'
                f'<path d=\"M{x-8:.2f} {fundo:.2f} A8 8 0 0 0 {x+8:.2f} {fundo:.2f} Z\" fill=\"{fill}\"/>'
                f'<rect x=\"{x-5:.2f}\" y=\"{fundo-h:.2f}\" width=\"10\" height=\"{h}\" rx=\"1.2\" fill=\"{bloco}\" stroke=\"#00000055\" stroke-width=\"0.6\"/>')
    svg = (f'<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"96\" height=\"96\" viewBox=\"0 0 48 48\">'
           f'<g stroke=\"#e6e6e6\" stroke-width=\"2\" stroke-linecap=\"round\" fill=\"none\">'
           f'<path d=\"M{cx-9} 45 H{cx+9} M{cx} 45 V{topo}\"/>'
           f'<path d=\"M{lx:.2f} {ly:.2f} L{rx:.2f} {ry:.2f}\" stroke-width=\"2.4\"/></g>'
           + prato(lx, ly, cor, c_gasto, h_gasto) + prato(rx, ry, '#9a9a9a', c_entra, 6) +
           f'<circle cx=\"{cx}\" cy=\"{topo}\" r=\"2.6\" fill=\"#ffffff\"/></svg>')
    subprocess.run(['rsvg-convert', '-w', '96', '-h', '96', '-o', png], input=svg.encode(), check=True)

lado = 'gastos pesam mais' if ang > 0 else 'sobra do que entra'
print(png)
print(f'Pitágoras · {st[\"rotulo\"]} · {pct:.0f}% do recebimento · {lado}')
" "$CACHE" "$MIN"
