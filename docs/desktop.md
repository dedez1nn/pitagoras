# Integração com o desktop

O que os instaladores alteram fora do repositório, e como desfazer. Dividido
em dois: `scripts/instalar.sh` é o núcleo, universal em qualquer Linux;
`integrations/waybar/instalar.sh` é a integração opcional com Waybar e
Hyprland, e é o assunto principal deste documento — o equivalente Windows
está em [instalar.ps1](../scripts/instalar.ps1) (ainda não testado).

## Núcleo (`scripts/instalar.sh`)

| Caminho | O quê |
|---|---|
| `~/.local/bin/pitagoras` | wrapper que aponta para este repositório |
| `~/.local/share/applications/pitagoras.desktop` | entrada "Pitágoras" no menu de aplicativos (qualquer ambiente gráfico Linux) |
| `~/.local/share/gastos/gastos.db` | o banco |
| `~/.local/share/gastos/oculto` | flag: existe ⇒ saldo oculto na barra/CLI |

## Integração Waybar (`integrations/waybar/instalar.sh`)

### Arquivos criados

| Caminho | O quê |
|---|---|
| `~/.config/waybar/gastos-waybar.sh` | módulo da barra |
| `~/.config/waybar/gastos-add.sh` | lançamento rápido via rofi |
| `~/.config/waybar/gastos-painel.sh` | sobe o servidor e abre o painel (cópia do mesmo script que o núcleo usa) |
| `~/.config/waybar/gastos-olho.sh` | botão que oculta/mostra o saldo na barra |
| `~/.config/waybar/gastos-olho.png` | ícone desse botão (glifo de olho, não o do Pitágoras) |

### Arquivos alterados

Todos ganham backup com timestamp antes da primeira alteração
(`<arquivo>.bak-AAAAMMDD-HHMMSS`).

| Arquivo | Alteração |
|---|---|
| `~/.config/waybar/UserModules` | blocos `"custom/gastos"` e `"image#gastos-olho"` |
| `~/.config/waybar/configs/[TOP] Andre Liquid Glass` | `"custom/gastos"` e `"image#gastos-olho"` lado a lado na `modules-right` |
| `~/.config/waybar/style/[Extra] Liquid Glass.css` | `#custom-gastos` com as classes de estado, `#custom-gastos.oculto` (borrão) e `#gastos-olho` |
| `~/.config/hypr/configs/Keybinds.conf` | `bindd = $mainMod, X, lançar gasto, …` |

Este instalador é idempotente: rodar de novo não duplica nada. Ele checa
antes se `pitagoras` já está instalado (roda `scripts/instalar.sh` primeiro) e
avisa, sem travar, se `~/.config/waybar` não existir.

`integrations/waybar/validar-waybar.py` confere que `config` e `UserModules`
continuam parseáveis depois das edições (a waybar aceita JSONC, que o `json`
da stdlib recusa, então o validador tira comentários e vírgulas finais antes
de parsear).

## O módulo da barra

```
exec           gastos-waybar.sh        interval  300s
signal         RTMIN+6                 tooltip   detalhe por categoria
on-click       abre o painel           classe    good / warn / crit / vazio
on-click-right lançamento rápido
on-click-middle força atualização
```

O script do rofi dispara `pkill -RTMIN+6 waybar` depois de lançar, então a
pílula atualiza na hora em vez de esperar os 5 minutos.

A cor vem da classe, e as classes usam as mesmas cores dos outros módulos do
tema. Uma categoria estourada deixa a pílula em âmbar **mesmo com o total
dentro do orçamento** — é justamente o caso que a planilha escondia.

## O botão que oculta o saldo

Um segundo módulo, `image#gastos-olho`, fica colado ao `custom/gastos` e
alterna a visibilidade do saldo. É um módulo `image` (não `custom`): mostra
de verdade o arquivo `gastos-olho.png` (glifo de olho, nf-md-eye) em vez de
uma fonte renderizada ao vivo, e por isso o contrato do `exec` também é
diferente: texto puro, duas linhas (`$caminho_do_ícone\n$tooltip`), não o
JSON que `custom/gastos` devolve. Não é o ícone do Pitágoras porque
`custom/gastos` também passou a usar esse ícone depois, e os dois lado a
lado ficariam com a mesma figura repetida:

```
exec      gastos-olho.sh              on-click  gastos-olho.sh --toggle
size      18px                        tooltip   mostrar saldo / ocultar saldo
```

O clique chama `pitagoras oculto --toggle`, que cria ou apaga
`~/.local/share/gastos/oculto` (via `DATA_DIR`, então respeita
`XDG_DATA_HOME` como o resto do banco), e então sinaliza a barra (`RTMIN+6`,
o mesmo sinal do módulo principal) para redesenhar os dois na hora. Com o
flag presente, `pitagoras status --json` devolve `"estado": "oculto"` e
`gastos-waybar.sh` traduz isso para `"text": "••••"` e `"class": "oculto"`.
A classe sobrepõe good/warn/crit de propósito, senão a cor do estado ainda
entregaria "deu ruim" com o número escondido.

O GTK (waybar) não tem `filter: blur()` para texto, então o borrão cinza é
feito com `color: transparent` + `text-shadow` desfocado em
`#custom-gastos.oculto` — o número some e sobra só uma mancha cinza no lugar.
Essa regra é do pill (`custom/gastos`), não do botão: o módulo `image` só
aceita as classes fixas `#gastos-olho` e `#gastos-olho.empty` (sem "oculto"
dinâmico), então o ícone do Pitágoras fica sempre igual — quem muda é só o
tooltip.

**Existiu uma versão anterior** desse botão como módulo `custom/gastos-olho`
(glifo de olho 󰈈/󰈉 em vez do ícone). `integrations/waybar/instalar.sh`
detecta esses resquícios (bloco no `UserModules`, entrada no
`modules-right`, regras `#custom-gastos-olho*` no CSS) e migra sozinho na
próxima vez que rodar — não precisa desinstalar a mão.

## Três armadilhas encontradas

**A waybar não herda o PATH do shell.** Ela sobe junto com a sessão, sem
`~/.local/bin` no PATH, então a primeira versão dos scripts mostrava `󰄨 —` na
barra. Todos os scripts resolvem o binário por caminho absoluto
(`$HOME/.local/bin/pitagoras`), caindo para o PATH como segunda opção.

**O Chromium ignora o `--class` no modo `--app`.** Sob Wayland ele deriva o
`app_id` do host da URL — a janela nasce como `brave-127.0.0.1__-Default`.
Casar por título também não resolve: a `windowrule` é avaliada quando a janela
abre, antes de a página definir o `<title>`. Só relevante se você usar
`GASTOS_JANELA=flutuante`.

**Um clique que não faz nada é o pior retorno possível.** A primeira versão
punha o lançamento rápido no clique esquerdo e o painel no direito — mas o
lançamento já tinha atalho de teclado, e clicar num ícone de dashboard deve
abrir o dashboard. Hoje o esquerdo abre o painel. O `gastos-painel.sh` também
notifica quando o servidor não sobe ou o navegador falha, em vez de morrer
calado.

**`Super+G` e `Super+Shift+G` já estavam ocupados** no tema (toggle group e
game mode). O atalho instalado é `Super+X`; para escolher outro,
`GASTOS_TECLA=V ./integrations/waybar/instalar.sh`.

## Opções do instalador

Do `integrations/waybar/instalar.sh`:

| Variável | Padrão | Efeito |
|---|---|---|
| `GASTOS_TECLA` | `X` | tecla do atalho, combinada com `$mainMod` |
| `GASTOS_JANELA` | `tiled` | `flutuante` instala a `windowrule` de janela centrada |

Do lado dos scripts (independem de qual instalador os colocou no lugar):

| Variável | Padrão | Efeito |
|---|---|---|
| `GASTOS_DB` | `~/.local/share/gastos/gastos.db` | caminho do banco |
| `GASTOS_PORTA` | `8777` | porta do painel |
| `GASTOS_BIN` | `~/.local/bin/pitagoras` | binário usado pelos scripts |
| `GASTOS_SINAL_WAYBAR` | `6` | sinal RTMIN de atualização |

## Como reverter

Waybar/Hyprland (o que `integrations/waybar/instalar.sh` alterou):

```bash
# 1. restaurar os configs (use o timestamp do backup que interessa)
cd ~/.config/waybar
cp "UserModules.bak-AAAAMMDD-HHMMSS" UserModules
cp "configs/[TOP] Andre Liquid Glass.bak-AAAAMMDD-HHMMSS" "configs/[TOP] Andre Liquid Glass"
cp "style/[Extra] Liquid Glass.css.bak-AAAAMMDD-HHMMSS" "style/[Extra] Liquid Glass.css"
cp ~/.config/hypr/configs/Keybinds.conf.bak-AAAAMMDD-HHMMSS ~/.config/hypr/configs/Keybinds.conf

# 2. remover o que foi instalado
rm -f ~/.config/waybar/gastos-*.sh ~/.config/waybar/gastos-pitagoras.png

# 3. recarregar
pkill -SIGUSR2 waybar && hyprctl reload
```

Núcleo (o que `scripts/instalar.sh` alterou — só faz sentido se você também
não quiser mais o comando/menu, não é preciso pra desfazer só a parte da
Waybar):

```bash
rm -f ~/.local/bin/pitagoras ~/.local/share/applications/pitagoras.desktop \
      ~/.local/share/gastos/oculto
update-desktop-database ~/.local/share/applications 2>/dev/null || true
```

O banco em `~/.local/share/gastos/` sobrevive à remoção. Para levar os dados
embora antes, `pitagoras exportar planilha-nova.ods`.

## Observação sobre o tema

`~/.config/waybar/ModulesWorkspaces` não é JSON válido — traz vários objetos
concatenados como catálogo de estilos de workspace do JaKooLit. Isso **já era
assim** antes desta instalação; nada aqui mexeu no arquivo. Fica registrado
porque, se a waybar reclamar dele algum dia, a causa não é o módulo de gastos.
Por isso o validador confere só `config` e `UserModules`, que são os arquivos
que o instalador realmente altera.
