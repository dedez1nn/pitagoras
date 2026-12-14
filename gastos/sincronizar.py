"""Traz para o Pitágoras os gastos das contas conectadas no Meu Pluggy.

Em três etapas, todas dentro da mesma transação do banco (com --simular, nada
fica gravado):

1. Reconhecer o que já está lançado. A comparação (comparar.py) casa cada
   saída da Pluggy com um lançamento existente, inclusive os lançados à mão
   dias depois da compra. O lançamento reconhecido ganha o banco e o id da
   Pluggy, e nada mais nele muda. Por isso uma sincronização refeita, ou um
   extrato importado antes por CSV, PDF ou print, não duplica.

2. Separar o que não é gasto novo:
   - data no futuro (agendamento ainda não pago)
   - pendente que repete um já lançado (a Pluggy às vezes mantém a previsão
     de uma parcela depois que ela cai de verdade)
   - crédito contratado no cartão (limite convertido em saldo, renegociação):
     o dinheiro vai para a conta e o gasto aparece lá
   - Pix ou transferência de R$ 100 ou mais para o próprio titular (pagar a
     fatura de outro banco, mover dinheiro entre contas suas). Abaixo de
     R$ 100 entra como gasto.

3. O resto segue pelo mesmo caminho do extrato em arquivo (csv_import):
   conta corrente por `importar_conta` e cartão por `importar_cartao`, com as
   mesmas regras de pagamento de fatura, aplicação, assinatura, parcela, IOF e
   categoria pelo histórico. O lançamento novo sai com origem "pluggy", banco
   e o id da transação.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import ciclo as ciclo_mod
from . import comparar, db, reincidencia
from .csv_import import Movimento, RelatorioImportacao, importar_cartao, importar_conta
from . import pluggy as pluggy_mod
from .pluggy import Conta, Leitura, Transacao

# prefixos que o banco põe antes do nome de quem recebeu
_PREFIXOS = re.compile(
    r"^(compra no d[ée]bito|pix enviado|pix recebido|transfer[êe]ncia enviada pelo pix|"
    r"pagamento efetuado|d[ée]bito autom[áa]tico)\s*[-|:]\s*", re.IGNORECASE)
_ESTABELECIMENTO = re.compile(r"^no estabelecimento\s+", re.IGNORECASE)

# categoria da Pluggy -> categoria do Pitágoras. Vale por último: antes vêm a
# categoria que você já deu ao mesmo gasto, o histórico e as palavras-chave,
# porque a da Pluggy erra em casos que importam (Steam vem como "Leisure",
# Pagseguro como "Insurance", Proton como "Electronics").
MAPA_PLUGGY = {
    "Investments": "investimento", "Fixed income": "investimento", "Variable income": "investimento",
    "Bookstore": "educacao", "Education": "educacao", "School": "educacao", "University": "educacao",
    "Digital services": "assinaturas", "Internet": "assinaturas", "Video streaming": "assinaturas",
    "Music streaming": "assinaturas",
    "Gaming": "jogos",
}
CATEGORIA_PADRAO = "lazer"
_PALAVRAS = [
    (re.compile(r"steam|\bgog\b|gog sp|nuuvem|epic games|playstation|xbox|nintendo|riot|"
                r"pagseguro|pay2all|paymentwall", re.IGNORECASE), "jogos"),
    (re.compile(r"aplica[cç][ãa]o|transferido para invest|caixinha|\bcdb\b|tesouro", re.IGNORECASE),
     "investimento"),
]

# categoria da Pluggy -> grupo (coluna lancamento.grupo), para o relatório de
# evolução: mais fino que as categorias do orçamento, mas agrupado o bastante
# para um mês ter volume em cada um
GRUPOS = {
    "Eating out": "Comer fora", "Food delivery": "Comer fora", "Food and drinks": "Comer fora",
    "Groceries": "Mercado",
    "Shopping": "Compras", "Clothing": "Compras", "Office supplies": "Compras",
    "Electronics": "Eletrônicos",
    "Digital services": "Serviços digitais", "Internet": "Serviços digitais",
    "Video streaming": "Serviços digitais", "Music streaming": "Serviços digitais",
    "Gaming": "Jogos", "Leisure": "Jogos",
    "Cinema, theater and concerts": "Passeios e eventos", "Tickets": "Passeios e eventos",
    "Travel": "Viagem",
    "Taxi and ride-hailing": "Transporte", "Gas stations": "Transporte",
    "Public transportation": "Transporte", "Parking": "Transporte",
    "Healthcare": "Saúde", "Pharmacy": "Saúde", "Gyms and fitness centers": "Saúde",
    "Pet supplies and vet": "Pet",
    "Bookstore": "Educação", "Education": "Educação",
    "Investments": "Investimento", "Fixed income": "Investimento", "Variable income": "Investimento",
    "Transfer - PIX": "Pix para pessoas", "Third party transfers": "Pix para pessoas",
    "Transfers": "Pix para pessoas",
    "Services": "Serviços", "Insurance": "Serviços", "Entrepreneurial activities": "Serviços",
    "Tax on financial operations": "Juros e tarifas", "Interests charged": "Juros e tarifas",
    "Late payment and overdraft costs": "Juros e tarifas", "Bank fees": "Juros e tarifas",
    "Donations": "Doações",
}
GRUPO_PADRAO = "Outros"


def grupo_de(t: Transacao) -> str:
    return GRUPOS.get(t.categoria, GRUPO_PADRAO)


_RESGATE = re.compile(r"^\s*resgate\b", re.IGNORECASE)


def guardar_resgates(con, leitura: Leitura) -> int:
    n = 0
    for conta in leitura.contas:
        for t in conta.transacoes:
            if conta.tipo == "conta" and t.valor_cents > 0 and t.id and _RESGATE.search(t.descricao):
                n += con.execute("""INSERT OR IGNORE INTO resgate_banco (pluggy_id, data, valor_cents, descricao)
                                    VALUES (?,?,?,?)""", (t.id, t.data, t.valor_cents, t.descricao)).rowcount
    return n


def abater_resgates(con) -> dict:
    """Dinheiro aplicado que volta (resgate) não ficou investido: no seu caso,
    é a reserva que rende no CDB até o dia de pagar a fatura, e o que ela paga
    já está lançado como compra. Sem abater, contaria duas vezes.

    Cada resgate abate da aplicação mais recente até a data dele (e das
    anteriores, se passar). A aplicação fica valendo o que sobrou;
    aplicado_cents guarda o valor original. Recalcula do zero, então rodar de
    novo dá o mesmo resultado e um resgate que chega depois corrige o mês da
    aplicação. O que o resgate trouxer além do aplicado é rendimento: ignorado."""
    con.execute("""UPDATE lancamento SET valor_cents = aplicado_cents, aplicado_cents = NULL
                   WHERE aplicado_cents IS NOT NULL""")
    aplic = [dict(r) for r in con.execute(
        """SELECT id, data, valor_cents FROM lancamento
           WHERE categoria_id = 'investimento' AND nome LIKE 'Aplica%' AND pluggy_id IS NOT NULL
           ORDER BY data, id""")]
    resto = {a["id"]: a["valor_cents"] for a in aplic}
    abatido = rendimento = 0
    for r in con.execute("SELECT data, valor_cents FROM resgate_banco ORDER BY data, pluggy_id"):
        falta = r["valor_cents"]
        for a in reversed([a for a in aplic if a["data"] <= r["data"]]):
            if falta <= 0:
                break
            tira = min(falta, resto[a["id"]])
            resto[a["id"]] -= tira
            falta -= tira
            abatido += tira
        rendimento += falta
    for a in aplic:
        if resto[a["id"]] != a["valor_cents"]:
            con.execute("UPDATE lancamento SET aplicado_cents = valor_cents, valor_cents = ? WHERE id = ?",
                        (resto[a["id"]], a["id"]))
    return {"aplicado_cents": sum(a["valor_cents"] for a in aplic), "voltou_cents": abatido,
            "ficou_cents": sum(resto.values()), "rendimento_cents": rendimento}


def rotulo_da_fatura(t: Transacao) -> str:
    """Mês (fatura) em que uma compra no cartão conta. Vale o que o banco
    informa (t.fatura: vencimento); sem isso, o dia do fechamento. Parcela
    futura que o banco já mostra na data da compra (o Inter mostra a 2/2 junto
    da 1/2) vai para a fatura dela, n-1 meses depois."""
    if t.fatura:
        venc = date.fromisoformat(t.fatura)
        rot = ciclo_mod.rotulo_de(venc.year, venc.month)
    else:
        rot = ciclo_mod.rotulo_para_data(date.fromisoformat(t.data))
    if t.parcela and t.compra == t.data:
        for _ in range(int(t.parcela.split("/")[0]) - 1):
            rot = ciclo_mod.proximo_rotulo(rot)
    return rot


def ajustar_faturas(con, leitura: Leitura) -> int:
    """Põe cada compra do cartão vinda da Pluggy no mês da fatura em que ela
    cai de verdade (ver rotulo_da_fatura). A data da compra não muda."""
    n = 0
    for conta in leitura.contas:
        if conta.tipo != "cartao":
            continue
        for t in conta.transacoes:
            if not t.id:
                continue
            l = con.execute("""SELECT l.id, c.rotulo FROM lancamento l JOIN ciclo c ON c.id = l.ciclo_id
                               WHERE l.pluggy_id = ?""", (t.id,)).fetchone()
            alvo = rotulo_da_fatura(t)
            if l and l["rotulo"] != alvo:
                mes = db.garantir_mes_por_rotulo(con, alvo)
                con.execute("UPDATE lancamento SET ciclo_id = ? WHERE id = ?", (mes["id"], l["id"]))
                n += 1
    return n


def guardar_entradas(con, leitura: Leitura, fontes: list[str]) -> int:
    """Guarda as entradas na conta vindas das fontes de renda (pluggy.json,
    "renda"). Pix para você mesmo, resgate e estorno não são de fonte."""
    chaves = [comparar._chave(f) for f in fontes if len(comparar._chave(f)) >= 3]
    n = 0
    for conta in leitura.contas:
        if conta.tipo != "conta":
            continue
        for t in conta.transacoes:
            if t.valor_cents > 0 and t.id and any(k in comparar._chave(t.descricao) for k in chaves):
                n += con.execute("""INSERT OR IGNORE INTO entrada_banco (pluggy_id, data, valor_cents, descricao, banco)
                                    VALUES (?,?,?,?,?)""",
                                 (t.id, t.data, t.valor_cents, t.descricao, conta.banco)).rowcount
    return n


def atualizar_recebimentos(con) -> list[tuple[str, int, int]]:
    """Recebimento de cada mês = soma das entradas de renda no período da
    conta dele (o mesmo critério do débito), ou no mês escolhido para ela
    (adiantamento: `mes recebimento <mês> --incluir <data>`). Os limites de cada categoria são
    porcentagem do recebimento, então se ajustam junto. Mês com recebimento
    digitado (recebimento_manual) ou sem nenhuma entrada fica como está.
    Devolve [(mês, antes, depois)] do que mudou."""
    soma: dict[str, int] = {}
    for r in con.execute("SELECT data, valor_cents, rotulo FROM entrada_banco"):
        rot = r["rotulo"] or db.rotulo_conta_para_data(con, date.fromisoformat(r["data"]))
        soma[rot] = soma.get(rot, 0) + r["valor_cents"]
    mudou = []
    for c in con.execute("SELECT id, rotulo, recebimento_cents FROM ciclo WHERE recebimento_manual = 0").fetchall():
        novo = soma.get(c["rotulo"])
        if novo and novo != c["recebimento_cents"]:
            con.execute("UPDATE ciclo SET recebimento_cents = ? WHERE id = ?", (novo, c["id"]))
            mudou.append((c["rotulo"], c["recebimento_cents"], novo))
    return mudou


def marcar_grupos(con, leitura: Leitura) -> int:
    """Põe o grupo nos lançamentos que vieram ou foram reconhecidos pela
    Pluggy e ainda não têm. Não muda o que já tem grupo."""
    n = 0
    for conta in leitura.contas:
        for t in conta.transacoes:
            if t.id:
                n += con.execute("UPDATE lancamento SET grupo = ? WHERE pluggy_id = ? AND grupo IS NULL",
                                 (grupo_de(t), t.id)).rowcount
    return n


# pendente "fantasma": a mesma compra já lançada até tantos dias antes ou depois
_JANELA_PENDENTE = 20


class Categorizador:
    """Escolhe a categoria de cada gasto novo, nesta ordem:

    1. a que você deu ao mesmo gasto (só na substituição: o lançamento antigo
       que a comparação casou com esta transação)
    2. a do histórico para o mesmo nome (reincidencia.Historico)
    3. palavra-chave (_PALAVRAS)
    4. a categoria da Pluggy pelo MAPA_PLUGGY, e por fim CATEGORIA_PADRAO

    Montado antes de qualquer gravação: o histórico é o retrato do banco nesse
    momento (na substituição, o dos lançamentos que vão ser trocados)."""

    def __init__(self, con, herdadas: dict[str, str] | None = None):
        self.validas = {r["id"] for r in con.execute("SELECT id FROM categoria WHERE ativa = 1")}
        self.historico = reincidencia.Historico(con)
        self.herdadas = herdadas or {}
        self.origem: dict[str, int] = {}   # quantos por regra, para o relatório

    def _valida(self, cat: str | None) -> str | None:
        return cat if cat in self.validas else None

    def para(self, t: Transacao, nome: str) -> str:
        achado = self.historico.procurar(nome)
        for regra, cat in (
            ("sua escolha", self.herdadas.get(t.id)),
            ("histórico", achado.categoria if achado else None),
            ("palavra-chave", next((c for r, c in _PALAVRAS if r.search(f"{t.descricao} {t.bruta}")), None)),
            ("categoria da Pluggy", MAPA_PLUGGY.get(t.categoria)),
        ):
            if self._valida(cat):
                self.origem[regra] = self.origem.get(regra, 0) + 1
                return cat
        self.origem["padrão"] = self.origem.get("padrão", 0) + 1
        return CATEGORIA_PADRAO if CATEGORIA_PADRAO in self.validas else next(iter(sorted(self.validas)))


@dataclass
class Plano:
    desde: str
    ate: str
    reconhecidos: int = 0                                    # já estavam no Pitágoras
    descartados: dict[str, list[dict]] = field(default_factory=dict)
    conta: list[Movimento] = field(default_factory=list)
    cartao: list[Movimento] = field(default_factory=list)
    leitura: Leitura | None = None                           # para marcar os grupos depois de gravar


@dataclass
class Resultado:
    plano: Plano
    conta: RelatorioImportacao | None = None
    cartao: RelatorioImportacao | None = None

    def relatorios(self) -> list[RelatorioImportacao]:
        return [r for r in (self.conta, self.cartao) if r]


def nome_limpo(descricao: str) -> str:
    """"Compra no débito - No estabelecimento PADARIA AVENIDA" -> "Padaria Avenida".
    O nome curto é o que o histórico de categorias reconhece."""
    nome = _ESTABELECIMENTO.sub("", _PREFIXOS.sub("", descricao.strip()))
    nome = re.sub(r"\s+(bra|br)$", "", nome, flags=re.IGNORECASE)   # cidade/país do adquirente
    nome = " ".join(nome.split())
    letras = [c for c in nome if c.isalpha()]
    if letras and all(c.isupper() for c in letras):
        nome = nome.title()
    return nome or descricao


def _fantasma(t: Transacao, conta: Conta) -> bool:
    if t.status != "PENDING":
        return False
    alvo = comparar._chave(re.sub(r"\s*\d+/\d+\s*$", "", t.descricao))
    d = date.fromisoformat(t.data)
    for u in conta.transacoes:
        if u is t or u.status != "POSTED" or u.parcela != t.parcela:
            continue
        if abs(u.valor_cents - t.valor_cents) > 2:
            continue
        if abs((date.fromisoformat(u.data) - d).days) > _JANELA_PENDENTE:
            continue
        if comparar._chave(re.sub(r"\s*\d+/\d+\s*$", "", u.descricao)) == alvo:
            return True
    return False


_IOF = re.compile(r"^\s*iof\b", re.IGNORECASE)


def _compra_do_iof(t: Transacao, conta: Conta) -> Transacao | None:
    """A compra internacional a que um IOF pertence: no mesmo dia ou até dois
    antes, a de valor mais próximo de 3,5% (ou 6,38%) do IOF. O próprio texto
    às vezes diz qual é: 'IOF de "Openai *Chatgpt Subscr"'."""
    d = date.fromisoformat(t.data)
    citado = re.search(r'"(.+)"', t.descricao)
    candidatas = [u for u in conta.transacoes
                  if u.valor_cents < 0 and not _IOF.search(u.descricao)
                  and 0 <= (d - date.fromisoformat(u.data)).days <= 2]
    if citado:
        nomeadas = [u for u in candidatas if comparar._chave(citado.group(1)) in comparar._chave(u.descricao)]
        candidatas = nomeadas or candidatas
    if not candidatas:
        return None

    def erro(u: Transacao) -> float:
        taxa = t.valor_cents / u.valor_cents
        return min(abs(taxa - 0.035), abs(taxa - 0.0638))

    melhor = min(candidatas, key=erro)
    return melhor if erro(melhor) < 0.02 else None


def _movimento(t: Transacao, conta: Conta, cat: Categorizador | None = None) -> Movimento:
    """No sinal do importador (negativo = saída). Parcela entra como gasto do
    mês em que cai na fatura, com o "n/t" no nome: com a Pluggy como fonte, os
    parcelamentos cadastrados no Pitágoras ficam desativados (ver substituir)."""
    base = nome_limpo(re.sub(r"\s*\d+/\d+\s*$", "", t.descricao) if t.parcela else t.descricao)
    nome = f"{base} {t.parcela}" if t.parcela else base
    mov = Movimento(data=date.fromisoformat(t.data), nome=nome, valor_cents=t.valor_cents,
                    origem_txt=f"{t.operacao} {t.bruta} {t.descricao}".strip(),
                    banco=conta.banco, pluggy_id=t.id or None)
    if cat and t.valor_cents < 0:
        mov.categoria_sugerida = cat.para(t, base)
    return mov


def _ja_lancados(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT pluggy_id FROM lancamento WHERE pluggy_id IS NOT NULL")}


def preparar(con, leitura: Leitura, desde: date, ate: date, cat: Categorizador | None = None) -> Plano:
    """Etapas 1 e 2. Grava só a marcação de banco e id nos reconhecidos."""
    plano = Plano(desde=desde.isoformat(), ate=ate.isoformat(), leitura=leitura)
    cat = cat or Categorizador(con)

    comp = comparar.comparar(leitura, con, desde, ate)
    for par in comp.pares:
        p, l = par["pluggy"], par["pitagoras"]
        con.execute("""UPDATE lancamento SET banco = COALESCE(banco, ?),
                       pluggy_id = COALESCE(pluggy_id, ?) WHERE id = ?
                         AND NOT EXISTS (SELECT 1 FROM lancamento WHERE pluggy_id = ?)""",
                    (p.banco, p.id or None, int(l.id), p.id or None))
    reconhecidos = {par["pluggy"].id for par in comp.pares if par["pluggy"].id}
    ja = _ja_lancados(con)
    donos = comparar.titulares(leitura)
    hoje = date.today()

    def descartar(motivo: str, t: Transacao, conta: Conta) -> None:
        plano.descartados.setdefault(motivo, []).append(
            {"data": t.data, "descricao": t.descricao, "valor_cents": -t.valor_cents, "banco": conta.banco})

    for conta in leitura.contas:
        for t in sorted(conta.transacoes, key=lambda t: t.data):
            if not (plano.desde <= t.data <= plano.ate):
                continue
            if t.id and (t.id in reconhecidos or t.id in ja):
                plano.reconhecidos += t.valor_cents < 0
                continue
            if t.valor_cents < 0:   # entrada não é descartada aqui: o importador conta como ignorada
                if date.fromisoformat(t.data) > hoje:
                    descartar("agendado para o futuro", t, conta)
                    continue
                if _fantasma(t, conta):
                    descartar("pendente repetido (a compra já caiu)", t, conta)
                    continue
                if conta.tipo == "cartao" and _IOF.search(t.descricao):
                    compra = _compra_do_iof(t, conta)
                    if compra and (compra.id in reconhecidos or compra.id in ja):
                        # no Pitágoras o IOF já vai junto da compra (iof_cents)
                        descartar("IOF de compra já lançada", t, conta)
                        continue
                    if compra:   # mesma data da compra para o classificador anexar
                        mov = _movimento(t, conta, cat)
                        mov.data = date.fromisoformat(compra.data)
                        plano.cartao.append(mov)
                        continue
                if conta.tipo == "cartao" and t.operacao == "OPERACOES_CREDITO_CONTRATADAS_CARTAO":
                    descartar("crédito contratado no cartão", t, conta)
                    continue
                if conta.tipo == "conta" and comparar.transferencia_propria(t.descricao, t.valor_cents, donos):
                    descartar("transferência para você mesmo", t, conta)
                    continue
            (plano.cartao if conta.tipo == "cartao" else plano.conta).append(_movimento(t, conta, cat))
    return plano


def gravar(con, plano: Plano, categorias: dict | None = None, ignorar: set | None = None) -> Resultado:
    """Etapa 3."""
    res = Resultado(plano)
    if plano.conta:
        res.conta = importar_conta(con, "pluggy-conta", plano.conta, categorias, ignorar)
    if plano.cartao:
        res.cartao = importar_cartao(con, "pluggy-cartao", plano.cartao, categorias, ignorar)
    if plano.leitura:
        marcar_grupos(con, plano.leitura)
        ajustar_faturas(con, plano.leitura)
        guardar_resgates(con, plano.leitura)
        abater_resgates(con)
        try:
            fontes = pluggy_mod.fontes_renda()
        except Exception:   # noqa: BLE001 - sem configuração, segue sem recebimento automático
            fontes = []
        if fontes:
            guardar_entradas(con, plano.leitura, fontes)
            atualizar_recebimentos(con)
    return res


def janela_padrao(con, ate: date) -> date:
    """Desde a última sincronização, com 10 dias de folga para pegar o que a
    Pluggy demorou a mostrar. Na primeira vez, desde o primeiro lançamento."""
    ultima = con.execute("SELECT valor FROM config WHERE chave = 'pluggy_ultima'").fetchone()
    if ultima:
        return date.fromisoformat(ultima[0]) - timedelta(days=10)
    primeiro = con.execute("SELECT MIN(data) FROM lancamento").fetchone()[0]
    return date.fromisoformat(primeiro) if primeiro else ate - timedelta(days=30)


def registrar(con, ate: date, res: Resultado | None = None) -> None:
    """Guarda até onde a sincronização foi. Um gasto que ficou sem categoria
    (para decidir depois) segura essa data: a próxima janela ainda começa
    nele, então ele volta a ser proposto até ser decidido."""
    pendentes = [date.fromisoformat(i["data"]) for r in (res.relatorios() if res else [])
                 for i in r.sem_categoria]
    marca = min([ate] + [d + timedelta(days=10) for d in pendentes])
    for chave, valor in (("pluggy_ultima", marca.isoformat()), ("pluggy_pendentes", str(len(pendentes)))):
        con.execute("""INSERT INTO config (chave, valor) VALUES (?, ?)
                       ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor""", (chave, valor))


def pendentes(con) -> int:
    """Quantos gastos a última sincronização deixou sem categoria. Eles não
    ficam gravados (voltam na próxima janela), então só a contagem é guardada,
    para a barra e o painel avisarem que há o que decidir."""
    r = con.execute("SELECT valor FROM config WHERE chave = 'pluggy_pendentes'").fetchone()
    return int(r["valor"]) if r else 0


def relatorio_unico(res: Resultado) -> dict:
    """Conta e cartão num relatório só, no formato do RelatorioImportacao, que
    é o que a caixa de revisão do painel já sabe mostrar. Mais o que só a
    sincronização tem: quantos já estavam lançados e o que ficou de fora."""
    rels = res.relatorios()
    soma = lambda campo: sum(getattr(r, campo) for r in rels)        # noqa: E731
    junta = lambda campo: [i for r in rels for i in getattr(r, campo)]  # noqa: E731
    return {
        "formato": "pluggy", "lidos": soma("lidos"), "inseridos": soma("inseridos"),
        "duplicados": soma("duplicados"), "ignorados_entrada": soma("ignorados_entrada"),
        "ignorados_fatura": soma("ignorados_fatura"), "ignorados_usuario": soma("ignorados_usuario"),
        "iofs_anexados": soma("iofs_anexados"),
        "sem_categoria": junta("sem_categoria"), "novos": junta("novos"),
        "assinaturas": junta("assinaturas"), "assinaturas_sem_cobranca": junta("assinaturas_sem_cobranca"),
        "parcelas": junta("parcelas"), "pagamentos_fatura": junta("pagamentos_fatura"), "fatura": None,
        "desde": res.plano.desde, "ate": res.plano.ate, "reconhecidos": res.plano.reconhecidos,
        "descartados": {m: {"n": len(v), "total_cents": sum(i["valor_cents"] for i in v)}
                        for m, v in res.plano.descartados.items()},
    }


def executar(con, desde: date | None = None, ate: date | None = None,
             categorias: dict | None = None, ignorar: set | None = None) -> tuple[Resultado, list[str]]:
    """Lê a Pluggy e grava (dentro da transação de `con`, sem commit). Devolve
    o resultado e os avisos da Pluggy. Levanta pluggy.PluggyErro."""
    from . import pluggy
    ate = ate or date.today()
    desde = desde or janela_padrao(con, ate)
    leitura = pluggy.ler(pluggy.Cliente(*pluggy.credenciais()), pluggy.itens_configurados(), desde, ate)
    return gravar(con, preparar(con, leitura, desde, ate), categorias, ignorar), leitura.avisos


@dataclass
class Substituicao:
    removidos: int
    parcelamentos_desativados: int
    previsoes_removidas: int
    resultado: Resultado
    categorias: dict[str, int]


def substituir(con, leitura: Leitura, desde: date, ate: date) -> Substituicao:
    """Troca todos os lançamentos pelos da Pluggy, na transação de `con` (sem
    commit). Meses, recebimentos, orçamentos, categorias e os cadastros de
    assinaturas e parcelamentos ficam. Faça backup antes (cli faz).

    A categoria de cada gasto que já existia passa para a transação da Pluggy
    que a comparação casou com ele; o resto segue o Categorizador."""
    comp = comparar.comparar(leitura, con, desde, ate)
    cats = {str(r["id"]): r["categoria_id"] for r in con.execute("SELECT id, categoria_id FROM lancamento")}
    herdadas = {par["pluggy"].id: cats[par["pitagoras"].id] for par in comp.pares
                if par["pluggy"].id and par["pitagoras"].id in cats}
    cat = Categorizador(con, herdadas)   # histórico = os lançamentos de antes

    removidos = con.execute("DELETE FROM lancamento").rowcount
    # parcela agora vem da fatura, mês a mês: o cadastro materializando também contaria em dobro
    desativados = con.execute("UPDATE parcelamento SET ativo = 0 WHERE ativo = 1").rowcount
    con.execute("DELETE FROM config WHERE chave = 'pluggy_ultima'")

    res = gravar(con, preparar(con, leitura, desde, ate, cat))
    # meses criados agora lançam a previsão de cada assinatura; num mês que já
    # passou, a que não teve cobrança de verdade não aconteceu
    hoje = date.today().isoformat()
    previsoes = con.execute(
        """DELETE FROM lancamento WHERE origem = 'assinatura' AND pluggy_id IS NULL
             AND ciclo_id IN (SELECT id FROM ciclo WHERE fim < ?)""", (hoje,)).rowcount
    registrar(con, ate, res)
    return Substituicao(removidos, desativados, previsoes, res, dict(cat.origem))
