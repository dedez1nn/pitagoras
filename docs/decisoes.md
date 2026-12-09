# Decisões

Contexto, escolha e consequência de cada decisão estrutural — inclusive as duas
que foram revertidas depois de testadas.

---

## 1. SQLite como fonte de verdade, ODS como export

**Contexto.** A opção era manter o `.ods` como fonte e ler/escrever nele, ou
migrar e gerar a planilha sob demanda.

**Decisão.** O banco é a verdade; `pitagoras exportar` regenera o `.ods`.

**Por quê.** O arquivo travava quando aberto (havia um `.~lock` no diretório no
início do trabalho), as fórmulas quebravam ao inserir linhas, e não havia como
consultar direito. Consulta por mês e categoria é exatamente o que SQL faz
bem e o que `SUMIF` encadeado fazia mal.

**Consequência.** O `.ods` gerado mantém as fórmulas vivas (`SUMIF`, `SUM`,
referências entre abas), então continua editável no LibreOffice — mas edições
feitas lá não voltam para o banco. É export, não sincronização.

---

## 2. Zero dependências

**Contexto.** `odfpy` para o ODS e FastAPI para o painel eram o caminho óbvio.

**Decisão.** Só stdlib. O ODS é escrito com `zipfile` + `ElementTree`, o painel
roda em `http.server`.

**Por quê.** A waybar executa o módulo a cada 5 minutos e o rofi precisa abrir
instantaneamente. Com dependências seria preciso um venv, e a waybar não herda
o PATH do shell interativo — seria mais uma coisa para dar errado no boot. Sem
dependências, tudo roda com o Python do sistema.

**Consequência.** `ods_export.py` ficou com ~330 linhas em vez de ~100. É o
preço de o módulo da barra nunca depender de um ambiente ativado.

---

## 3. Dinheiro em centavos (`int`), não `float`

**Decisão.** `money.py` trabalha em `int`. Float só aparece em `juros.py`.

**Por quê.** Num app de dinheiro, o pior bug possível é um total que não fecha
com a planilha. Somar `0,10` dez vezes em float não dá `1,00`.

**Consequência.** Toda entrada e saída passa por `money.parse` e `money.fmt`.
Os cálculos de juros convertem para reais na fronteira, porque taxas são
fracionárias por natureza.

---

## 4. Cada mês guarda o próprio intervalo

**Contexto.** A aba `Ago-26` cobre 18/jul a 18/ago — 32 dias, com as duas
pontas inclusivas. A regra canônica de um mês que fecha dia 18 daria 31 dias.

**Decisão.** `inicio` e `fim` são colunas da tabela `ciclo`, não derivadas.

**Por quê.** Permite importar a planilha sem distorcer nada (os totais fecham
no centavo) e ainda assim gerar meses novos sem sobreposição.

**Consequência.** Ver [migracao.md](migracao.md#o-limite-do-mes).

---

## 5. Painel como página web, não TUI/GTK/Qt

**Contexto.** Textual foi descartado por parecer terminal demais. As
alternativas eram Qt6/QML, GTK4+libadwaita e uma superfície web.

**Decisão.** HTML servido localmente, aberto com `brave --app`.

**Por quê.** O design system já existia escrito em CSS — o
`[Extra] Liquid Glass.css` da waybar. Em Qt ou GTK seria reimplementar aquela
estética do zero em outra linguagem; na web é copiar os tokens. `backdrop-filter`
funciona nativo, que é a limitação registrada no comentário do próprio CSS do
usuário ("GTK3 não suporta backdrop-filter").

**Consequência.** As cores semânticas (`--good`, `--warn`, `--crit`) saem
literalmente das classes `.connected` / `.warning` / `.urgent` dos módulos da
barra, então painel e barra falam a mesma língua visual.

---

## 6. Banco Central (SGS) no lugar do scraping

**Decisão.** `indicadores.py` consome as séries 4389 (CDI), 432 (Selic) e 433
(IPCA) da API do BCB, com cache no banco.

**Por quê.** Os scripts originais raspavam HTML de `brasilindicadores.com.br`
com BeautifulSoup. O SGS é a fonte primária, devolve JSON e não quebra quando
um site muda de layout. E remove a dependência de `requests` + `bs4`.

**Consequência.** O cache tem validade de 12 horas e a falha de rede é
silenciosa: cai para o último valor conhecido e marca a origem
(`bcb` / `cache` / `cache-vencido` / `indisponível`), para o painel poder
mostrar que o número está velho em vez de não abrir.

---

## 7. Escala compartilhada nos medidores do painel

**Decisão.** As cinco barras de categoria usam um eixo comum, com um traço
tracejado único marcando os 100% do orçamento.

**Por quê.** Se cada barra tivesse escala própria, Lazer a 186% e Jogos a 119%
pareceriam igualmente estourados. Com eixo comum, a diferença é visível.

**Consequência.** A escala é recalculada a cada render a partir do maior
percentual do mês, com piso de 120%.

---

## 8. Extrato bancário: excluir por regex no histórico, não por categoria

**Contexto.** O extrato do cartão (Inter, Nubank) mistura gasto de verdade com
pagamento de fatura, Pix recebido e resgate — nenhum desses é gasto, mas
todos aparecem como um movimento igual aos outros, só com sinal ou descrição
diferente.

**Decisão.** `csv_import.py` filtra por regex no texto bruto do histórico
(`pagamento de fatura`, `recebido`, `resgate`, `crédito em conta`) e pelo
sinal do valor, antes de qualquer inferência de categoria.

**Por quê.** Pagamento de fatura é a conta corrente saldando compras que — se
já lançadas uma a uma — já viraram gasto na hora da compra; contar de novo
duplicaria o mês inteiro. Entrada é o banco te devolvendo ou te pagando, não
você gastando. Aplicação financeira é a exceção: sai da conta como as
outras, então vira gasto — mas sempre na categoria "investimento", que é
exatamente o que essa categoria mede.

**Consequência.** O extrato tem janela móvel (baixar de novo cobre datas já
importadas), então cada movimento também é conferido contra o banco por
data + valor + nome antes de virar lançamento — `importar` roda de novo sem
duplicar. O que sobra sem categoria conhecida não é lançado sozinho: fica
numa lista para lançar à mão, porque adivinhar categoria errada é pior que
pedir para o usuário decidir.

---

## 9. Ocultar o saldo na waybar: borrão por CSS, não mascarar o texto

**Contexto.** A waybar roda em GTK, que não tem `filter: blur()` para texto.
As opções eram trocar o número por algo tipo `R$ ••••`, ou achar um jeito de
imitar o blur visualmente.

**Decisão.** A classe `#custom-gastos.oculto` usa `color: transparent` mais
`text-shadow` desfocado — o número some e sobra uma mancha cinza no lugar do
texto original, sem precisar gerar uma string mascarada.

**Por quê.** GTK CSS aceita `text-shadow` mesmo sem suportar filtros de
verdade, e o efeito visual (borrão cinza) é o que pedia o uso: bater o olho
na barra sem que o valor fique legível de relance. `pitagoras waybar` também
esconde o tooltip inteiro nesse estado — sem isso o detalhe por categoria
continuaria vazando no hover mesmo com o texto principal escondido.

**Consequência.** O botão que alterna o flag (`~/.local/share/gastos/oculto`)
virou um módulo `image` à parte, não `custom`, porque só assim dava para usar
um ícone de verdade (`gastos-pitagoras.png`) em vez de um glifo de fonte; o
módulo `image` não aceita classe dinâmica, então o próprio botão não muda de
aparência — só o tooltip e o pill ao lado. Detalhe completo em
[desktop.md](desktop.md#o-botao-que-oculta-o-saldo).

---

## 10. Revertida — perfil de navegador dedicado

**Tentativa.** Passar `--user-data-dir` próprio para o Brave, na expectativa de
que assim ele respeitasse o `--class=gastos-painel` e a `windowrule` do
Hyprland casasse.

**Resultado.** Não funcionou: sob Wayland o Chromium deriva o `app_id` do host
da URL no modo `--app` (`brave-127.0.0.1__-Default`) independentemente do
`--class`. E um perfil novo custa dezenas de segundos de onboarding, o que fez
a janela parecer não abrir.

**Correção.** Voltou ao lançamento simples e a `windowrule` passou a casar pela
classe que o navegador realmente usa.

---

## 11. Revertida — painel flutuante

**Tentativa.** `windowrule` com `float = on`, `center = on` e
`size = 72% x 82%`, para o painel se comportar como widget, no espírito da
waybar e do swaync.

**Resultado.** Tirava o painel do layout do Hyprland e o deixava sobreposto às
outras janelas — comportamento estranho num ambiente de tiling. Foi uma
estética imposta ao ambiente errado.

**Correção.** O padrão passou a ser não instalar regra nenhuma: o painel é uma
janela comum. Quem quiser o comportamento antigo roda
`GASTOS_JANELA=flutuante ./integrations/waybar/instalar.sh`.

---

## 12. Núcleo desacoplado das integrações ambiente

**Contexto.** `cmd_waybar` (em `cli.py`) montava o JSON já formatado para um
tema específico de Waybar — glifo Nerd Font, markup Pango, `class` que só
aquela CSS entendia. Era a única superfície com lógica de apresentação
dentro do núcleo, contradizendo a premissa de que "as superfícies não têm
lógica própria" (ver [arquitetura.md](arquitetura.md)). Isso também
significava que o projeto só fazia sentido em Hyprland + Waybar: não havia
como usar o CLI/painel em outro ambiente (outro SO, outra barra de status,
sem barra nenhuma) sem herdar esse acoplamento.

**Decisão.** `pitagoras status --json` passou a expor o estado do mês de forma
neutra (números e um `estado` semântico). A tradução para o contrato de uma
barra específica saiu do núcleo e foi para o script de integração —
`integrations/waybar/gastos-waybar.sh` consome `status --json` e faz o
mapeamento sozinho. `cmd_waybar` virou um alias fino e depreciado, mantido
só até a cópia já instalada em `~/.config/waybar` ser atualizada.

Na mesma linha, `scripts/instalar.sh` deixou de instalar só o comando `pitagoras`
e registrar uma entrada de menu Linux (`.desktop`) — universal, qualquer
ambiente gráfico. Tudo que é específico de Waybar/Hyprland (módulos, atalho,
regra de janela) saiu para `integrations/waybar/instalar.sh`, um instalador
próprio e opcional. Um rascunho de instalador Windows
(`scripts/instalar.ps1`) foi escrito espelhando a mesma estrutura, mas ainda
não foi testado numa máquina Windows de verdade.

**Por quê.** O pacote Python (`money`, `ciclo`, `parser`, `db`,
`indicadores`, `ods_*`, `csv_import`, `server.py`, `cli.py`) já era stdlib
puro sem chamada nenhuma específica de SO — o acoplamento real estava
concentrado nos scripts de instalação e nesse único comando. Separar deixa
claro o que é núcleo (roda em qualquer lugar com Python 3.11+) e o que é
integração (opcional, um adaptador por ambiente).

**Consequência.** Adicionar suporte a outro ambiente (GNOME, KDE, bandeja do
Windows, outra barra de status) passa a ser escrever um novo adaptador em
`integrations/<nome>/` que consome `pitagoras status --json` — sem tocar no
núcleo. Ver a seção "Portabilidade" no [README](../README.md) para o
convite a quem quiser implementar ou testar um desses ambientes.

---

## 13. Bancos pelo Open Finance (Meu Pluggy), reconhecendo antes de criar

**Contexto.** Os gastos entravam à mão, por extrato (CSV ou PDF) e por print
do app do banco. Cada fonte cobria um pedaço, e esquecer de importar um
extrato deixava o mês incompleto sem aviso nenhum.

**Decisão.** Ler as contas pelo Meu Pluggy, que é gratuito para ler os
próprios dados (até 5 conexões, sem uso comercial) e dá conta e cartão de
bancos diferentes por uma API só. A sincronização não substitui as outras
fontes: ela primeiro reconhece o que já está lançado (`comparar.py`) e só cria
o que falta, pelo mesmo caminho do extrato em arquivo. Um timer diário roda
sozinho; a primeira sincronização é feita à mão, para decidir as categorias
dos nomes novos.

**Por quê.** Reconhecer antes de criar é o que deixa as fontes conviverem: um
gasto lançado à mão na hora, importado por print depois e confirmado pelo
banco no dia seguinte continua sendo um lançamento só. Passar o resto pelo
`csv_import` evita duas versões das regras de pagamento de fatura, aplicação,
IOF e categoria.

**Consequência.** O programa passa a depender de um serviço externo e de
credenciais (num `.env` fora do git), e um timer escreve no banco todo dia sem
ninguém olhar. Foi isso que motivou o backup diário (#14). Sem a Pluggy
configurada, nada muda: as outras fontes continuam funcionando sozinhas.

---

## 14. Backup diário dentro da sessão, não num timer

**Contexto.** "Backup é copiar um arquivo" era verdade, mas ninguém copiava.
Com a sincronização diária (#13), o banco passou a mudar sem ninguém olhar.

**Decisão.** `db.sessao` faz a cópia do dia na primeira vez que é aberta, antes
de migrar, e mantém as 14 mais recentes. A rotação só apaga as cópias diárias;
as avulsas, de antes de uma operação grande, ficam.

**Por quê.** Todo acesso ao banco passa pela sessão (CLI, painel, Waybar a cada
5 minutos), então a cópia sai em qualquer ambiente, sem depender de systemd ou
de a integração Pluggy estar instalada. Fazer antes de `migrar` protege
também contra uma migração com defeito. O custo é checar se um arquivo
existe, uma vez por sessão.

**Consequência.** Cada sessão tem um efeito colateral no disco, que os testes
precisam levar em conta (o backup vai para o lado do banco que a sessão abriu,
então um banco temporário tem backups temporários). Restaurar é copiar a cópia
por cima do banco com o programa fechado; ver
[arquitetura.md](arquitetura.md#backup).

---

## 15. Cliente nativo em Rust + Slint no lugar do painel web

**Contexto.** O painel abria como janela de navegador (`brave --app`, #5). Era
o caminho mais curto quando o design vinha do CSS da barra, mas uma janela de
navegador custa centenas de MB para mostrar uma página, e o redesign
(estética mediterrânea, tela "Ágora") deixou de depender daquele CSS.

**Decisão.** Um cliente em Rust com [Slint](https://slint.dev) em `cliente/`,
desenhado pelo renderizador por software. Ele é mais uma superfície: fala com
o mesmo `server.py` por HTTP e sobe o servidor se ninguém responde na porta,
como `scripts/gastos-painel.sh`. Nenhuma regra de domínio foi copiada para o
Rust, que só formata e desenha.

**Por quê.** Medido no build de release, a janela aberta ocupa de 28 a 36 MB
de RAM, contra centenas de MB de uma instância de navegador. O renderizador
por software dispensa o contexto OpenGL (`SLINT_BACKEND=winit-femtovg` liga o
acelerado). Slint foi escolhido em vez de egui por desenhar layout declarativo
com fontes próprias, que é o que uma tela tipográfica pede, e em vez de Tauri
porque Tauri ainda é um navegador embutido.

**Consequência.** O cliente faz tudo o que o painel web fazia (abas, edição de
lançamento, importar prints, extrato e bancos, Investir, Relatório, novo mês),
e nada mais depende do navegador: `gastos-painel.sh` e `pitagoras painel` abrem
o cliente, e o navegador só abre com `GASTOS_WEB=1`, ou por `pitagoras painel`
se o cliente não estiver instalado. O papel de parede ficou de fora: era o
fundo da página web, e a tela Ágora não tem fundo de imagem. Para escolher
arquivos o cliente chama o `zenity` (o seletor do desktop) em vez de embutir
um seletor próprio. A janela usa o app_id `gastos-painel`, então as regras de
janela da integração Hyprland valem para os dois. As fontes do design
(Marcellus, Gilda Display, Jost, licença OFL) ficam versionadas em
`cliente/fontes/` e entram embutidas no binário; sem elas o cliente cairia
para Droid Serif e Adwaita Sans.
`pitagoras-cliente --captura saida.ppm` desenha a tela sem abrir janela, para
conferir o visual.
