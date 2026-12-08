"""Peças comuns aos comandos: cores, barra, mês alvo e erro."""

from __future__ import annotations

import json
import sys

from .. import ciclo as ciclo_mod
from .. import db


# Cores só quando a saída é um terminal — em pipe ou no rofi, texto limpo.
class C:
    def __init__(self, ativo: bool):
        self.R = "\033[0m" if ativo else ""
        self.B = "\033[1m" if ativo else ""
        self.D = "\033[2m" if ativo else ""
        self.G = "\033[32m" if ativo else ""
        self.Y = "\033[33m" if ativo else ""
        self.V = "\033[31m" if ativo else ""

    def estado(self, e: str) -> str:
        return {"good": self.G, "warn": self.Y, "crit": self.V}.get(e, "")


def _barra(pct: float, largura: int = 22) -> str:
    cheio = max(0, min(largura, round(pct / 100 * largura)))
    return "█" * cheio + "░" * (largura - cheio)


def _mes_alvo(con, rotulo: str | None):
    alvo = ciclo_mod.normalizar_rotulo(rotulo) or rotulo if rotulo else None
    c = db.obter_mes(con, alvo) if alvo else db.mes_atual(con)
    if c is None:
        raise SystemExit(
            f"nenhum mês {'chamado ' + rotulo if rotulo else 'cadastrado'}. "
            "Rode `gastos importar planilha.ods` ou `gastos mes novo`."
        )
    return c


def _erro(msg: str, args) -> int:
    if getattr(args, "json", False):
        print(json.dumps({"ok": False, "erro": msg}, ensure_ascii=False))
    else:
        print(f"erro: {msg}", file=sys.stderr)
    return 1
