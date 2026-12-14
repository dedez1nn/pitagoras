"""Compara o que a Pluggy mostra com o que está lançado no Pitágoras.

Só leitura dos dois lados: serve para ver o quanto as duas visões batem antes
de decidir se e como juntá-las.

Cada saída da Pluggy (dinheiro saindo da conta, compra no cartão) procura um
lançamento do Pitágoras. Cada lançamento casa com uma saída só, e as passadas
vão da mais exigente para a mais solta, para que o par mais certo saia primeiro:

    1. mesmo valor (com ou sem o IOF somado), mesma data
    2. mesmo valor, até FOLGA_DIAS de diferença
    3. assinatura: o nome cadastrado aparece na descrição da cobrança, que
       vem até 33 dias depois do lançamento (o ciclo em que ele foi feito). O valor não precisa bater: o lançamento é feito no
       início do ciclo com o valor estimado, e a cobrança real (em dólar,
       convertida) muda todo mês
    4. lançamento à mão, de print ou parcela: mesmo valor (parcela com até
       FOLGA_CENTAVOS de diferença), até FOLGA_LONGA dias. Lançamento à mão
       muitas vezes leva a data em que foi registrado, não a da compra

O meio tem que bater (conta com conta, cartão com cartão), menos para
lançamento à mão ou de print, cujo meio nem sempre está certo.

Algumas saídas da Pluggy não são gasto novo e ficam de fora da conta de
"faltando": IOF de compra internacional (no Pitágoras ele vai junto da compra),
pagamento de fatura, aplicação e Pix para o próprio titular (que é a conta
pagando a fatura do cartão em outro banco). Quando o Pitágoras tem um
lançamento com o mesmo valor e data, elas também casam: foi escolha sua contar.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from .pluggy import Leitura

FOLGA_DIAS = 3
FOLGA_ASSINATURA = 35
FOLGA_LONGA = 35
FOLGA_CENTAVOS = 2
# Pix para você mesmo abaixo disso é gasto (dinheiro mandado para outra conta
# sua e gasto lá); a partir disso é transferência (pagar fatura, mover saldo).
TRANSFERENCIA_MINIMA_CENTS = 10000

_NAO_GASTO = re.compile(
    r"pagamento\s+(de\s+)?fatura|pagamento\s+recebido|aplica[cç][ãa]o|resgate|"
    r"transfer[êe]ncia\s+entre\s+contas", re.IGNORECASE)
_IOF = re.compile(r"^\s*iof\b", re.IGNORECASE)


def _chave(texto: str) -> str:
    sem = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", sem.lower())


@dataclass
class Item:
    data: str
    descricao: str
    valor_cents: int
    meio: str              # conta | cartao
    origem: str = ""       # Pitágoras: manual, extrato, print, assinatura, parcelamento
    banco: str = ""        # Pluggy
    tipo: str = "gasto"    # Pluggy: gasto | iof | nao_gasto | transferencia
    id: str = ""           # Pluggy: id da transação; Pitágoras: id do lançamento


@dataclass
class Mes:
    mes: str
    pluggy_n: int = 0
    pluggy_cents: int = 0
    pitagoras_n: int = 0
    pitagoras_cents: int = 0
    casados: int = 0


@dataclass
class Comparacao:
    desde: str
    ate: str
    meses: list[Mes] = field(default_factory=list)
    casados: int = 0
    so_pluggy: list[Item] = field(default_factory=list)       # gastos sem par
    fora_da_conta: list[Item] = field(default_factory=list)   # IOF, fatura, aplicação, Pix para si
    so_pitagoras: list[Item] = field(default_factory=list)
    pares: list[dict] = field(default_factory=list)          # {pluggy, pitagoras, regra, dias}


def titulares(leitura: Leitura) -> set[str]:
    return {_chave(c.titular) for c in leitura.contas if len(_chave(c.titular)) >= 8}


def _titular_na(descricao: str, titulares: set[str]) -> bool:
    d = _chave(descricao)
    return any(t and t[:16] in d for t in titulares)


def transferencia_propria(descricao: str, valor_cents: int, titulares: set[str]) -> bool:
    """Saída da conta para o próprio titular que não conta como gasto: só a
    partir de TRANSFERENCIA_MINIMA_CENTS. Abaixo disso, é gasto."""
    return abs(valor_cents) >= TRANSFERENCIA_MINIMA_CENTS and _titular_na(descricao, titulares)


def _saidas_pluggy(leitura: Leitura, desde: str, ate: str) -> list[Item]:
    donos = titulares(leitura)
    out = []
    for c in leitura.contas:
        for t in c.transacoes:
            if t.valor_cents >= 0 or not (desde <= t.data <= ate):
                continue
            tipo = "gasto"
            if _IOF.search(t.descricao):
                tipo = "iof"
            elif t.operacao == "PAGAMENTO_FATURA" or _NAO_GASTO.search(t.descricao):
                tipo = "nao_gasto"
            elif c.tipo == "conta" and transferencia_propria(t.descricao, t.valor_cents, donos):
                tipo = "transferencia"
            out.append(Item(t.data, t.descricao, -t.valor_cents, c.tipo, banco=c.banco, tipo=tipo, id=t.id))
    return sorted(out, key=lambda i: i.data)


def _lancamentos(con, desde: str, ate: str) -> list[tuple[Item, int]]:
    rows = con.execute(
        """SELECT id, data, nome, valor_cents, iof_cents, meio, origem FROM lancamento
           WHERE data BETWEEN ? AND ? ORDER BY data, id""", (desde, ate)).fetchall()
    return [(Item(r["data"], r["nome"], r["valor_cents"], r["meio"] or "conta", origem=r["origem"],
                  id=str(r["id"])), r["iof_cents"] or 0) for r in rows]


def _compativel(p: Item, l: Item) -> bool:
    return p.meio == l.meio or l.origem in ("manual", "print")


def _no_ciclo(p: Item, l: Item) -> bool:
    """A assinatura é lançada no início do ciclo e cobrada dentro dele, então a
    cobrança vem depois do lançamento (com 3 dias de folga para trás, para o
    lançamento que já foi corrigido para a data real)."""
    dias = (date.fromisoformat(p.data) - date.fromisoformat(l.data)).days
    return -FOLGA_DIAS <= dias <= 33


def _valor_exato(p: Item, l: Item, iof: int) -> bool:
    return p.valor_cents in (l.valor_cents, l.valor_cents + iof)


_REGRAS = ["exato", "data_proxima", "assinatura", "lancamento_tardio", "escolha_pitagoras"]


def _passadas():
    """(folga em dias, regra, tipos de saída da Pluggy) da mais exigente para a
    mais solta. A última dá par ao que o Pitágoras escolheu contar como gasto
    mesmo sendo aplicação ou Pix para si (ex.: dinheiro mandado para outra
    conta sua e gasto lá)."""
    gasto = ("gasto",)
    yield 0, lambda p, l, iof: _valor_exato(p, l, iof), gasto
    yield FOLGA_DIAS, lambda p, l, iof: _valor_exato(p, l, iof), gasto
    yield FOLGA_ASSINATURA, lambda p, l, iof: (
        l.origem == "assinatura" and len(_chave(l.descricao)) >= 4
        and _chave(l.descricao) in _chave(p.descricao) and _no_ciclo(p, l)), gasto
    yield FOLGA_LONGA, lambda p, l, iof: (
        l.origem in ("manual", "print") and _valor_exato(p, l, iof)
        or l.origem == "parcelamento" and abs(p.valor_cents - l.valor_cents) <= FOLGA_CENTAVOS), gasto
    yield FOLGA_DIAS, lambda p, l, iof: _valor_exato(p, l, iof), ("nao_gasto", "transferencia")


def comparar(leitura: Leitura, con, desde: date, ate: date) -> Comparacao:
    d, a = desde.isoformat(), ate.isoformat()
    pluggy = _saidas_pluggy(leitura, d, a)
    lancs = _lancamentos(con, d, a)
    usados: set[int] = set()
    casado_p: set[int] = set()
    pares = []

    for n_regra, (folga, regra, tipos) in enumerate(_passadas()):
        for i, p in enumerate(pluggy):
            if i in casado_p or p.tipo not in tipos:
                continue
            dp = date.fromisoformat(p.data)
            melhor = None
            for j, (l, iof) in enumerate(lancs):
                if j in usados or not _compativel(p, l) or not regra(p, l, iof):
                    continue
                dist = abs((date.fromisoformat(l.data) - dp).days)
                if dist <= folga and (melhor is None or dist < melhor[0]):
                    melhor = (dist, j)
            if melhor:
                usados.add(melhor[1])
                casado_p.add(i)
                pares.append({"pluggy": p, "pitagoras": lancs[melhor[1]][0], "regra": _REGRAS[n_regra],
                              "dias": (date.fromisoformat(lancs[melhor[1]][0].data) - dp).days})

    comp = Comparacao(desde=d, ate=a, casados=len(casado_p),
                      pares=sorted(pares, key=lambda x: x["pluggy"].data))
    for i, p in enumerate(pluggy):
        if i in casado_p:
            continue
        (comp.so_pluggy if p.tipo == "gasto" else comp.fora_da_conta).append(p)
    comp.so_pitagoras = [l for j, (l, _) in enumerate(lancs) if j not in usados]

    meses: dict[str, Mes] = {}
    for i, p in enumerate(pluggy):
        if p.tipo not in ("gasto", "iof") and i not in casado_p:
            continue
        m = meses.setdefault(p.data[:7], Mes(p.data[:7]))
        if p.tipo == "iof":   # no Pitágoras o IOF vai somado à compra
            m.pluggy_cents += p.valor_cents
            continue
        m.pluggy_n += 1
        m.pluggy_cents += p.valor_cents
        m.casados += i in casado_p
    for l, iof in lancs:
        m = meses.setdefault(l.data[:7], Mes(l.data[:7]))
        m.pitagoras_n += 1
        m.pitagoras_cents += l.valor_cents + iof
    comp.meses = [meses[k] for k in sorted(meses)]
    return comp
