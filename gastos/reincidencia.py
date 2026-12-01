"""Reconhece um nome que já apareceu antes e diz em que categoria ele ficou.

O mesmo lugar chega escrito de jeitos diferentes: o CSV traz cidade e país em
colunas ("Bar Exemplo     Cidade     Bra"), o PDF cola tudo, o print corta o
fim e o lançamento à mão é mais curto. Por isso a comparação ignora acento,
caixa, espaço e pontuação, e aceita que um nome seja o começo do outro.

Ao contrário de `db.sugerir_categoria`, uma palavra solta em comum não basta:
senão o "Bra" no fim de um nome ligaria quaisquer duas compras no débito.

O resultado é uma proposta. Quem importa pergunta antes de usar.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

# nome mais curto que isto só vale se for igual: "bar" é começo de coisa demais
PREFIXO_MINIMO = 6

_RUIDO = re.compile(r"^\s*(cp\s*:\s*\d+-|no estabelecimento\s+)", re.IGNORECASE)


@dataclass
class Achado:
    nome: str        # como aparece no lançamento mais recente da categoria
    categoria: str
    vezes: int       # lançamentos desse nome nesta categoria
    total: int       # lançamentos desse nome em qualquer categoria


def chave(nome: str) -> str:
    """Só letras e dígitos, sem o país no fim."""
    sem = "".join(c for c in unicodedata.normalize("NFD", _RUIDO.sub("", nome))
                  if unicodedata.category(c) != "Mn").lower()
    partes = re.findall(r"[a-z0-9]+", sem)
    if len(partes) > 1 and partes[-1] == "bra":
        partes.pop()
    return "".join(partes)


def _afinidade(a: str, b: str) -> int:
    """0 se não são o mesmo nome; senão quanto maior, mais específico o casamento."""
    if a == b:
        return len(a) + 1000
    curto, longo = sorted((a, b), key=len)
    return len(curto) if len(curto) >= PREFIXO_MINIMO and longo.startswith(curto) else 0


class Historico:
    """Retrato dos lançamentos no momento em que é criado: o que for inserido
    depois não conta, para um extrato não virar histórico de si mesmo."""

    def __init__(self, con):
        self._linhas = [
            (chave(r["nome"]), r["nome"], r["categoria_id"], r["data"])
            for r in con.execute("SELECT nome, categoria_id, data FROM lancamento ORDER BY data, id")
        ]

    def procurar(self, nome: str) -> Achado | None:
        """A categoria mais usada para este nome (no empate, a mais recente)."""
        alvo = chave(nome)
        if not alvo:
            return None
        pontos = [(_afinidade(alvo, k), n, cat) for k, n, cat, _ in self._linhas if k]
        melhor = max((p for p, _, _ in pontos), default=0)
        if not melhor:
            return None
        casadas = [(n, cat) for p, n, cat in pontos if p == melhor]
        contagem = Counter(cat for _, cat in casadas)
        # `casadas` está em ordem de data: a última posição desempata
        ultima = {cat: i for i, (_, cat) in enumerate(casadas)}
        cat = max(contagem, key=lambda c: (contagem[c], ultima[c]))
        return Achado(nome=casadas[ultima[cat]][0], categoria=cat,
                      vezes=contagem[cat], total=len(casadas))
