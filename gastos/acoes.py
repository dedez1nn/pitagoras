"""O que a pessoa pede, interpretado e validado num lugar só.

A CLI e o painel recebem o mesmo pedido em formatos diferentes (argumentos,
JSON) e devolvem a resposta em formatos diferentes (texto colorido, JSON).
O meio do caminho, que é entender o que foi digitado, recusar o que não faz
sentido e gravar, mora aqui, para as duas superfícies não divergirem.

Nada aqui imprime, faz commit ou conhece HTTP. Um pedido inválido levanta
`Recusado`, cuja mensagem já serve para mostrar a quem pediu.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date

from . import ciclo as ciclo_mod
from . import db
from .money import parse as parse_money
from .parser import Lancamento, mapa_categorias, parse_linha

EXEMPLO_LINHA = "Ex: `lanchonete 23,45 lazer`"


class Recusado(ValueError):
    """Pedido que não dá para atender; a mensagem é para quem pediu."""


# ------------------------------------------------------------------ mês

@dataclass
class MesNovo:
    mes: sqlite3.Row
    assinaturas: list
    parcelas: list


def novo_mes(con: sqlite3.Connection, rotulo: str, recebimento: str | int | float | None = None) -> MesNovo:
    """Cria o mês pelo nome digitado ("Set-26", "setembro", "setembro-2026").

    Recebimento vazio herda o do último mês; informado, fica fixo.
    """
    bruto = str(rotulo or "").strip()
    if not bruto:
        raise Recusado("informe o rótulo. Ex: `Set-26` (ou `setembro`)")
    normal = ciclo_mod.normalizar_rotulo(bruto)
    if normal is None:
        raise Recusado(
            f"não reconheci o mês {bruto!r}: use o nome do mês (abreviado ou "
            "por extenso), com ano opcional. Ex: `Set-26`, `setembro`, `setembro-2026`")
    if db.obter_mes(con, normal):
        raise Recusado(f"mês {normal} já existe")

    rec = None
    if recebimento not in (None, ""):
        try:
            rec = parse_money(recebimento)
        except ValueError as e:
            raise Recusado(f"recebimento inválido: {e}") from e

    try:
        mes, assinaturas, parcelas = db.abrir_mes(con, normal, rec)
    except ValueError as e:
        raise Recusado(str(e)) from e
    return MesNovo(mes, assinaturas, parcelas)


# ------------------------------------------------------------ lançamento

@dataclass
class Lancado:
    id: int
    linha: Lancamento        # o que foi entendido (nome, valor, categoria, meio...)
    data: date               # a data gravada, que pode ter sido encaixada no mês aberto
    mes: sqlite3.Row         # o mês em que o lançamento caiu


def lancar_linha(con: sqlite3.Connection, linha: str, mes_aberto: str | None = None) -> Lancado:
    """Lança um gasto a partir de uma linha livre: `lanchonete 23,45 lazer`.

    `mes_aberto` é o mês que a pessoa está olhando (o painel manda). Sem data
    na linha, o gasto entra nesse mês: a data de hoje é encaixada no período
    dele, que depende do meio (conta segue o calendário, cartão a fatura).
    """
    cats = db.listar_categorias(con)
    l = parse_linha(linha, mapa_categorias(cats), sugerir=lambda n: db.sugerir_categoria(con, n))

    if l.valor_cents is None:
        raise Recusado(f"faltou o valor. {EXEMPLO_LINHA}")
    if not l.nome:
        raise Recusado(f"faltou o nome. {EXEMPLO_LINHA}")
    if not l.categoria_id:
        raise Recusado("não deu pra descobrir a categoria. Informe uma de: "
                       + ", ".join(c["nome"] for c in cats))

    quando = l.data
    if not l.data_explicita and mes_aberto:
        alvo = db.obter_mes(con, ciclo_mod.normalizar_rotulo(mes_aberto) or mes_aberto)
        if alvo:
            if l.meio == "cartao":
                inicio, fim = date.fromisoformat(alvo["inicio"]), date.fromisoformat(alvo["fim"])
            else:
                inicio, fim = db.intervalo_conta(con, alvo)
            quando = min(max(quando, inicio), fim)

    # Gasto da categoria assinaturas também entra no cadastro de assinaturas:
    # aparece na aba Assinaturas e é lançado sozinho nos próximos meses.
    assinatura_id = None
    if l.categoria_id == "assinaturas":
        assinatura_id = db.upsert_assinatura(con, l.nome, l.valor_cents, l.iof_cents)

    lid = db.inserir_lancamento(con, quando, l.nome, l.categoria_id, l.valor_cents,
                                l.iof_cents, meio=l.meio, assinatura_id=assinatura_id)
    return Lancado(lid, l, quando, db.mes_do_lancamento(con, lid))
