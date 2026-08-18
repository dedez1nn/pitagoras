# Arquitetura

## A unidade de tempo é a fatura, não o mês

Essa é a decisão da qual todo o resto decorre. A fatura fecha dia 18, então uma
compra de 20 de julho e uma de 5 de agosto entram na mesma fatura — e é por
fatura que o orçamento significa alguma coisa.

Na planilha isso era trabalho manual: copiar a aba, renomear, apagar os
lançamentos antigos, ajustar o texto do período e reescrever as referências
cruzadas na aba Resumo. Aqui é `gastos ciclo novo Set-26`, que herda o
orçamento do ciclo anterior e já lança as assinaturas recorrentes.

## Camadas

```
              ┌─────────────┐  ┌─────────────┐  ┌─────────────┐
   superfícies│   waybar    │  │    rofi     │  │   painel    │
              └──────┬──────┘  └──────┬──────┘  └──────┬──────┘
                     │                │                │ HTTP
                     └────────┬───────┘                │
                              ▼                        ▼
                        ┌──────────┐            ┌────────────┐
   entrada              │  cli.py  │            │ server.py  │
                        └────┬─────┘            └─────┬──────┘
                             └──────────┬─────────────┘
                                        ▼
              ┌──────────────────────────────────────────────┐
   domínio    │  money   ciclo   parser   juros   indicadores │
              └──────────────────────┬───────────────────────┘
                                     ▼
                              ┌─────────────┐
   persistência               │    db.py    │──── SQLite
                              └──────┬──────┘
                                     │
                        ┌────────────┴────────────┐
   interoperabilidade   │ ods_import   ods_export │──── .ods
                        └─────────────────────────┘
```

As três superfícies do desktop não têm lógica própria: a waybar chama
`gastos waybar`, o rofi chama `gastos add --json`, e o painel fala com
`server.py`, que usa exatamente o mesmo parser e as mesmas agregações que a
CLI. Um comportamento corrigido num lugar vale nos quatro.

## Os módulos

| Módulo | Responsabilidade |
|---|---|
| `money.py` | centavos em `int`; parse de `"1.200,50"` e formatação pt-BR |
| `ciclo.py` | em que fatura uma compra cai; intervalos; carência do cartão |
| `parser.py` | linha livre → lançamento, com inferência de categoria |
| `juros.py` | taxa implícita (Newton-Raphson) e simulação de CDI |
| `db.py` | schema, migração e as agregações por ciclo/categoria |
| `indicadores.py` | séries do Banco Central (SGS) com cache no banco |
| `ods_import.py` | planilha → banco |
| `ods_export.py` | banco → planilha, com fórmulas vivas |
| `cli.py` | todos os comandos |
| `server.py` | rotas do painel |
| `ui/index.html` | o painel |

## Modelo de dados

```
categoria ──┬── orcamento ────── ciclo ──── lancamento
            │                                │
            ├── assinatura ──────────────────┤
            └── parcelamento ─────────────────┘
```

- **`ciclo`** guarda `inicio` e `fim` próprios, em vez de derivar de uma regra
  global. Isso permite que o ciclo importado mantenha o intervalo exato da
  planilha enquanto os novos seguem a regra canônica. Ver
  [migracao.md](migracao.md#o-limite-do-ciclo).
- **`orcamento`** é por ciclo, não global: mudar a divisão em setembro não
  reescreve agosto.
- **`lancamento`** guarda `valor_cents` e `iof_cents` separados, porque a
  planilha separava — o IOF das compras em dólar entra no total mas é
  interessante ver sozinho.
- **`assinatura`** é cadastro indefinido; `lancar_assinaturas()` materializa
  os lançamentos de um ciclo e é idempotente, então dá para rodar de novo
  depois de cadastrar um serviço novo sem duplicar nada.
- **`parcelamento`** é uma assinatura com prazo: guarda `n_parcelas` e o
  `ciclo_inicial_id` onde a primeira parcela caiu. `registrar_parcelamento()`
  lança na hora todas as parcelas que já caberiam nos ciclos já existentes —
  inclusive fechados, se a compra for retroativa — para o total desses
  ciclos bater com a fatura de verdade; `lancar_parcelamentos()`, chamada de
  `gastos ciclo novo` do mesmo jeito que `lancar_assinaturas()`, materializa
  o resto uma parcela por ciclo novo e desativa o parcelamento sozinho
  quando a última sai. O progresso ("parcela 3 de 12") é sempre exibido em
  meses, não em ciclos — é rótulo de exibição; por baixo continua contado
  por ciclo de fatura, como todo o resto do sistema.

As agregações que na planilha eram `SUMIF` encadeados viraram um `GROUP BY` com
`LEFT JOIN` a partir de `categoria` — o join nessa direção é o que faz uma
categoria sem nenhum lançamento (Investimento, no ciclo importado) aparecer
zerada em vez de sumir do relatório.

## API do painel

| Rota | O quê |
|---|---|
| `GET /api/estado[?ciclo=Ago-26]` | tudo que o painel precisa numa chamada |
| `POST /api/lancamento` | aceita `{linha}` (parser) ou os campos separados |
| `DELETE /api/lancamento/<id>` | remove |
| `POST /api/ciclo` | cria um ciclo novo; herda recebimento se não informado |
| `POST /api/parcela` | comparação parcelar vs à vista (não grava nada) |
| `GET /api/indicadores[?atualizar]` | CDI, Selic, IPCA |
| `GET /api/wallpaper` | serve o wallpaper lido do `hyprpaper.conf` |

As rotas de escrita devolvem o estado inteiro junto com o resultado, então o
painel não precisa de uma segunda ida ao servidor para se atualizar.

## Navegação do painel

O painel é dividido em quatro abas em vez de um scroll único, porque um
dashboard é operado de relance: procurar informação rolando uma página longa é
o oposto disso.

| Aba | Conteúdo | Contador |
|---|---|---|
| Ciclo | total, medidores por categoria, gráfico de queima | categorias estouradas |
| Lançamentos | a tabela do ciclo, filtrável | nº de lançamentos |
| Assinaturas | recorrentes e peso no ciclo | nº de assinaturas |
| Investir | indicadores do BCB e calculadora de parcelamento | — |

A aba ativa vive no fragmento da URL (`#lancamentos`), então dá para abrir o
painel direto numa seção e o botão voltar do navegador anda entre elas.

Clicar numa categoria no medidor filtra e **leva junto** para a aba de
lançamentos — o gesto é "quero ver os gastos dessa categoria", não "quero
colorir a barra".

Acessibilidade: a navegação segue o padrão de `tablist` — `role`/`aria-selected`
/`aria-controls`, um único ponto de tabulação no conjunto, e setas
esquerda/direita, `Home` e `End` para mover entre abas.

A escala tipográfica é deliberadamente apertada (base 12,5px, tokens de
`--fs-micro` a `--fs-lg` em `:root`). A primeira versão usava tamanhos de
documento, que num painel viram desperdício de tela.

Escuta só em `127.0.0.1`. São dados financeiros; expor na rede tem que ser uma
escolha explícita.
