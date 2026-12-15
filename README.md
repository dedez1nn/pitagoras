<p align="center"><img src="scripts/gastos-pitagoras.png" width="88" alt="Ícone do Pitágoras"></p>

<h1 align="center">Pitágoras</h1>

<p align="center">Gerenciador de gastos organizado por <b>mês de fatura</b>: CLI, painel web local e cliente nativo.</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B%20stdlib-3776AB?logo=python&logoColor=white">
  <img src="https://img.shields.io/badge/SQLite-fonte%20de%20verdade-003B57?logo=sqlite&logoColor=white">
  <img src="https://img.shields.io/badge/cliente-Rust%20%2B%20Slint-DEA584?logo=rust&logoColor=white">
  <img src="https://img.shields.io/badge/Open%20Finance-Pluggy-6E40C9">
  <img src="https://img.shields.io/badge/export-ODS-18A303?logo=libreoffice&logoColor=white">
</p>

![Cliente nativo: o mês de fatura com orçamento por categoria](docs/img/cliente.png)


> "Se o dinheiro pode ser organizado em números, os números podem revelar a
> estrutura dos seus hábitos."
>
> — Alguém desconhecido.

Gerenciador de gastos organizado por **mês de fatura** — comando `pitagoras`
na CLI, painel web local, e integração opcional com Waybar/Hyprland pra quem
usa esse ambiente. (O porquê do nome está no fim deste documento.)

Substitui a `planilha.ods` mantendo o export para ODS: o SQLite é a fonte de
verdade, e `pitagoras exportar` regenera uma planilha viva (com fórmulas)
para abrir no LibreOffice.

## A ideia central

O mês do cartão não é o mês do calendário. A fatura fecha dia 18, então um
gasto de 20 de julho e um de 5 de agosto caem na mesma fatura — e é por fatura
que o orçamento faz sentido. Todo o sistema é organizado em cima disso, o que
elimina o trabalho manual de copiar aba e reajustar referências a cada mês.

## Instalação

Sem dependências além do Python 3.11+ — o pacote é stdlib puro.

**Linux, qualquer distribuição/ambiente gráfico:**

```bash
./scripts/instalar.sh             # comando `pitagoras` + entrada "Pitágoras" no menu
pitagoras importar planilha.ods   # migra o histórico
pitagoras painel                  # abre o painel web
```

Usa Waybar? Depois do passo acima, rode também a integração opcional:

```bash
./integrations/waybar/instalar.sh   # módulo na barra, atalho, regra de janela
pkill -SIGUSR2 waybar && hyprctl reload
```

Os dois instaladores são idempotentes e fazem backup com timestamp de todo
arquivo de config que alteram.

**Windows:**

```powershell
.\scripts\instalar.ps1
```

Cria o comando `pitagoras` e um atalho "Pitágoras" no Menu Iniciar. Ver o
aviso em [Portabilidade](#portabilidade) antes de depender disso.

## Portabilidade

Este projeto foi desenvolvido e é usado diariamente só num ambiente: **CachyOS
(Arch) + Hyprland + Waybar**. É o único que está de fato testado.

O núcleo (`gastos/*.py` — CLI e painel web) é stdlib Python puro, sem nenhuma
chamada específica de sistema operacional (conferido por leitura de código: os
únicos imports são `sqlite3`, `http.server`, `webbrowser`, `urllib`,
`argparse`, `xml.etree`, `zipfile` e afins). Pela lógica, deveria rodar em
qualquer SO com Python 3.11+ — mas **isso nunca foi executado de verdade fora
de Linux**. Trate como "deveria funcionar", não como "funciona confirmado":

| Ambiente | Situação |
|---|---|
| CLI + painel web, Linux | ✅ testado, uso diário |
| Integração Waybar/Hyprland | ✅ testada, uso diário |
| CLI + painel web, outras distros/DEs Linux | ⚠️ deveria funcionar (mesmo código), não testado num ambiente diferente |
| CLI + painel web, Windows | ⚠️ deveria funcionar pelo mesmo motivo, **nunca rodado numa máquina Windows** |
| Instalador Windows (`scripts/instalar.ps1`) | ⚠️ escrito a partir da documentação oficial da Microsoft, **não testado** |
| macOS | ❓ não avaliado |

### Quer testar ou implementar suporte a outro ambiente?

Se você tem Windows, uma distro/DE diferente, ou macOS à mão e quer validar
ou completar o suporte, o prompt abaixo (pra usar com Claude Code ou outro
assistente com acesso ao repositório) audita o que já existe e monta um plano
antes de escrever código:

```
Leia docs/arquitetura.md e a seção "Portabilidade" do README deste
repositório. O núcleo (gastos/*.py) é stdlib Python puro e deveria ser
multiplataforma, mas só foi testado em Linux (CachyOS + Hyprland + Waybar).

Meu ambiente é: <SO / distro / ambiente gráfico>.

1. Rode a CLI (`pitagoras status`, `pitagoras add`, `pitagoras painel`) e
   confirme se funciona como está, ou levante o que quebra.
2. Se for Windows: teste scripts/instalar.ps1, scripts/gastos-painel.ps1 e
   scripts/gastos.cmd — eles nunca rodaram numa máquina Windows de verdade.
   Se for Linux com outro DE: confirme se scripts/instalar.sh registra
   "Pitágoras" corretamente no menu de aplicativos.
3. Para qualquer coisa que faltar (um adaptador de bandeja do sistema, uma
   integração com outro DE, etc.), siga o padrão em integrations/waybar/ —
   um adaptador que só consome `pitagoras status --json` e traduz para o
   contrato daquele ambiente, sem tocar no núcleo.
4. Monte um plano etapa por etapa antes de implementar, com um jeito de eu
   verificar cada etapa. Não presuma que o meu ambiente é igual ao do autor.
```

Achou algo quebrado ou quer contribuir uma integração nova? Abra uma issue
ou PR — ver [decisoes.md #12](docs/decisoes.md#12-núcleo-desacoplado-das-integrações-ambiente)
pra entender por que o núcleo e as integrações ambiente foram separados.

## As superfícies

| Onde | Ambiente | O quê |
|---|---|---|
| **CLI** | qualquer um | tudo, inclusive o que as outras superfícies chamam por baixo |
| **Painel** (`pitagoras painel`, ou clicando em "Pitágoras" no menu) | qualquer um | histórico, gráficos, edição — janela dedicada do navegador |
| **Waybar** | Linux + Waybar (opcional) | pílula com o total do mês, colorida por estado; clique abre o painel, direito lança |
| **Rofi** (`Super+X`) | Linux + Hyprland (opcional) | lançamento em uma linha: `lanchonete 23,45 lazer` |

O painel entra no tiling do Hyprland como qualquer outra janela (só quando a
integração Waybar está instalada). Para abri-lo flutuante e centrado, estilo
widget: `GASTOS_JANELA=flutuante ./integrations/waybar/instalar.sh`.

## Comandos

```bash
pitagoras add lanchonete 23,45 lazer         # a ordem dos campos é livre
pitagoras add padaria central 12,34          # categoria inferida do histórico
pitagoras add jogo indie 54,32 jogos +1,90   # "+" marca IOF
pitagoras add cantina 17 educacao 10/03      # data explícita, ou "ontem"

pitagoras resumo                     # orçamento do mês por categoria
pitagoras status                     # estado resumido do mês (usado por integrações ambiente)
pitagoras lancamentos --categoria lazer
pitagoras rm 42

pitagoras mes novo Mar-27            # herda orçamento e lança as assinaturas
pitagoras mes recebimento Mar-27 --recebimento 2000
pitagoras orcamento                  # orçado x real dos últimos meses, com sugestão
pitagoras orcamento definir lazer 40 # muda uma categoria do mês atual em diante
pitagoras assinaturas listar
pitagoras assinaturas sugerir        # o que se repete todo mês no cartão e não é assinatura

pitagoras parcela 1000,00 10x110,00       # compara parcelar vs pagar à vista
pitagoras parcelamento registrar monitor 90 6   # decidiu: materializa as 6 parcelas de 90
pitagoras indicadores                # CDI, Selic e IPCA do Banco Central

pitagoras importar extrato.csv       # extrato do Inter ou do Nubank, sem flag
pitagoras importar extrato.pdf       # idem em PDF (precisa do `pdftotext`, do poppler)
pitagoras exportar planilha-nova.ods
pitagoras painel

pitagoras sincronizar                # traz os gastos dos bancos (Meu Pluggy), perguntando as categorias
pitagoras sincronizar --simular --detalhes   # mostra o que faria e o que ficou de fora
pitagoras sincronizar --substituir   # apaga os lançamentos e recria tudo pela Pluggy (faz backup antes)
pitagoras bancos                     # gastos do mês separados por banco
pitagoras relatorio                  # evolução: últimos 3 meses fechados contra os 3 anteriores
pitagoras pluggy --comparar          # só leitura: Pluggy x Pitágoras, mês a mês
```

### Bancos pelo Open Finance (Meu Pluggy)

O [Meu Pluggy](https://meu.pluggy.ai) é gratuito para ler os próprios dados
(até 5 conexões, sem uso comercial). Uma vez só:

1. conecte os bancos em meu.pluggy.ai;
2. no dashboard.pluggy.ai, em Aplicações → Demo → Conectar Conta, escolha o
   conector **MeuPluggy** (não o do banco) e anote o `itemId` de cada banco;
3. copie `.env.exemplo` para `.env` (ignorado pelo git) com o Client ID e o
   Client Secret **da mesma aplicação**;
4. crie `~/.config/gastos/pluggy.json` com `{"itens": ["<itemId>", ...]}`;
5. opcional: em `pluggy.json`, `"renda": ["<nome de quem paga>", ...]` faz o
   recebimento de cada mês (e os limites, que são porcentagem dele) vir das
   entradas reais; `pitagoras mes recebimento <mês> --incluir <data>` conta
   um adiantamento no mês certo, e `--recebimento` fixa o valor à mão;
6. rode `pitagoras sincronizar` no terminal uma vez, para decidir as
   categorias dos nomes que o histórico ainda não conhece.

Depois disso, `integrations/pluggy/instalar.sh` instala um timer diário
(9h) que sincroniza sozinho e avisa por notificação o que entrou e o que ficou
sem categoria; o botão **🏦 bancos** do painel resolve os pendentes. O que já
estava lançado (à mão, por print ou extrato) é reconhecido e só ganha o banco;
Pix para você mesmo, IOF já embutido na compra, pendente repetido e crédito
contratado no cartão ficam de fora. Detalhes em `gastos/sincronizar.py`.

## Arquitetura

```
gastos/
  money.py         dinheiro em centavos (int) — float só na fronteira dos juros
  ciclo.py         mês de fatura: em que fatura uma compra cai
  parser.py        linha livre -> lançamento, com inferência de categoria
  juros.py         Newton-Raphson e simulação de CDI (migrado de t.py)
  db.py            schema + agregações (os SUMIF da planilha viraram GROUP BY)
  indicadores.py   séries do Banco Central (SGS), com cache local
  ods_import.py    planilha -> banco
  ods_export.py    banco -> planilha, com fórmulas preservadas
  csv_import.py    extrato do Inter/Nubank -> banco, sem duplicar
  print_import.py  prints do extrato do app do banco -> lançamentos
  reincidencia.py  nome que já apareceu -> a categoria que ele teve
  classificar.py   fatura: assinatura x gasto comum
  pluggy.py        cliente do Meu Pluggy (Open Finance), só leitura
  comparar.py      Pluggy x lançamentos: o que já está lançado
  sincronizar.py   traz da Pluggy o que falta, sem duplicar
  relatorio.py     evolução entre meses
  projecao.py      quanto o mês deve fechar, no ritmo de costume
  orcamento.py     orçado x real, divisão sugerida e ajuste
  recorrencia.py   cobranças mensais que ainda não são assinatura
  config.py        caminhos e constantes
  acoes.py         casos de uso comuns à CLI e ao painel (lançar, criar mês)
  cli/             os comandos, um módulo por grupo
  server.py        painel (http.server da stdlib)
  ui/index.html    o painel em si
```

O banco fica em `~/.local/share/gastos/gastos.db`. Uma cópia por dia vai
sozinha para `backups/`, na mesma pasta, e ficam as 14 mais recentes (ver
[arquitetura.md](docs/arquitetura.md#backup)).

### Decisões que valem explicar

**Centavos, não float.** Um total que não fecha com a planilha é o pior tipo de
bug num app de dinheiro. `money.py` trabalha em `int` e só converte para float
nos cálculos de juros, que são inerentemente fracionários.

**Zero dependências.** A waybar chama o binário a cada 5 minutos e o rofi
precisa abrir instantaneamente. Sem venv para ativar, sem import pesado. Por
isso o ODS é escrito à mão com `zipfile` + `ElementTree` em vez de `odfpy`, e o
painel usa `http.server` em vez de FastAPI.

**Meses guardam o próprio intervalo.** O mês importado mantém o intervalo
exato da planilha (18/jul a 18/ago, com as duas pontas inclusivas). Meses
novos seguem a regra canônica — do dia seguinte ao fechamento anterior até o
fechamento — que não sobrepõe.

**Escala compartilhada nos medidores.** As barras do painel usam um eixo comum
com um traço único no orçamento, então as categorias são comparáveis entre si.
É o que faz o Lazer a 186% saltar ao lado do Jogos a 119%.

## Documentação

`docs/` registra as decisões e o que precisa ser sabido para mexer depois:

- [arquitetura.md](docs/arquitetura.md) — camadas, modelo de dados, API do painel
- [decisoes.md](docs/decisoes.md) — as escolhas estruturais e as duas revertidas
- [migracao.md](docs/migracao.md) — reconciliação com a planilha e suas armadilhas
- [desktop.md](docs/desktop.md) — o que o instalador (núcleo e integração Waybar) altera fora do repositório, e como reverter

## Testes

```bash
python3 -m unittest discover -s tests -v
```

O teste que mais importa é o de reconciliação: a importação tem que bater com o
total da planilha até o centavo.

Ele roda contra `tests/fixtures/exemplo.ods`, uma planilha sintética gerada por
`tests/fixtures/gerar_fixture.py` — que reproduz de propósito o desalinhamento
de colunas entre linhas que o LibreOffice produz. O importador de extrato tem
o par equivalente: `tests/fixtures/extrato_inter.csv` e `extrato_nubank.csv`,
com nomes e valores fictícios cobrindo gasto, pagamento de fatura, entrada e
aplicação. Planilhas e extratos `.csv` na raiz do projeto são ignorados pelo
git: dados financeiros reais ficam fora do versionamento, no banco em
`~/.local/share/gastos/`.

Esse banco é a fonte de verdade e **não** está no repositório. As cópias
diárias ficam no mesmo disco, então inclua `~/.local/share/gastos/` no seu
backup de verdade, ou gere uma cópia legível com
`pitagoras exportar planilha-nova.ods`.

---

## Por que Pitágoras

Os pitagóricos resumiam a visão de mundo deles numa frase: *pánta arithmós
estí* — tudo é número. Não como figura de linguagem. Eles achavam mesmo que
a estrutura escondida das coisas — a harmonia de uma corda vibrando, a
órbita dos astros, o caráter de uma vida bem vivida — só aparecia quando
reduzida a proporção, a número. Contar não era tarefa menor; era o método.

Eles também praticavam algo bem mais concreto que cosmologia: os Versos
Áureos mandam não deixar o sono fechar os olhos antes de repassar, três
vezes, os atos do dia — o que foi feito, o que ficou por fazer, onde se
falhou. Uma auditoria diária da própria conduta, feita de propósito, todo
dia, sem exceção.

Dinheiro já é número por natureza. Um extrato bancário é uma lista de
decisões que você tomou, só que sem rótulo. O que este programa faz —
separar por categoria, comparar contra um orçamento, pôr 186% ao lado de
119% na mesma escala pra um saltar aos olhos do outro — não é sofisticação
nenhuma; é o mesmo gesto pitagórico de sempre, aplicado a um material mais
banal que o cosmos. A ferramenta não cria o hábito. É o número, olhado de
frente, com regularidade, que revela o hábito que já estava lá.
