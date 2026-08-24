# Arquitetura

## A unidade de tempo é a fatura, não o mês

Essa é a decisão da qual todo o resto decorre. A fatura fecha dia 18, então uma
compra de 20 de julho e uma de 5 de agosto entram na mesma fatura — e é por
fatura que o orçamento significa alguma coisa.

Na planilha isso era trabalho manual: copiar a aba, renomear, apagar os
lançamentos antigos, ajustar o texto do período e reescrever as referências
cruzadas na aba Resumo. Aqui é `pitagoras mes novo Set-26`, que herda o
orçamento do mês anterior e já lança as assinaturas recorrentes.

## Camadas

```
              ┌─────────────┐  ┌─────────────┐  ┌─────────────┐
   superfícies│status/waybar│  │    rofi     │  │   painel    │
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
                        ┌────────────┴─────────────────────────┐
   interoperabilidade   │ ods_import   ods_export   csv_import │──── .ods / .csv
                        └──────────────────────────────────────┘
```

As superfícies não têm lógica de domínio própria: o rofi chama
`pitagoras add --json`, o painel fala com `server.py` (que usa exatamente o
mesmo parser e as mesmas agregações que a CLI), e uma barra de status chama
`pitagoras status --json`. Um comportamento corrigido num lugar vale em
todas.

`pitagoras status --json` devolve o estado do mês de forma neutra — números
e um `estado` semântico (`good`/`warn`/`crit`/`vazio`/`oculto`), sem glifo
de fonte, sem markup e sem classe CSS de nenhum tema específico. É quem
consome esse JSON — hoje só `integrations/waybar/gastos-waybar.sh` — que
decide como desenhar. `pitagoras waybar` ainda existe como alias depreciado
(monta o mesmo JSON que antes, formatado para aquele tema específico de
waybar), mantido só até toda instalação ter migrado para `status`; ver
[decisoes.md](decisoes.md#12-núcleo-desacoplado-das-integrações-ambiente).

## Os módulos

| Módulo | Responsabilidade |
|---|---|
| `money.py` | centavos em `int`; parse de `"1.200,50"` e formatação pt-BR |
| `ciclo.py` | em que fatura uma compra cai; intervalos; carência do cartão |
| `parser.py` | linha livre → lançamento, com inferência de categoria |
| `juros.py` | taxa implícita (Newton-Raphson) e simulação de CDI |
| `db.py` | schema, migração e as agregações por mês/categoria |
| `indicadores.py` | séries do Banco Central (SGS) com cache no banco |
| `ods_import.py` | planilha → banco |
| `ods_export.py` | banco → planilha, com fórmulas vivas |
| `csv_import.py` | extrato bancário (Inter, Nubank) → banco |
| `cli.py` | todos os comandos |
| `server.py` | rotas do painel |
| `ui/index.html` | o painel |

## Modelo de dados

```
categoria ──┬── orcamento ────── ciclo ──── lancamento ──── resgate
            │                                │           (lancamento_id opcional)
            ├── assinatura ──────────────────┤
            └── parcelamento ─────────────────┘
```

- **`ciclo`** guarda `inicio` e `fim` próprios, em vez de derivar de uma regra
  global. Isso permite que o mês importado mantenha o intervalo exato da
  planilha enquanto os novos seguem a regra canônica. Ver
  [migracao.md](migracao.md#o-limite-do-mes).
- **`orcamento`** é por mês, não global: mudar a divisão em setembro não
  reescreve agosto.
- **`lancamento`** guarda `valor_cents` e `iof_cents` separados, porque a
  planilha separava — o IOF das compras em dólar entra no total mas é
  interessante ver sozinho.
- **`assinatura`** é cadastro indefinido; `lancar_assinaturas()` materializa
  os lançamentos de um mês e é idempotente, então dá para rodar de novo
  depois de cadastrar um serviço novo sem duplicar nada.
- **`parcelamento`** é uma assinatura com prazo: guarda `n_parcelas` e o
  `ciclo_inicial_id` onde a primeira parcela caiu. `registrar_parcelamento()`
  lança na hora todas as parcelas que já caberiam nos meses já existentes —
  inclusive fechados, se a compra for retroativa — para o total desses
  meses bater com a fatura de verdade; `lancar_parcelamentos()`, chamada de
  `pitagoras mes novo` do mesmo jeito que `lancar_assinaturas()`, materializa
  o resto uma parcela por mês novo e desativa o parcelamento sozinho
  quando a última sai. O progresso ("parcela 3 de 12") é sempre exibido como
  contagem simples de parcelas — é só rótulo de exibição; por baixo continua
  contado mês de fatura a mês de fatura, como todo o resto do sistema.
- **`resgate`** documenta uma retirada do investido; `lancamento_id` é opcional
  e liga o resgate a um gasto já lançado (ex: o jogo pago com o dinheiro do
  porquinho) — o gasto continua contando no orçamento do mês normalmente, o
  resgate só registra de onde saiu o dinheiro. `saldo_investido()` é sempre
  aportado (soma de `lancamento` na categoria investimento) menos resgatado,
  nunca um contador à parte que possa dessincronizar.

As agregações que na planilha eram `SUMIF` encadeados viraram um `GROUP BY` com
`LEFT JOIN` a partir de `categoria` — o join nessa direção é o que faz uma
categoria sem nenhum lançamento (Investimento, no mês importado) aparecer
zerada em vez de sumir do relatório.

## Importação de extrato bancário

`pitagoras importar extrato.csv` detecta o banco pelo cabeçalho (não pela
extensão), então o mesmo comando serve para Inter e Nubank sem flag. Nem todo
movimento do extrato é gasto: pagamento de fatura já foi contado lançamento a
lançamento na hora da compra, e entrada (Pix recebido, resgate) é o banco te
devolvendo dinheiro, não você gastando — os dois ficam de fora. Aplicação
financeira é a exceção que conta: sai da conta como as outras, mas vira gasto
na categoria "investimento". O extrato tem janela móvel (baixar de novo cobre
datas já importadas), então cada movimento é conferido contra o banco por
data + valor + nome antes de virar lançamento novo — rodar `importar` de novo
com o mesmo arquivo, ou um que se sobrepõe, não duplica. Ver a docstring de
`csv_import.py` para o detalhe de cada regra.

## API do painel

| Rota | O quê |
|---|---|
| `GET /api/estado[?mes=Ago-26]` | tudo que o painel precisa numa chamada |
| `POST /api/lancamento` | aceita `{linha}` (parser) ou os campos separados |
| `DELETE /api/lancamento/<id>` | remove |
| `POST /api/mes` | cria um mês novo; herda recebimento se não informado |
| `DELETE /api/mes/<rotulo>` | apaga um mês vazio |
| `POST /api/parcela` | comparação parcelar vs à vista (não grava nada) |
| `POST /api/resgate` | resgate do investido; pode quitar um lançamento específico |
| `GET /api/indicadores[?atualizar]` | CDI, Selic, IPCA |
| `GET /api/wallpaper[?arquivo=nome]` | serve o wallpaper efetivo (escolha manual, senão o do `hyprpaper.conf`), ou uma imagem específica da pasta de wallpapers |
| `GET /api/wallpapers` | lista as imagens disponíveis e qual está escolhida |
| `POST /api/wallpaper` | define `{arquivo}` como escolha manual; `{arquivo:""}` volta ao automático |

As rotas de escrita devolvem o estado inteiro junto com o resultado, então o
painel não precisa de uma segunda ida ao servidor para se atualizar.

## Navegação do painel

O painel é dividido em quatro abas em vez de um scroll único, porque um
dashboard é operado de relance: procurar informação rolando uma página longa é
o oposto disso.

| Aba | Conteúdo | Contador |
|---|---|---|
| Mês | total, medidores por categoria, gráfico de queima | categorias estouradas |
| Lançamentos | a tabela do mês, filtrável | nº de lançamentos |
| Assinaturas | recorrentes e peso no mês | nº de assinaturas |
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
