# Arquitetura

## A unidade de tempo é a fatura, não o mês

Essa é a decisão da qual todo o resto decorre. A fatura fecha dia 18, então uma
compra de 20 de julho e uma de 5 de agosto entram na mesma fatura — e é por
fatura que o orçamento significa alguma coisa.

Na planilha isso era trabalho manual: copiar a aba, renomear, apagar os
lançamentos antigos, ajustar o texto do período e reescrever as referências
cruzadas na aba Resumo. Aqui é `pitagoras mes novo Set-26`, que herda o
orçamento do mês anterior e já lança as assinaturas recorrentes.

## Conta e cartão contam em períodos diferentes

Cada lançamento tem um `meio`: `conta` (débito e Pix, sai do saldo na hora) ou
`cartao` (assinaturas, parcelas e a fatura do Nubank).

- **Conta:** conta no mês do calendário, ou a partir do dia em que o
  recebimento caiu (`pitagoras mes recebimento Nov-26 --data 05/11`). O mês da
  conta vai até o dia anterior ao próximo recebimento.
- **Cartão:** conta na fatura (fecha dia 18). A fatura que fecha em novembro
  entra em Nov-26, e é paga no mês seguinte.

O importador define o meio pela origem do arquivo: fatura do Nubank é cartão,
extrato do Inter é conta. No `add`, a palavra `cartao` na linha marca o
lançamento como cartão (`pitagoras add loja 50 lazer cartao`); sem ela, é conta.
Como o mês de cada lançamento é decidido na hora de gravar, os totais por mês
não mudaram: continuam somando por `ciclo_id`.

## Camadas

```
              ┌─────────────┐  ┌─────────────┐  ┌─────────────┐
   superfícies│status/waybar│  │    rofi     │  │   painel    │
              └──────┬──────┘  └──────┬──────┘  └──────┬──────┘
                     │                │                │ HTTP
                     └────────┬───────┘                │
                              ▼                        ▼
                        ┌──────────┐            ┌────────────┐
   entrada              │  cli/    │            │ server.py  │
                        └────┬─────┘            └─────┬──────┘
                             └──────────┬─────────────┘
                                        ▼
                                 ┌─────────────┐
   casos de uso                  │  acoes.py   │
                                 └──────┬──────┘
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
`pitagoras add --json`, o painel fala com `server.py`, e uma barra de status
chama `pitagoras status --json`. Um comportamento corrigido num lugar vale em
todas.

`cli/` e `server.py` só traduzem: argumentos ou JSON na entrada, texto ou
JSON na saída. Interpretar o que foi digitado, recusar o que não faz sentido
e gravar fica em `acoes.py`, que as duas chamam. Quando cada uma tinha a sua
cópia, elas divergiram: o painel ignorava `cartao` na linha e gravava o gasto
como conta. Hoje passam por lá lançar uma linha e criar um mês; o resto migra
conforme for mexido.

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
| `print_import.py` | prints do extrato do app do banco → lançamentos |
| `reincidencia.py` | reconhece um nome que já apareceu e propõe a categoria dele |
| `classificar.py` | numa fatura, separa assinatura de gasto comum |
| `pluggy.py` | cliente do Meu Pluggy (Open Finance), só leitura |
| `comparar.py` | casa as transações da Pluggy com o que já está lançado |
| `sincronizar.py` | traz da Pluggy o que falta, sem duplicar; recebimento pelas entradas de renda |
| `relatorio.py` | evolução: últimos meses fechados contra os anteriores |
| `projecao.py` | quanto o mês deve fechar, no ritmo dos meses anteriores |
| `orcamento.py` | orçado x real dos últimos meses, divisão sugerida e ajuste |
| `recorrencia.py` | acha no cartão cobranças mensais que ainda não são assinatura |
| `config.py` | caminhos (XDG) e constantes: fechamento, vencimento, porta |
| `acoes.py` | casos de uso comuns à CLI e ao painel (lançar, criar mês) |
| `cli/` | os comandos: um módulo por grupo (`lancamentos`, `meses`, `importar`, `openfinance`...), cada um registra os próprios subcomandos; `__init__` monta o parser |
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

- **`lancamento`** também guarda de onde veio e por onde saiu: `meio`
  (`conta` ou `cartao`, que decide o período em que conta, ver acima),
  `origem` (`manual`, `extrato`, `pluggy`...), `banco`, `pluggy_id` (a
  transação que o criou ou o confirmou, para não duplicar) e `grupo` (o tipo
  de gasto que o banco informa). `aplicado_cents` guarda o valor original de
  uma aplicação que resgates abateram.
- **`entrada_banco`** são as entradas das fontes de renda vindas da Pluggy; a
  soma delas no período da conta é o recebimento do mês (salvo
  `ciclo.recebimento_manual`, quando o valor foi digitado).
- **`resgate_banco`** são os resgates que o banco informa. Não viram
  lançamento: abatem as aplicações anteriores.
- **`fatura`** guarda o total de cada fatura importada, para reconhecer o
  pagamento dela no extrato da conta.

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

## Fatura do cartão: assinatura x gasto

`pitagoras importar fatura.csv` aceita a fatura do cartão Nubank (`date,title,amount`).
Cada linha é classificada por `gastos/classificar.py` antes de virar lançamento:

| Tipo | Regra | O que acontece |
|---|---|---|
| assinatura | o título contém o nome de uma assinatura cadastrada (sem acento, espaço ou pontuação; nome com menos de 4 letras é ignorado) | **concilia** com o lançamento do mês, em vez de criar outro. Lançamento que já existia não é alterado: a diferença de dia, valor ou IOF só aparece no relatório. Se o mês não tinha o lançamento, ele é criado com os dados reais |
| parcela | `... - Parcela n/m` | não importa: compra parcelada não é gasto novo (cadastre com `pitagoras parcelamento`) |
| IOF | `IOF de compra internacional` | anexado à compra do mesmo dia cujo valor é ~3,5% dele |
| pagamento | `Pagamento recebido` | ignorado |
| gasto | o resto | lançado, com categoria sugerida pelo histórico; sem sugestão, fica na lista "sem categoria" |

Assinatura cadastrada sem cobrança na fatura é listada como tal e continua com o valor
cadastrado. `--simular` mostra tudo isso sem gravar nada. Uma segunda cobrança da mesma
assinatura no mesmo mês vira gasto comum.

### Repetidos

Vale para qualquer extrato (`.csv` ou `.pdf`). A importação só insere, nunca altera um
lançamento que já existia.

- Um movimento é repetido quando já há um lançamento com a **mesma data e valor**, mesmo
  com outro nome (print, PDF, CSV e `add` escrevem o mesmo lugar de jeitos diferentes).
- O casamento é **um para um**: duas compras iguais no mesmo dia pedem dois lançamentos.
  Quando há mais de um candidato, o de nome igual tem preferência.
- Compra no cartão não casa com lançamento vindo do extrato da conta, e vice-versa.
  Lançamento à mão ou de print casa com os dois.
- Data diferente não casa. Um lançamento à mão com data aproximada não é reconhecido,
  então confira com `--simular` ao importar um período que foi lançado à mão.

### Pagamento da fatura na conta

O pagamento da fatura não é gasto: as compras já foram lançadas uma a uma. No PDF do
Inter e no extrato da conta Nubank o próprio texto identifica o pagamento. No CSV do
Inter ele é só um Pix com o nome do titular, então é reconhecido pelo valor:

1. importar a fatura do cartão guarda o total dela (tabela `fatura`);
2. ao importar a conta, um Pix entre 10 dias antes e 7 dias depois do vencimento, com
   valor a até 1% do total (mínimo de R$ 5,00), é tratado como o pagamento.

É no máximo um Pix por fatura (o de valor mais próximo), e o relatório sempre mostra
qual foi, para lançar à mão se for um gasto de verdade. Importe a fatura **antes** do
extrato da conta. Pagamento dividido em dois ou mais Pix não é reconhecido.

### Nomes que já apareceram

`gastos/reincidencia.py` compara o nome de cada gasto novo com o histórico, ignorando
acento, caixa, espaço, pontuação e o "Bra" do fim, e aceitando que um nome seja o começo
do outro (a partir de 6 caracteres). A categoria proposta é a mais usada para aquele nome.

Antes de usar, pergunta: "«nome» encontrado. Deseja adicionar na mesma categoria?"

- **CLI:** uma pergunta por nome no `pitagoras importar`. Responder "não" permite trocar a
  categoria ou deixar de lançar. Sem terminal, com `--json`, `--simular` ou
  `--sem-perguntar` não há pergunta.
- **Painel:** botões sim e não na linha, nas caixas de extrato e de prints, mais "sim para
  todos os encontrados". O botão de confirmar espera todas as respostas.

O `pitagoras add` continua inferindo a categoria sem perguntar.

### Importar extrato pelo painel

O botão **📥 extrato** do painel aceita `.csv` ou `.pdf` (Inter, Nubank conta e cartão). O
arquivo é lido sem gravar nada (`/api/extrato/ler`, com rollback) e abre uma caixa com
rolagem listando todos os gastos que entrariam, só com data, nome e valor. A categoria
que o histórico sugeriu já vem preenchida (com a tag "sugerida"); as demais ficam em
branco e o botão só habilita quando todas as linhas marcadas têm categoria. Dá para
desmarcar linhas. Ao confirmar (`/api/extrato/aplicar`) o arquivo é reenviado com as
categorias escolhidas e as linhas puladas. As assinaturas da fatura são conciliadas na
mesma hora.

## Projeção do fechamento

`projecao.projetar` estima quanto o mês fecha: o que já está lançado, mais o
ritmo diário do gasto **variável** dos 3 meses anteriores vezes os dias que
faltam. Assinaturas e parcelas (`assinatura_id`, `parcelamento_id` ou nome
terminado em "n/t") são fixas: já estão lançadas, então não ganham ritmo.
Conta e cartão são projetados cada um no seu período, por categoria, e o total
é a soma das categorias.

O ritmo é o dos meses anteriores porque, testado nos meses fechados, o do
próprio mês errava o dobro (30% contra 14% de erro médio) e sempre para cima: o
gasto variável se concentra no começo do período. Sem histórico, usa o ritmo
do mês (`base: "mes"`); sem dia faltando, a projeção é o próprio gasto
(`base: "encerrado"`).

A projeção aparece em `status --json` (`projecao`, `vao_estourar` e
`projecao_*` em cada categoria), no tooltip da Waybar e no painel (a barra
apagada por baixo de cada categoria). Fica em campos à parte de propósito:
o `estado`, que colore a barra, continua sendo só o que já aconteceu.

## Ajuste do orçamento

A divisão de cada mês soma 100% do recebimento e o mês novo herda a do
anterior. `pitagoras orcamento` compara essa divisão com a fatia real de cada
categoria nos últimos 3 meses fechados e completos (o mesmo critério do
relatório) e sugere uma divisão: cada categoria com o que se gasta nela, e o
que sobra para Investimento. Se o gasto médio passa do recebimento, nenhuma
divisão fecha; em vez de uma sugestão, a resposta diz quanto falta cortar por
mês.

Nada muda sozinho. `orcamento definir <categoria> <pct>` muda uma categoria e
`orcamento aplicar` usa a divisão sugerida, sempre do mês escolhido em diante:
os meses anteriores guardam a divisão que valia neles.

## Sincronização com os bancos (Open Finance)

`pitagoras sincronizar` traz os gastos do Meu Pluggy em três etapas, dentro de
uma transação só (com `--simular`, nada fica):

1. **Reconhecer** o que já está lançado. `comparar.py` casa cada saída da
   Pluggy com um lançamento existente, em passadas da mais exigente (mesmo
   valor, mesmo dia) para a mais solta: alguns dias de folga, assinatura pelo
   nome dentro do ciclo e, para o que foi lançado à mão, até uma folga longa.
   O reconhecido só ganha `banco` e `pluggy_id`.
2. **Deixar de fora** o que não é gasto novo: agendamento no futuro,
   pendente que repete um já lançado, crédito contratado no cartão e Pix para
   o próprio titular.
3. **Gravar** o resto pelo mesmo caminho do extrato em arquivo
   (`csv_import`), com as mesmas regras de pagamento de fatura, aplicação,
   IOF e categoria pelo histórico.

Por isso a ordem das fontes não importa: um extrato importado antes, um
print ou um lançamento à mão são reconhecidos e não duplicam.

A janela vai da última sincronização até hoje, com 10 dias de folga para o
que a Pluggy demorou a mostrar. Um gasto deixado sem categoria segura essa
data, então volta a ser proposto até ser decidido. O timer diário
(`integrations/pluggy/`) roda `sincronizar --automatico`: sem perguntas, avisa
por notificação, e não roda antes da primeira sincronização feita à mão, que é
onde as categorias dos nomes novos são decididas.

Na mesma passada, as entradas das fontes de renda (`"renda"` em
`pluggy.json`) recalculam o recebimento de cada mês, e os resgates abatem as
aplicações (a reserva que rende até o dia da fatura não é investimento).

## Backup

`db.sessao` faz uma cópia do banco na primeira vez que é aberta em cada dia,
em `backups/` ao lado do banco (`gastos-diario-AAAAMMDD.db`). A Waybar abre
uma sessão a cada 5 minutos, então a cópia sai mesmo sem ninguém usar o
programa. Ficam as 14 mais recentes (`db.DIARIOS_MANTIDOS`).

- A cópia sai **antes** de `migrar`: se uma migração der errado, a do dia
  ainda tem o schema anterior.
- Usa a API de backup do SQLite (pega também o que está no WAL) e escreve num
  temporário antes de renomear, para nunca deixar uma cópia pela metade.
- Banco vazio não gera cópia, e uma falha no backup nunca impede de usar o
  programa.
- `db.fazer_backup(con, rotulo)` faz uma cópia avulsa antes de uma operação
  grande (`sincronizar --substituir` usa). A rotação nunca apaga essas, nem
  qualquer outro arquivo da pasta que não seja diário.

Para restaurar: feche o painel, copie a cópia escolhida por cima de
`gastos.db` e apague `gastos.db-wal` e `gastos.db-shm`.
