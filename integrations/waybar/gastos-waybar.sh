#!/usr/bin/env bash
# Módulo custom/gastos da waybar: imprime o JSON do mês atual.
#
# A waybar é iniciada junto com a sessão e não herda o PATH do shell
# interativo, então ~/.local/bin não está lá. O binário é resolvido por
# caminho absoluto, com o PATH como segunda opção.
#
# O núcleo (`gastos status --json`) não sabe o que é uma waybar — devolve só
# números e um `estado` semântico. É este script que traduz isso pro glifo
# Nerd Font, pro markup Pango do tooltip e pra classe CSS que o instalador
# escreveu. Se amanhã existir um adaptador para outra barra ou para a
# bandeja do sistema, ele faz a própria tradução a partir do mesmo
# `status --json` — sem tocar no núcleo.
#
# Falha silenciosa com um texto neutro — um erro aqui não pode derrubar a barra.
set -uo pipefail

GASTOS_BIN="${GASTOS_BIN:-$HOME/.local/bin/pitagoras}"
[ -x "$GASTOS_BIN" ] || GASTOS_BIN="$(command -v pitagoras 2>/dev/null || true)"

if [ -n "$GASTOS_BIN" ] && [ -x "$GASTOS_BIN" ]; then
    saida=$("$GASTOS_BIN" status --json 2>/dev/null) || saida=''
else
    saida=''
fi

if [ -z "$saida" ]; then
    printf '{"text":"—","tooltip":"pitagoras indisponível","class":"vazio"}\n'
    exit 0
fi

printf '%s' "$saida" | python3 -c "
import json, sys

def fmt(cents, simbolo=True):
    sinal = '-' if cents < 0 else ''
    inteiro, resto = divmod(abs(cents), 100)
    milhar = f'{inteiro:,}'.replace(',', '.')
    corpo = f'{sinal}{milhar},{resto:02d}'
    return f'R\$ {corpo}' if simbolo else corpo

try:
    st = json.load(sys.stdin)
except Exception:
    print('{\"text\":\"—\",\"tooltip\":\"pitagoras indisponível\",\"class\":\"vazio\"}')
    sys.exit(0)

# gastos sem categoria esperando decisão: um '?n' na pílula (não revela valor,
# então aparece também com o saldo oculto)
pend = st.get('pendentes') or 0
marca_pend = f' ?{pend}' if pend else ''
linha_pend = (f\"{pend} sem categoria · no painel, botão bancos\" if pend else '')

if st.get('oculto'):
    print(json.dumps({
        'text': '••••' + marca_pend,
        'tooltip': 'saldo oculto · clique no olho para mostrar' + ('\\n' + linha_pend if pend else ''),
        'class': 'oculto',
    }, ensure_ascii=False))
    sys.exit(0)

if st['estado'] == 'vazio':
    print(json.dumps({'text': '—', 'tooltip': 'nenhum mês cadastrado',
                      'class': 'vazio'}, ensure_ascii=False))
    sys.exit(0)

marcas = {'good': '·', 'warn': '!', 'crit': '✕'}
ini = st['inicio'][8:10] + '/' + st['inicio'][5:7]
fim = st['fim'][8:10] + '/' + st['fim'][5:7]

linhas = [
    f\"<b>{st['rotulo']}</b>  {ini} → {fim}\",
    f\"{fmt(st['total_cents'])} de {fmt(st['recebimento_cents'])}  ({st['pct']:.0f}%)\",
    '',
]
for r in st['categorias']:
    marca = marcas[r['estado']]
    linhas.append(f\"{marca} {r['nome']:<13} {fmt(r['gasto_cents']):>11}\"
                  f\" / {fmt(r['orcado_cents']):>10}  {r['pct_do_orcamento']:>5.0f}%\")
linhas.append('')
restam = st['restam_dias']
linhas.append(f\"{st['n']} lançamentos · \"
              + (f'fecha em {restam}d' if restam > 0 else
                 'fecha hoje' if restam == 0 else 'mês encerrado'))
if st['estouradas']:
    linhas.append('estourou: ' + ', '.join(st['estouradas']))
pj = st.get('projecao')
if pj and pj.get('base') != 'encerrado':
    de_onde = 'no ritmo de costume' if pj['base'] == 'historico' else 'no ritmo deste mês'
    linhas.append(f\"{de_onde}, fecha em {fmt(pj['total_cents'])} ({pj['pct']:.0f}%)\")
if st.get('vao_estourar'):
    linhas.append('vai estourar: ' + ', '.join(st['vao_estourar']))
if pend:
    linhas.append(linha_pend)
linhas.append('')
linhas.append('clique: painel · direito: lançar · meio: atualizar')

print(json.dumps({
    'text': f\"{fmt(st['total_cents'], simbolo=False)}{marca_pend}\",
    'tooltip': '\n'.join(linhas),
    'class': st['estado'],
    'percentage': min(100, round(st['pct'])),
}, ensure_ascii=False))
"
