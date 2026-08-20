# gastos

Gerenciador de gastos organizado por **mês de fatura**, com atalho na waybar.

Substitui a `planilha.ods` mantendo o export para ODS: o SQLite é a fonte de
verdade, e `gastos exportar` regenera uma planilha viva (com fórmulas) para
abrir no LibreOffice.

## A ideia central

O mês do cartão não é o mês do calendário. A fatura fecha dia 18, então um
gasto de 20 de julho e um de 5 de agosto caem na mesma fatura — e é por fatura
que o orçamento faz sentido. Todo o sistema é organizado em cima disso, o que
elimina o trabalho manual de copiar aba e reajustar referências a cada mês.

## Instalação

```bash
./scripts/instalar.sh          # comando, módulo da waybar, atalho, regra de janela
gastos importar planilha.ods   # migra o histórico
pkill -SIGUSR2 waybar && hyprctl reload
```

Sem dependências além do Python 3.11+. O pacote é stdlib puro, então a waybar
e o rofi rodam com o Python do sistema, sem venv para ativar.

O instalador é idempotente e faz backup com timestamp de todo arquivo de
config que altera.

## As quatro superfícies

| Onde | O quê |
|---|---|
| **Waybar** | pílula com o total do mês, colorida por estado; clique abre o painel, direito lança |
| **Rofi** (`Super+X`) | lançamento em uma linha: `ifood 40,69 lazer` |
| **Painel** (clique na pílula) | histórico, gráficos, edição — janela dedicada sobre o wallpaper |

O painel entra no tiling do Hyprland como qualquer outra janela. Para abri-lo
flutuante e centrado, estilo widget: `GASTOS_JANELA=flutuante ./scripts/instalar.sh`.
| **CLI** | tudo, inclusive o que as outras três chamam por baixo |

## Comandos

```bash
gastos add ifood 40,69 lazer      # a ordem dos campos é livre
gastos add padaria avila 18,75    # categoria inferida do histórico
gastos add jogo gog 67,22 jogos +2,35   # "+" marca IOF
gastos add cantina 26 educacao 12/08    # data explícita, ou "ontem"

gastos resumo                     # orçamento do mês por categoria
gastos lancamentos --categoria lazer
gastos rm 42

gastos mes novo Set-26            # herda orçamento e lança as assinaturas
gastos mes recebimento 1500
gastos assinaturas listar

gastos parcela 5828,57 11x529,87       # compara parcelar vs pagar à vista
gastos parcelamento registrar tv 320 10   # decidiu: materializa as 10 parcelas de 320
gastos indicadores                # CDI, Selic e IPCA do Banco Central

gastos importar extrato.csv       # extrato do Inter ou do Nubank, sem flag
gastos exportar planilha-nova.ods
gastos painel
```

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
  cli.py           todos os comandos
  server.py        painel (http.server da stdlib)
  ui/index.html    o painel em si
```

O banco fica em `~/.local/share/gastos/gastos.db` — backup é copiar um arquivo.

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
- [desktop.md](docs/desktop.md) — o que foi alterado na waybar e no Hyprland, e como reverter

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

Esse banco é a fonte de verdade e **não** está no repositório — inclua-o no seu
backup, ou gere uma cópia legível com `gastos exportar planilha-nova.ods`.
