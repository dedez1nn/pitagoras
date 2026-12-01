"""Separa, numa fatura de cartão, o que é assinatura do que é gasto comum.

Uma assinatura cadastrada vira lançamento todo mês sozinha (valor fixo, dia de
início da fatura). A cobrança real chega depois, com outro dia e às vezes outro
valor. Se a fatura fosse importada como gasto, a assinatura contaria duas vezes;
por isso cada linha é classificada antes de virar lançamento:

    assinatura  o título bate com uma assinatura cadastrada (concilia)
    parcela     "... - Parcela 2/3" (não é gasto novo: já é compra parcelada)
    iof         "IOF de compra internacional" (é anexado à compra do mesmo dia)
    pagamento   pagamento da própria fatura
    gasto       o resto

Nada aqui acessa o banco além de receber as linhas das assinaturas.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_PARCELA = re.compile(r"\s*-\s*parcela\s+(\d+)\s*/\s*(\d+)\s*$", re.IGNORECASE)
_IOF = re.compile(r"^\s*iof\b", re.IGNORECASE)
_PAGAMENTO = re.compile(r"pagamento\s+(recebido|de\s+fatura)", re.IGNORECASE)

# IOF de compra internacional no cartão: 3,5% do valor. A tolerância cobre o
# arredondamento do banco.
TAXA_IOF = 0.035
TOLERANCIA_IOF_CENTS = 3


@dataclass
class Linha:
    mov: object                      # csv_import.Movimento
    tipo: str                        # assinatura | parcela | iof | pagamento | gasto
    assinatura: object | None = None  # sqlite3.Row da assinatura cadastrada
    parcela: tuple[int, int] | None = None
    iof_cents: int = 0               # IOF anexado a esta compra
    nome_limpo: str = field(default="")


def _chave(texto: str) -> str:
    """Minúsculas, sem acento e só letras e dígitos: "Google Streamflix"
    e "Stream Flix" passam a ser comparáveis."""
    sem = "".join(c for c in unicodedata.normalize("NFD", texto)
                  if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", sem.lower())


def casar_assinatura(titulo: str, assinaturas) -> object | None:
    """A assinatura cadastrada cujo nome aparece no título (a de nome mais longo
    ganha). Nome com menos de 4 letras é ignorado: casaria com qualquer coisa."""
    t = _chave(titulo)
    melhor, tam = None, 0
    for a in assinaturas:
        n = _chave(a["nome"])
        if len(n) >= 4 and n in t and len(n) > tam:
            melhor, tam = a, len(n)
    return melhor


def classificar_fatura(movimentos, assinaturas) -> list[Linha]:
    """Classifica cada movimento e anexa cada IOF à compra a que ele pertence.

    `movimentos` usa o sinal do importador: valor negativo é compra.
    """
    linhas: list[Linha] = []
    for m in movimentos:
        t = m.nome
        if _PAGAMENTO.search(t) or m.valor_cents > 0:
            linhas.append(Linha(m, "pagamento"))
        elif _IOF.search(t):
            linhas.append(Linha(m, "iof"))
        else:
            p = _PARCELA.search(t)
            if p:
                linhas.append(Linha(m, "parcela", parcela=(int(p.group(1)), int(p.group(2))),
                                    nome_limpo=_PARCELA.sub("", t).strip()))
                continue
            a = casar_assinatura(t, assinaturas)
            linhas.append(Linha(m, "assinatura", assinatura=a, nome_limpo=t) if a
                          else Linha(m, "gasto", nome_limpo=t))

    _anexar_iof(linhas)
    return linhas


def _anexar_iof(linhas: list[Linha]) -> None:
    """Cada IOF vai para a compra do mesmo dia cujo valor é ~3,5% dele. Se houver
    uma só compra no dia, vai para ela mesmo fora da conta. Sem compra, o IOF
    continua sozinho (vira gasto à parte)."""
    for iof in (l for l in linhas if l.tipo == "iof"):
        cents = abs(iof.mov.valor_cents)
        candidatas = [l for l in linhas
                      if l.tipo in ("assinatura", "gasto", "parcela")
                      and l.mov.data == iof.mov.data and l.iof_cents == 0]
        if not candidatas:
            continue
        melhor = min(candidatas, key=lambda l: abs(cents - round(abs(l.mov.valor_cents) * TAXA_IOF)))
        dif = abs(cents - round(abs(melhor.mov.valor_cents) * TAXA_IOF))
        if dif <= TOLERANCIA_IOF_CENTS or len(candidatas) == 1:
            melhor.iof_cents = cents
            iof.tipo = "iof_anexado"
