"""Acha assinaturas que ainda não foram cadastradas, pela repetição.

Uma cobrança é candidata quando o mesmo nome aparece no cartão uma vez por
mês, com valor estável, em ao menos MIN_MESES dos últimos JANELA meses,
incluindo um dos dois mais recentes (o que parou de cobrar não interessa).
"Estável" tolera TOLERANCIA de variação, para a cobrança em dólar que muda
com o câmbio.

Ficam de fora: o que já está ligado a uma assinatura, parcelas, investimento
e o que casa com o nome de uma assinatura cadastrada. Só cartão, porque é
assim que uma assinatura cadastrada é lançada (db.lancar_assinaturas).

Cadastrar (`aceitar`) cria a assinatura com o valor e a categoria de costume e
liga a ela os lançamentos já existentes: o mês corrente não ganha uma segunda
cobrança e a projeção passa a tratá-la como fixa.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from . import db
from .classificar import _chave, casar_assinatura

JANELA = 6
MIN_MESES = 3
TOLERANCIA = 0.10
_PARCELA = re.compile(r"(\s-\s*parcela)?\s+\d{1,2}\s*/\s*\d{1,2}\s*$", re.IGNORECASE)


@dataclass
class Candidata:
    nome: str                     # como apareceu da última vez
    valor_cents: int              # o da última cobrança
    iof_cents: int
    categoria_id: str
    meses: list[str]              # rótulos, do mais antigo ao mais recente
    lancamentos: list[int] = field(default_factory=list)


def detectar(con: sqlite3.Connection, hoje: date | None = None) -> list[Candidata]:
    hoje = hoje or date.today()
    atual = db.mes_atual(con, hoje)
    if atual is None:
        return []
    meses = con.execute("SELECT id, rotulo FROM ciclo WHERE fim <= ? ORDER BY fim DESC LIMIT ?",
                        (atual["fim"], JANELA)).fetchall()[::-1]
    if not meses:
        return []
    ordem = {m["id"]: i for i, m in enumerate(meses)}
    assinaturas = db.listar_assinaturas(con)

    grupos: dict[str, list[sqlite3.Row]] = {}
    marcas = ",".join("?" * len(meses))
    for l in con.execute(
            f"""SELECT * FROM lancamento
                WHERE ciclo_id IN ({marcas}) AND meio = 'cartao' AND assinatura_id IS NULL
                  AND parcelamento_id IS NULL AND categoria_id != 'investimento'
                ORDER BY data""", [m["id"] for m in meses]):
        if _PARCELA.search(l["nome"]) or casar_assinatura(l["nome"], assinaturas):
            continue
        chave = _chave(l["nome"])
        if len(chave) >= 4:
            grupos.setdefault(chave, []).append(l)

    out = []
    for ls in grupos.values():
        por_mes: dict[int, list[sqlite3.Row]] = {}
        for l in ls:
            por_mes.setdefault(l["ciclo_id"], []).append(l)
        if len(por_mes) < MIN_MESES or any(len(v) > 1 for v in por_mes.values()):
            continue      # pouca repetição, ou várias por mês (é um lugar, não assinatura)
        if max(ordem[c] for c in por_mes) < len(meses) - 2:
            continue      # parou de aparecer
        valores = [l["valor_cents"] for l in ls]
        if max(valores) > min(valores) * (1 + TOLERANCIA):
            continue
        ultimo = ls[-1]
        cats = [l["categoria_id"] for l in ls]
        out.append(Candidata(
            nome=ultimo["nome"], valor_cents=ultimo["valor_cents"], iof_cents=ultimo["iof_cents"],
            categoria_id=max(set(cats), key=cats.count),
            meses=[m["rotulo"] for m in meses if m["id"] in por_mes],
            lancamentos=[l["id"] for l in ls],
        ))
    return sorted(out, key=lambda c: -c.valor_cents)


def aceitar(con: sqlite3.Connection, c: Candidata) -> int:
    """Cadastra a assinatura e liga a ela os lançamentos que a revelaram."""
    aid = db.upsert_assinatura(con, c.nome, c.valor_cents, c.iof_cents, c.categoria_id)
    con.executemany("UPDATE lancamento SET assinatura_id = ? WHERE id = ?",
                    [(aid, i) for i in c.lancamentos])
    return aid
