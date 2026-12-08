"""Orçamento: o que foi planejado contra o que acontece, e como ajustar.

O orçamento de cada mês divide o recebimento em porcentagens que somam 100%
(ver db.criar_mes: o mês novo herda a divisão do anterior). Aqui:

    sugerir   compara o orçado com a fatia real de cada categoria nos últimos
              meses fechados e propõe uma divisão: cada categoria com o que
              se gasta de fato nela, e o que sobra para Investimento. Se o
              gasto médio passa do recebimento, nenhuma divisão fecha, e a
              resposta diz quanto falta cortar por mês em vez de inventar uma.
    definir   muda a fatia de uma categoria do mês escolhido em diante; os
              meses anteriores ficam como estavam.

Nada muda sozinho: sugerir só lê, e quem decide aplicar é a pessoa.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from . import db, relatorio

JANELA = 3
SOBRA = "investimento"   # a categoria que recebe o que não é gasto


def _divisao(con, mes_id: int) -> dict[str, float]:
    return {r["categoria_id"]: r["pct"] for r in
            con.execute("SELECT categoria_id, pct FROM orcamento WHERE ciclo_id = ?", (mes_id,))}


def sugerir(con: sqlite3.Connection, mes: sqlite3.Row | None = None,
            hoje: date | None = None, janela: int = JANELA) -> dict:
    """Orçado x real (média da fatia do recebimento nos últimos `janela` meses
    fechados e completos) e a divisão sugerida, em pontos percentuais."""
    hoje = hoje or date.today()
    mes = mes or db.mes_atual(con, hoje)
    base = [m for m in relatorio._meses(con, hoje)
            if not m["parcial"] and m["recebimento_cents"] > 0][-janela:]
    orcado = _divisao(con, mes["id"]) if mes else {}
    cats = db.listar_categorias(con)

    real = {}
    for c in cats:
        fatias = [m["categorias"].get(c["id"], 0) / m["recebimento_cents"] * 100 for m in base]
        real[c["id"]] = sum(fatias) / len(fatias) if fatias else 0.0

    gasto_pct = sum(v for k, v in real.items() if k != SOBRA)
    receb_medio = sum(m["recebimento_cents"] for m in base) / len(base) if base else 0
    cabe = bool(base) and gasto_pct <= 100

    sugerido: dict[str, int] | None = None
    if cabe:
        # pontos inteiros; o arredondamento e a sobra vão para Investimento
        sugerido = {k: round(v) for k, v in real.items() if k != SOBRA}
        sugerido[SOBRA] = 100 - sum(sugerido.values())

    return {
        "mes": mes["rotulo"] if mes else None,
        "meses_base": [m["rotulo"] for m in base],
        "categorias": [{
            "id": c["id"], "nome": c["nome"],
            "orcado_pct": orcado.get(c["id"], 0.0) * 100,
            "real_pct": real[c["id"]],
            "sugerido_pct": sugerido.get(c["id"]) if sugerido else None,
        } for c in cats],
        "gasto_pct": gasto_pct,
        "cabe": cabe,
        # quanto cortar por mês para o gasto caber no recebimento médio
        "cortar_cents": round((gasto_pct - 100) / 100 * receb_medio) if base and not cabe else 0,
    }


def definir(con: sqlite3.Connection, categoria_id: str, pct: float, a_partir: sqlite3.Row) -> list[str]:
    """Muda a fatia (em %, ex.: 40) da categoria no mês `a_partir` e nos
    seguintes que já existem. Devolve os meses alterados."""
    if not 0 <= pct <= 100:
        raise ValueError("a porcentagem vai de 0 a 100")
    if not any(c["id"] == categoria_id for c in db.listar_categorias(con)):
        raise ValueError(f"categoria desconhecida: {categoria_id}")
    meses = con.execute("SELECT id, rotulo FROM ciclo WHERE fim >= ? ORDER BY fim",
                        (a_partir["fim"],)).fetchall()
    for m in meses:
        con.execute("""INSERT INTO orcamento (ciclo_id, categoria_id, pct) VALUES (?,?,?)
                       ON CONFLICT(ciclo_id, categoria_id) DO UPDATE SET pct = excluded.pct""",
                    (m["id"], categoria_id, pct / 100))
    return [m["rotulo"] for m in meses]


def soma(con: sqlite3.Connection, mes: sqlite3.Row) -> float:
    """Soma da divisão do mês, em %. Fora de 100 sobra ou falta recebimento."""
    return sum(_divisao(con, mes["id"]).values()) * 100


def aplicar(con: sqlite3.Connection, sugestao: dict, a_partir: sqlite3.Row) -> list[str]:
    """Aplica a divisão sugerida inteira (que soma 100%) do mês em diante."""
    if not sugestao["cabe"]:
        raise ValueError("o gasto médio passa do recebimento: não há divisão sugerida para aplicar")
    meses: list[str] = []
    for c in sugestao["categorias"]:
        meses = definir(con, c["id"], c["sugerido_pct"], a_partir)
    return meses
