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
| `~/.config/waybar/gastos-painel.sh` | sobe o servidor e abre o cliente nativo (cópia do mesmo script que o núcleo usa) |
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

O tooltip também traz a projeção do fechamento ("no ritmo de costume, fecha
em...") e as categorias que vão estourar nesse ritmo. A cor da pílula não
muda por causa dela: a classe continua sendo só o que já aconteceu.

Quando a sincronização com os bancos deixa gastos sem categoria, a pílula
ganha um `?n` (por exemplo `553,09 ?3`, ou `•••• ?3` com o saldo oculto, já
que a contagem não revela valor). Some quando eles são decididos, pelo botão
bancos do painel ou por `pitagoras sincronizar` no terminal.

Essas linhas novas vêm de `integrations/waybar/gastos-waybar.sh`, que o
instalador **copia** para `~/.config/waybar/`: depois de atualizar o
repositório, rode `./integrations/waybar/instalar.sh` de novo para a barra
pegar a versão nova.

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
notifica quando o servidor não sobe ou o cliente não está instalado, em vez de
morrer calado.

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

## Aura no Hyprland (`integrations/hyprland/instalar.sh`)

A borda da janela ativa muda de cor conforme o estado do mês: âmbar em `warn`,
vermelha em `crit`. Em `good`, `vazio` ou saldo oculto, volta à borda do tema.
É o primeiro passo da proposta "Pitágoras Presença".

| Caminho | O quê |
|---|---|
| `~/.config/hypr/scripts/gastos-aura.sh` | lê `pitagoras status --json` e aplica a cor |
| `~/.config/systemd/user/pitagoras-aura.{service,timer}` | roda a cada 5 min |
| `~/.local/share/gastos/aura` | último estado aplicado |
| `~/.local/share/gastos/aura-borda-original` | borda do tema, guardada enquanto a aura está ativa |

A troca usa `hyprctl eval` (Lua), porque o Hyprland 0.56 com config Lua recusa
`hyprctl keyword`. A mudança vale até o próximo reload, e o timer reaplica.
O lançamento rápido (`gastos-add.sh`) também dispara a aura na hora.
Cores ajustáveis por `GASTOS_AURA_WARN` e `GASTOS_AURA_CRIT`.

Desfazer: `systemctl --user disable --now pitagoras-aura.timer`, apagar os
arquivos acima e `hyprctl reload`.

## Avisos grandes no Quickshell (`integrations/quickshell/instalar.sh`)

Passo 2 da proposta "Pitágoras Presença". Uma config própria do Quickshell
(`qs -c pitagoras`), separada das outras em `~/.config/quickshell/`.

| Nível | Quando | O que aparece |
|---|---|---|
| 1 | 75% do orçamento, ou uma categoria estourada | toast no canto por 8 s |
| 2 | 90% | toast com texto mais firme |
| 3 | 100% | overlay que escurece a tela, com Ver painel / Lançar gasto / Adiar 1h (Esc fecha) |

Cada nível aparece uma vez por fatura, e o overlay uma vez por dia (o histórico
fica em `~/.local/share/gastos/avisos.json`). "Adiar 1h" esquece o aviso do dia
e checa de novo depois de uma hora. Com o saldo oculto nada aparece.

Consulta `pitagoras status --json` a cada minuto, e o `gastos-add.sh` força a
checagem logo após cada lançamento. O instalador registra `qs -c pitagoras` no
autostart (`Startup_Apps.lua` e `.conf`, com backup).

Teste sem dados reais:

```
qs -c pitagoras ipc call pitagoras simular warn75   # warn90 | crit | fechar
qs -c pitagoras ipc call pitagoras verificar        # checagem imediata
```

Desfazer: apagar `~/.config/quickshell/pitagoras`, remover a linha
`qs -c pitagoras` dos dois `Startup_Apps` e `qs -c pitagoras kill`.

## HUD, fechamento e scratchpad (passo 3)

**HUD no fundo de tela** (Quickshell, camada Background): anel do orçamento e
as 3 categorias mais perto do limite, no canto superior esquerdo. Fica atrás de
qualquer janela, não pega clique nem foco, e some com o saldo oculto.
`qs -c pitagoras ipc call pitagoras hud` liga e desliga.

**Tela de fechamento**: no dia de fechar a fatura (e enquanto o mês ainda for o
atual), uma vez por fatura, abre um resumo com total, comparação com o mês
anterior e as 5 maiores categorias. "Abrir Dez-26" roda `pitagoras mes novo`,
que já lança assinaturas e parcelas do mês seguinte. "Depois" e Esc só fecham;
`qs -c pitagoras ipc call pitagoras fechamento` reabre.

**Scratchpad "grana"** (`~/.config/hypr/scripts/gastos-grana.sh`, **Super+Shift+X**):
mostra e esconde o painel num special workspace, flutuante e centralizado, por
cima do que estiver aberto. Se o painel não estiver aberto, abre e já manda para
lá. O atalho foi acrescentado em `Keybinds.lua` e `Keybinds.conf` (com backup).

Teste: `qs -c pitagoras ipc call pitagoras simular fechamento`.

## Balança na Waybar (`image#gastos-balanca`)

Substitui o indicador de glifo fixo. É uma balança desenhada na hora
(`gastos-balanca.sh`, via `rsvg-convert`), com inclinação contínua: ângulo =
(pct - 100) x 0,30, limitado a ±25 graus. O prato esquerdo leva os gastos (na
cor do estado) e o direito o que entra. Gastou menos do que entra, o lado do
gasto sobe; gastou mais, desce. Os PNGs ficam em `~/.cache/pitagoras/balanca`,
um por grau e estado.

Só aparece tendendo para algum lado: abaixo de 0,5 grau (cerca de 98% a 102% do
recebimento) o módulo some, ajustável por `GASTOS_BALANCA_MIN`. Também some com
o saldo oculto, porque ângulo e cor entregariam o estado. O HUD do Quickshell usa
a mesma regra e o mesmo ângulo. Clique abre o scratchpad "grana" (ou o painel);
clique direito é o lançamento rápido. Cada prato leva um bloco: verde enquanto o gasto está abaixo do que entra, vermelho depois (o do gasto cresce com o valor). Não há pulso em `crit`: módulo `image` não
aceita classe dinâmica.

O `@keyframes` do GTK 3 não aceita lista de porcentagens (`0%, 100% {}`):
derrubou a Waybar inteira no primeiro teste. Use um bloco por passo.

## Importar prints do extrato (painel)

Botão **📷 prints** no cabeçalho do painel: escolha um ou vários prints do
extrato do app do banco (tema escuro, lista de transações). Cada print passa por
ImageMagick e tesseract, os prints em sequência são juntados (a sobreposição entre
um e o seguinte é descartada) e o painel mostra uma tabela para revisar. Você
preenche a categoria de cada gasto marcado e confirma; nada é lançado antes disso.

- Só saídas vêm marcadas. Entradas e aplicações ficam escondidas ("só gastos").
- "já lançado?" avisa quando o banco já tem um lançamento com a mesma data e valor.
  Linhas assim vêm desmarcadas. Se você marcar uma e confirmar, abre uma caixa:
  **substituir** (atualiza nome, categoria e valor do lançamento que já existe),
  **lançar duplicado** (cria outro igual) ou cancelar. A escolha vale para todas as
  linhas em conflito daquele envio, e nada é gravado antes de você escolher.
- Data tracejada: o dia ficou fora do print e foi deduzido do print anterior.
- Nome, data e valor são editáveis, porque o OCR erra. Ordem dos prints: pelo nome do arquivo.
- Precisa de `tesseract` e `imagemagick` instalados; o resto do painel não depende deles.
- Os lançamentos entram com `origem = 'print'`.
