# Migração da planilha

## Reconciliação

A importação tem que bater com a planilha de origem **até o centavo** — se o
total muda, a migração perdeu dinheiro pelo caminho. É o teste mais importante
da suíte (`TestImportacao.test_totais_batem_com_a_planilha`).

Na migração real, os cinco totais por categoria e o total do ciclo bateram
exatamente com os da planilha.

Os testes não usam a planilha pessoal: rodam contra
`tests/fixtures/exemplo.ods`, gerada por
[`gerar_fixture.py`](../tests/fixtures/gerar_fixture.py) com números
inventados. O gerador também calcula os totais esperados, então fixture e
asserções nunca saem de sincronia.

Planilhas `.ods` na raiz do projeto são ignoradas pelo git justamente para que
dados financeiros reais não sejam versionados; só o fixture é rastreado.

## As colunas da planilha não eram fixas

A primeira versão do importador leu as colunas por posição (`G` = nome,
`H` = categoria, … `K` = data) e capturou só 11 dos 30 lançamentos.

O motivo: linhas que carregam outros blocos à esquerda — o de assinaturas, por
exemplo — empurram o registro, e o LibreOffice colapsa células vazias de formas
diferentes por linha. As datas apareciam nas colunas 5, 6, 9 e 10 dependendo da
linha.

O que é estável é o registro em si: nome, categoria, IOF, valor e data são
**cinco células contíguas terminando na data**. O importador ancora na célula
de data e lê os outros campos para trás a partir dela. Com isso os 30
lançamentos entram e os totais fecham.

As células já vêm tipadas no XML (`office:value` para dinheiro,
`office:date-value` para datas), então nada passa por parse de texto formatado.

## O limite do ciclo

A aba importada continha lançamentos nas **duas pontas** do período — o dia do
fechamento anterior e o do fechamento atual, inclusive —, o que dá um dia a
mais do que um ciclo fechado deveria ter.

- **O ciclo importado** guarda o intervalo exato que a planilha declarava no
  cabeçalho, então os totais fecham.
- **Ciclos novos** usam `ciclo.intervalo_canonico()`: do dia seguinte ao
  fechamento anterior até o fechamento, sem sobreposição entre ciclos
  consecutivos.

Consequência prática: pela regra canônica, uma compra feita no dia do
fechamento anterior cai no ciclo *anterior*, não no importado. Os lançamentos
nessa ponta da aba original são provavelmente resíduo de quando a planilha foi
montada.

## Assinaturas

A planilha guardava as assinaturas em duas formas: uma tabela de detalhe com
um serviço por linha (valor e IOF de cada um) e **um único lançamento
agregado** entre os gastos, digitado à mão.

A importação faz as duas coisas:

- mantém o lançamento agregado, para o total do ciclo fechar;
- cadastra cada serviço na tabela `assinatura`.

A partir daí, `gastos ciclo novo` materializa cada assinatura como lançamento
próprio, com o IOF de cada uma. A granularidade melhora sem quebrar a
reconciliação do ciclo antigo.

## De onde veio cada coisa

| Origem | Destino |
|---|---|
| `test.py` — Newton-Raphson para taxa implícita | `gastos/juros.py` |
| `t.py` — simulação de CDI, carência do cartão, comparação de cenários | `gastos/juros.py` |
| `t.py` — `DIA_FECHAMENTO` / `DIA_VENCIMENTO` | `gastos/config.py` |
| `t.py` — `dias_ate_primeira_parcela` | `gastos/ciclo.py` |
| `pegar_cdi.py`, `calc_investimentos/main.py` — scraping de CDI/Selic | `gastos/indicadores.py` (via API do BCB) |
| Aba `Ago-26` — lançamentos, orçamento, assinaturas | tabelas `lancamento`, `orcamento`, `assinatura` |
| Aba `Resumo` — série mensal por categoria | `db.historico_mensal()`, recalculada |

A lógica financeira foi migrada preservando o comportamento, incluindo detalhes
que importam:

- a margem de arredondamento de R$ 0,15 que trata diferença de centavos como
  parcelamento sem juros, não como juros reais;
- o saldo negativo preservado na simulação, em vez de mascarado com zero;
- a marcação de "não recomendado" quando a taxa implícita supera o CDI mensal,
  **mesmo quando o resultado numérico fica positivo** — esse ganho vem do float
  do cartão, não do parcelamento, e some se a compra for feita em outro dia.

## O que saiu do diretório

Removidos do working tree. Todos seguem no histórico do git — para recuperar
qualquer um:

```bash
git log --oneline --diff-filter=D -- t.py     # acha o commit que removeu
git show <commit>~1:t.py > t.py               # traz o arquivo de volta
```


| Arquivo | Motivo |
|---|---|
| `t.py`, `test.py` | lógica migrada para `gastos/juros.py` e `gastos/ciclo.py` |
| `pegar_cdi.py`, `calc_investimentos/` | scraping substituído pela API do BCB |
| `planilha.ods.bak` | backup obsoleto da planilha |
| `venv/`, `calc_investimentos/venv/` | 38 MB de venvs; o projeto não tem dependências |

`planilha.ods` **foi mantida**: é a fonte da migração e o fixture do teste de
reconciliação. Ela nunca é sobrescrita — `gastos exportar` escreve num arquivo
novo, sob demanda.
