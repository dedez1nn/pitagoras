# Integração com o desktop

O que `scripts/instalar.sh` altera fora do repositório, e como desfazer.

## Arquivos criados

| Caminho | O quê |
|---|---|
| `~/.local/bin/gastos` | wrapper que aponta para este repositório |
| `~/.config/waybar/gastos-waybar.sh` | módulo da barra |
| `~/.config/waybar/gastos-add.sh` | lançamento rápido via rofi |
| `~/.config/waybar/gastos-painel.sh` | sobe o servidor e abre o painel |
| `~/.local/share/gastos/gastos.db` | o banco |

## Arquivos alterados

Todos ganham backup com timestamp antes da primeira alteração
(`<arquivo>.bak-AAAAMMDD-HHMMSS`).

| Arquivo | Alteração |
|---|---|
| `~/.config/waybar/UserModules` | bloco `"custom/gastos"` |
| `~/.config/waybar/configs/[TOP] Andre Liquid Glass` | `"custom/gastos"` no início da `modules-right` |
| `~/.config/waybar/style/[Extra] Liquid Glass.css` | `#custom-gastos` e as classes de estado |
| `~/.config/hypr/configs/Keybinds.conf` | `bindd = $mainMod, X, lançar gasto, …` |

O instalador é idempotente: rodar de novo não duplica nada.

`scripts/validar-waybar.py` confere que `config` e `UserModules` continuam
parseáveis depois das edições (a waybar aceita JSONC, que o `json` da stdlib
recusa, então o validador tira comentários e vírgulas finais antes de parsear).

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

## Três armadilhas encontradas

**A waybar não herda o PATH do shell.** Ela sobe junto com a sessão, sem
`~/.local/bin` no PATH, então a primeira versão dos scripts mostrava `󰄨 —` na
barra. Os três scripts resolvem o binário por caminho absoluto
(`$HOME/.local/bin/gastos`), caindo para o PATH como segunda opção.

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
`GASTOS_TECLA=V ./scripts/instalar.sh`.

## Opções do instalador

| Variável | Padrão | Efeito |
|---|---|---|
| `GASTOS_TECLA` | `X` | tecla do atalho, combinada com `$mainMod` |
| `GASTOS_JANELA` | `tiled` | `flutuante` instala a `windowrule` de janela centrada |

Do lado dos scripts:

| Variável | Padrão | Efeito |
|---|---|---|
| `GASTOS_DB` | `~/.local/share/gastos/gastos.db` | caminho do banco |
| `GASTOS_PORTA` | `8777` | porta do painel |
| `GASTOS_BIN` | `~/.local/bin/gastos` | binário usado pelos scripts |
| `GASTOS_SINAL_WAYBAR` | `6` | sinal RTMIN de atualização |

## Como reverter

```bash
# 1. restaurar os configs (use o timestamp do backup que interessa)
cd ~/.config/waybar
cp "UserModules.bak-AAAAMMDD-HHMMSS" UserModules
cp "configs/[TOP] Andre Liquid Glass.bak-AAAAMMDD-HHMMSS" "configs/[TOP] Andre Liquid Glass"
cp "style/[Extra] Liquid Glass.css.bak-AAAAMMDD-HHMMSS" "style/[Extra] Liquid Glass.css"
cp ~/.config/hypr/configs/Keybinds.conf.bak-AAAAMMDD-HHMMSS ~/.config/hypr/configs/Keybinds.conf

# 2. remover o que foi instalado
rm -f ~/.local/bin/gastos ~/.config/waybar/gastos-*.sh

# 3. recarregar
pkill -SIGUSR2 waybar && hyprctl reload
```

O banco em `~/.local/share/gastos/` sobrevive à remoção. Para levar os dados
embora antes, `gastos exportar planilha-nova.ods`.

## Observação sobre o tema

`~/.config/waybar/ModulesWorkspaces` não é JSON válido — traz vários objetos
concatenados como catálogo de estilos de workspace do JaKooLit. Isso **já era
assim** antes desta instalação; nada aqui mexeu no arquivo. Fica registrado
porque, se a waybar reclamar dele algum dia, a causa não é o módulo de gastos.
Por isso o validador confere só `config` e `UserModules`, que são os arquivos
que o instalador realmente altera.
