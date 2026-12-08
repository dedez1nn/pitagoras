"""Interface de linha de comando — a espinha do sistema.

Todas as outras superfícies (waybar, rofi, painel) são clientes destes mesmos
comandos, então o comportamento é o mesmo em qualquer lugar.

Cada grupo de comandos mora no seu módulo e registra os próprios
subcomandos; aqui só se monta o parser e se despacha.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .. import db
from . import lancamentos, relatorios, meses, financas, importar, openfinance, superficies


def construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gastos", description="Gerenciador de gastos por mês de fatura")
    p.add_argument("--db", help="caminho alternativo do banco")
    sub = p.add_subparsers(dest="cmd", required=True)

    lancamentos.registrar(sub)
    relatorios.registrar(sub)
    meses.registrar(sub)
    financas.registrar(sub)
    importar.registrar(sub)
    openfinance.registrar(sub)
    superficies.registrar(sub)
    return p


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    caminho = Path(args.db) if args.db else None
    try:
        with db.sessao(caminho) as con:
            return args.func(args, con)
    except SystemExit as e:
        print(f"erro: {e}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
