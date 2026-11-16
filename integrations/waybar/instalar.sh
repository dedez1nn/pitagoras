#!/usr/bin/env bash
# Integração opcional: módulo na waybar, lançamento rápido via rofi, atalho
# no Hyprland. Específico deste ambiente — Waybar + Hyprland — e não faz
# sentido em outro. Rode scripts/instalar.sh primeiro; ele instala o
# comando `pitagoras` em si, que esta integração só chama por baixo.
#
# Idempotente — rodar de novo não duplica nada. Todo arquivo de config tocado
# ganha um backup com timestamp antes da primeira alteração.
set -euo pipefail

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NUCLEO="$(cd "$AQUI/../.." && pwd)"
WAYBAR="$HOME/.config/waybar"
HYPR="$HOME/.config/hypr/configs"
CARIMBO="$(date +%Y%m%d-%H%M%S)"
SINAL=6
# Super+G e Super+Shift+G já estavam ocupados no tema (toggle group / game
# mode). X estava livre. Troque aqui se preferir outra tecla.
TECLA="${GASTOS_TECLA:-X}"
# Como o painel se comporta na tela: "tiled" entra no layout do Hyprland como
# qualquer outra janela; "flutuante" abre centrado por cima, estilo widget.
JANELA="${GASTOS_JANELA:-tiled}"

info() { printf '  %s\n' "$*"; }

if [ ! -x "$HOME/.local/bin/pitagoras" ] && ! command -v pitagoras >/dev/null 2>&1; then
    echo "aviso: comando \`pitagoras\` não encontrado — rode scripts/instalar.sh antes desta integração." >&2
fi

if [ ! -d "$WAYBAR" ]; then
    echo "~/.config/waybar não existe — esta integração é para quem já usa Waybar." >&2
    exit 1
fi

# Um arquivo pode passar por mais de uma seção nesta instalação (ex.: o
# style.css ganha o bloco de cores e depois o do botão-olho); backup() só
# copia na primeira vez, senão a segunda chamada sobrescreveria o backup
# pristino com um estado já parcialmente editado.
declare -A JA_BACKUP
backup() {
    local alvo; alvo="$(readlink -f "$1")"
    [ -n "${JA_BACKUP[$alvo]:-}" ] && return
    cp -p "$alvo" "$alvo.bak-$CARIMBO"
    JA_BACKUP[$alvo]=1
    info "backup: $(basename "$alvo").bak-$CARIMBO"
}

echo "instalando a integração Waybar a partir de $AQUI"

# ------------------------------------------------ scripts da waybar
# gastos-painel.sh vem do núcleo (scripts/) — não tem nada específico de
# Waybar, é o mesmo lançador que o gastos.desktop usa em qualquer ambiente
# Linux. Os outros três são específicos desta integração.
for s in gastos-waybar.sh gastos-add.sh gastos-olho.sh; do
    install -m 755 "$AQUI/$s" "$WAYBAR/$s"
done
install -m 755 "$NUCLEO/scripts/gastos-painel.sh" "$WAYBAR/gastos-painel.sh"
info "scripts: $WAYBAR/gastos-*.sh"

install -m 644 "$AQUI/gastos-olho.png" "$WAYBAR/gastos-olho.png"
info "ícone: $WAYBAR/gastos-olho.png"

# --------------------------------------------- módulo em UserModules
# custom/gastos-olho era a versão antiga (ícone de olho, módulo custom em
# JSON); virou image#gastos-olho (ícone do Pitágoras, módulo image em texto
# puro). O grep abaixo pega tanto quem nunca instalou quanto quem só tem a
# versão antiga por aí — os dois casos disparam o patch.
NECESSITA=0
grep -q '"custom/gastos-olho"' "$WAYBAR/UserModules" && NECESSITA=1
grep -q '"custom/gastos"' "$WAYBAR/UserModules" || NECESSITA=1
grep -q '"image#gastos-olho"' "$WAYBAR/UserModules" || NECESSITA=1
if [ "$NECESSITA" -eq 0 ]; then
    info "módulos custom/gastos e image#gastos-olho: já presentes"
else
    backup "$WAYBAR/UserModules"
    python3 - "$WAYBAR/UserModules" "$SINAL" <<'PY'
import re, sys
caminho, sinal = sys.argv[1], sys.argv[2]
texto = open(caminho, encoding="utf-8").read()

# Migração: tira o bloco do botão-olho antigo, se ainda estiver por aí.
texto = re.sub(r'\n?"custom/gastos-olho":\s*\{[^{}]*\},?\n?', '\n', texto)

tem_gastos = '"custom/gastos"' in texto
tem_olho = '"image#gastos-olho"' in texto

bloco = ""
if not tem_gastos:
    bloco += f'''
"custom/gastos": {{
    "exec": "$HOME/.config/waybar/gastos-waybar.sh",
    "return-type": "json",
    "interval": 300,
    "signal": {sinal},
    "exec-on-event": true,
    "tooltip": true,
    "on-click": "$HOME/.config/waybar/gastos-painel.sh",
    "on-click-right": "$HOME/.config/waybar/gastos-add.sh",
    "on-click-middle": "pkill -RTMIN+{sinal} waybar"
}},
'''
if not tem_olho:
    # Botão junto do ícone: alterna o borrão cinza do saldo. Mesmo sinal do
    # custom/gastos para os dois se redesenharem juntos após o clique.
    bloco += f'''
"image#gastos-olho": {{
    "exec": "$HOME/.config/waybar/gastos-olho.sh",
    "size": 18,
    "interval": 300,
    "signal": {sinal},
    "tooltip": true,
    "on-click": "$HOME/.config/waybar/gastos-olho.sh --toggle"
}},
'''
if bloco:
    i = texto.index("{")
    texto = texto[:i+1] + bloco + texto[i+1:]
open(caminho, "w", encoding="utf-8").write(texto)
PY
    info "módulos custom/gastos e image#gastos-olho: configurados"
fi

# --------------------------------------------- posição na barra
CONFIG="$(readlink -f "$WAYBAR/config")"
NECESSITA=0
grep -q '"custom/gastos-olho"' "$CONFIG" && NECESSITA=1
grep -q '"custom/gastos"' "$CONFIG" || NECESSITA=1
grep -q '"image#gastos-olho"' "$CONFIG" || NECESSITA=1
if [ "$NECESSITA" -eq 0 ]; then
    info "posição na barra: já configurada"
else
    backup "$WAYBAR/config"
    python3 - "$CONFIG" <<'PY'
import re, sys
caminho = sys.argv[1]
texto = open(caminho, encoding="utf-8").read()

# Migração: tira a entrada do botão-olho antigo, se ainda estiver por aí.
texto = re.sub(r'[ \t]*"custom/gastos-olho",\n?', '', texto)

if '"image#gastos-olho"' not in texto:
    if '"custom/gastos",' in texto:
        # custom/gastos já está na barra: o botão entra logo depois dele,
        # para ficar visualmente junto do ícone/saldo que ele controla.
        alvo = '"custom/gastos",'
        i = texto.index(alvo) + len(alvo)
        texto = texto[:i] + '\n    "image#gastos-olho",' + texto[i:]
    else:
        # Instalação nova: os dois entram juntos no começo da modules-right,
        # à esquerda do custom/updates.
        m = re.search(r'("modules-right"\s*:\s*\[)', texto)
        if not m:
            sys.exit("modules-right não encontrado")
        i = m.end()
        texto = texto[:i] + '\n    "custom/gastos",\n    "image#gastos-olho",' + texto[i:]

open(caminho, "w", encoding="utf-8").write(texto)
PY
    info "posição na barra: image#gastos-olho ao lado de custom/gastos"
fi

# --------------------------------------------- estilo
ESTILO="$(readlink -f "$WAYBAR/style.css")"
if grep -q '#custom-gastos {' "$ESTILO"; then
    info "estilo: cores de estado já presentes"
else
    backup "$ESTILO"
    cat >> "$ESTILO" <<'CSS'

/* ---- GASTOS (mês da fatura) ---- */

#custom-gastos {
    padding: 0 8px;
    font-weight: 500;
    transition: all 0.20s ease;
}

#custom-gastos.good {
    color: rgba(120, 255, 180, 0.95);
}

#custom-gastos.warn {
    color: rgba(255, 190, 110, 0.95);
}

#custom-gastos.crit {
    color: rgba(255, 100, 100, 0.95);
}

#custom-gastos.vazio {
    color: rgba(255, 255, 255, 0.45);
}
CSS
    info "estilo: cores de estado adicionadas"
fi

# --------------------------------------------- estilo: saldo oculto e botão
# #custom-gastos-olho era o botão antigo (ícone de olho, módulo custom); o
# image#gastos-olho não aceita classe dinâmica (só #gastos-olho e .empty,
# fixos), então essas regras somem na migração e o #custom-gastos.oculto —
# o borrão do próprio saldo, que continua valendo — fica de fora da faxina.
NECESSITA=0
grep -q '#custom-gastos-olho' "$ESTILO" && NECESSITA=1
grep -q '#custom-gastos\.oculto' "$ESTILO" || NECESSITA=1
grep -q '#gastos-olho' "$ESTILO" || NECESSITA=1
if [ "$NECESSITA" -eq 0 ]; then
    info "estilo: saldo oculto e botão já configurados"
else
    backup "$ESTILO"
    python3 - "$ESTILO" <<'PY'
import re, sys
caminho = sys.argv[1]
texto = open(caminho, encoding="utf-8").read()

texto = re.sub(r'\n?#custom-gastos-olho(?::hover|\.oculto)?\s*\{[^{}]*\}\n?', '\n', texto)

pecas = []
if '#custom-gastos.oculto' not in texto:
    pecas.append('''
/* Sem cor + sombra desfocada: o GTK não tem filter:blur em texto, mas
   text-shadow some com o número e deixa só um borrão cinza no lugar. */
#custom-gastos.oculto {
    color: transparent;
    text-shadow: 0 0 8px rgba(190, 190, 200, 0.85);
}
''')
if '#gastos-olho' not in texto:
    pecas.append('''
#gastos-olho {
    padding: 0 8px 0 0;
    opacity: 0.80;
    transition: opacity 0.20s ease;
}

#gastos-olho:hover {
    opacity: 1;
}
''')

if pecas:
    tem_cabecalho = 'GASTOS: saldo oculto' in texto or 'GASTOS: botão-olho' in texto
    cabecalho = '' if tem_cabecalho else '\n/* ---- GASTOS: saldo oculto e botão ---- */\n'
    texto = texto.rstrip('\n') + '\n' + cabecalho + ''.join(pecas)

open(caminho, 'w', encoding='utf-8').write(texto)
PY
    info "estilo: saldo oculto e botão configurados"
fi

# --------------------------------------------- atalho do Hyprland
KEYS="$HYPR/Keybinds.conf"
if grep -q 'gastos-add.sh' "$KEYS"; then
    info "atalho Super+$TECLA: já presente"
elif grep -qiE "^[[:space:]]*bind[a-z]*[[:space:]]*=[^,]*,[[:space:]]*$TECLA[[:space:]]*," "$KEYS"; then
    info "atalho Super+$TECLA: JÁ OCUPADO — rode com GASTOS_TECLA=<tecla> para escolher outra"
else
    backup "$KEYS"
    cat >> "$KEYS" <<HYPR

# lançamento rápido de gasto (rofi)
bindd = \$mainMod, $TECLA, lançar gasto, exec, \$HOME/.config/waybar/gastos-add.sh
HYPR
    info "atalho: Super+$TECLA → lançamento rápido"
fi

# --------------------------------------------- janela do painel
REGRAS="$HYPR/WindowRules.conf"
if grep -q 'Gastos-Painel' "$REGRAS"; then
    info "regra de janela: já presente (edite $REGRAS para mudar)"
else
    if [ "$JANELA" = "tiled" ]; then
        info "regra de janela: nenhuma — o painel entra no tiling (padrão)"
    else
        backup "$REGRAS"
        # Chromium/Brave no Wayland ignoram o --class no modo --app e derivam o
        # app_id do host da URL. Casar por título também não resolve: a regra é
        # avaliada quando a janela abre, antes de a página definir o <title>.
        # Por isso as duas classes.
        cat >> "$REGRAS" <<'HYPR'

# painel de gastos: janela flutuante, centrada
windowrule {
    name = Gastos-Painel
    match:class = ^(gastos-painel)$
    float = on
    center = on
    size = (monitor_w*0.72) (monitor_h*0.82)
}
windowrule {
    name = Gastos-Painel-Chromium
    match:class = ^(brave|chromium|google-chrome)-127\.0\.0\.1.*$
    float = on
    center = on
    size = (monitor_w*0.72) (monitor_h*0.82)
}
HYPR
        info "regra de janela: painel flutuante e centrado"
    fi
fi

# ------------------------------------ balança (inclina em qualquer grau)
# image#gastos-balanca: balança desenhada na hora, inclinada de forma contínua
# conforme o gasto, e que some quando está equilibrada ou com o saldo oculto.
# Substitui o antigo custom/gastos-indicador (glifo fixo), removido abaixo.
install -m 755 "$AQUI/gastos-balanca.sh" "$WAYBAR/gastos-balanca.sh"
rm -f "$WAYBAR/gastos-indicador.sh"
rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/pitagoras/balanca"   # PNGs antigos (o desenho mudou)

CONFIG_B="$(readlink -f "$WAYBAR/config")"
ESTILO_B="$(readlink -f "$WAYBAR/style.css")"
if grep -q 'gastos-indicador' "$WAYBAR/UserModules" "$CONFIG_B" "$ESTILO_B" 2>/dev/null; then
    backup "$WAYBAR/UserModules"; backup "$CONFIG_B"; backup "$ESTILO_B"
    python3 - "$WAYBAR/UserModules" "$CONFIG_B" "$ESTILO_B" <<'PY'
import re, sys
um, cfg, css = sys.argv[1:4]
t = open(um, encoding="utf-8").read()
t = re.sub(r'"custom/gastos-indicador":\s*\{[^{}]*\},?\s*\n', '', t)
open(um, "w", encoding="utf-8").write(t)
t = open(cfg, encoding="utf-8").read()
t = re.sub(r'[ \t]*"custom/gastos-indicador",\n?', '', t)
open(cfg, "w", encoding="utf-8").write(t)
t = open(css, encoding="utf-8").read()
t = re.sub(r'\n?/\* ---- GASTOS: indicador \(só ícone\) ---- \*/.*?@keyframes gastos-pulso \{.*?\n\}\n', '\n', t, flags=re.S)
open(css, "w", encoding="utf-8").write(t)
PY
    info "removido: custom/gastos-indicador (glifo fixo)"
fi
if ! grep -q '"image#gastos-balanca"' "$WAYBAR/UserModules"; then
    backup "$WAYBAR/UserModules"
    python3 - "$WAYBAR/UserModules" "$SINAL" <<'PY'
import sys
p, sinal = sys.argv[1], sys.argv[2]
t = open(p, encoding="utf-8").read()
bloco = f"""\"image#gastos-balanca\": {{
    "exec": "$HOME/.config/waybar/gastos-balanca.sh",
    "size": 36,
    "interval": 300,
    "signal": {sinal},
    "exec-on-event": true,
    "tooltip": true,
    "on-click": "$HOME/.config/hypr/scripts/gastos-grana.sh || $HOME/.config/waybar/gastos-painel.sh",
    "on-click-right": "$HOME/.config/waybar/gastos-add.sh"
}},

"""
i = t.index('"custom/gastos": {')
open(p, "w", encoding="utf-8").write(t[:i] + bloco + t[i:])
PY
    info "módulo image#gastos-balanca: configurado"
fi
if ! grep -q '"image#gastos-balanca"' "$CONFIG_B"; then
    backup "$CONFIG_B"
    python3 - "$CONFIG_B" <<'PY'
import sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
i = t.index('"custom/gastos",')
open(p, "w", encoding="utf-8").write(t[:i] + '"image#gastos-balanca",\n    ' + t[i:])
PY
    info "posição na barra: ao lado de custom/gastos"
fi
if ! grep -q '#gastos-balanca' "$ESTILO_B"; then
    backup "$ESTILO_B"
    cat >> "$ESTILO_B" <<'CSS'

/* ---- GASTOS: balança ---- */
#gastos-balanca {
    padding: 0 6px;
}
CSS
    info "estilo: #gastos-balanca"
fi

echo
echo "pronto. recarregue a barra com:  pkill -SIGUSR2 waybar"
echo "e o Hyprland com:                hyprctl reload"
