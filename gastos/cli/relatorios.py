"""Resumo do mês, evolução entre meses e gastos por banco."""

from __future__ import annotations

import json
import sys
from datetime import date

from .. import db, relatorio
from ..money import fmt
from .comum import C, _barra, _mes_alvo


def cmd_resumo(args, con) -> int:
    cores = C(sys.stdout.isatty() and not args.json)
    c = _mes_alvo(con, args.mes)
    resumo = db.resumo_categorias(con, c["id"])
    tot = db.totais_mes(con, c["id"])

    if args.json:
        print(json.dumps({"mes": dict(c), "totais": tot, "categorias": resumo},
                         ensure_ascii=False, default=str))
        return 0

    ini = date.fromisoformat(c["inicio"]); fim = date.fromisoformat(c["fim"])
    cini, cfim = db.intervalo_conta(con, c)
    print(f"{cores.B}{c['rotulo']}{cores.R}  {cores.D}conta {cini.strftime('%d/%m')}"
          f" → {cfim.strftime('%d/%m')}  ·  cartão (fatura) {ini.strftime('%d/%m')}"
          f" → {fim.strftime('%d/%m')}{cores.R}")
    print()
    for r in resumo:
        cor = cores.estado(r["estado"])
        print(f"  {r['nome']:<14}{cor}{_barra(r['pct_do_orcamento'])}{cores.R} "
              f"{fmt(r['gasto_cents']):>12} {cores.D}/{fmt(r['orcado_cents']):>11}{cores.R} "
              f"{cor}{r['pct_do_orcamento']:>6.0f}%{cores.R}")
    print()
    cor = cores.estado(tot["estado"])
    print(f"  {cores.B}{'TOTAL':<14}{cores.R}{' ' * 22} {cor}{fmt(tot['total_cents']):>12}{cores.R} "
          f"{cores.D}/{fmt(tot['recebimento_cents']):>11}{cores.R} {cor}{tot['pct']:>6.0f}%{cores.R}")
    if tot["saldo_cents"] < 0:
        print(f"  {cores.V}estourou {fmt(-tot['saldo_cents'])}{cores.R}")
    else:
        print(f"  {cores.D}sobram {fmt(tot['saldo_cents'])} · "
              f"{c['rotulo']} fecha {fim.strftime('%d/%m')}{cores.R}")
    return 0


def cmd_relatorio(args, con) -> int:
    """Evolução dos gastos: últimos meses fechados contra os anteriores."""
    rel = relatorio.gerar(con, janela=args.meses)
    if args.json:
        print(json.dumps(rel, ensure_ascii=False))
        return 0
    k = C(sys.stdout.isatty())
    cor = {"bom": k.G, "ruim": k.V, "neutro": k.D}
    if not rel["anterior"]:
        print("  pouco histórico: são precisos ao menos 2 meses fechados para comparar")
        return 0
    print(f"  {k.B}Evolução{k.R}  {', '.join(rel['recente'])}  contra  {', '.join(rel['anterior'])}")
    print(f"  {k.D}média por mês · melhor mês {rel['melhor_mes']} · pior {rel['pior_mes']}{k.R}\n")
    seta = {"melhorou": k.G + "▲ melhorou", "piorou": k.V + "▼ piorou", "estavel": k.D + "= estável",
            "novo": k.Y + "+ novo", "mais": k.D + "↑ mais", "menos": k.D + "↓ menos"}
    for i in rel["indicadores"]:
        v = (lambda x: f"{x:.0f}%") if i["formato"] == "pct" else fmt
        print(f"  {i['nome']:<24}{v(i['anterior']):>13} → {v(i['recente']):>13}   {seta[i['direcao']]}{k.R}")
    print(f"\n  {k.B}Destaques{k.R}")
    for d in rel["destaques"]:
        print(f"  {cor[d['tipo']]}{'+' if d['tipo'] == 'bom' else '-' if d['tipo'] == 'ruim' else '·'} {d['texto']}{k.R}")
    print(f"\n  {k.B}Por tipo de gasto{k.R}")
    for g in rel["grupos"]:
        print(f"  {g['grupo']:<22}{fmt(g['anterior_cents']):>13} → {fmt(g['recente_cents']):>13}   "
              f"{seta[g['direcao']]}{k.R}")
    lug = rel["lugares"]
    for titulo, chave, campo in (("Gasto novo", "novos", "recente_cents"), ("Parou de gastar", "sumiram", "anterior_cents")):
        if lug.get(chave):
            print(f"\n  {k.B}{titulo}{k.R} (por mês)")
            for x in lug[chave]:
                print(f"  {x['nome'][:34]:<36}{fmt(x[campo]):>12}")
    return 0


def cmd_bancos(args, con) -> int:
    """Gastos do mês separados por banco e meio."""
    c = _mes_alvo(con, args.mes)
    linhas = con.execute(
        """SELECT COALESCE(banco, '(sem banco)') AS banco, meio, COUNT(*) AS n,
                  SUM(valor_cents + iof_cents) AS total
           FROM lancamento WHERE ciclo_id = ? GROUP BY 1, 2 ORDER BY banco IS NULL, 1, 2""",
        (c["id"],)).fetchall()
    if args.json:
        print(json.dumps({"mes": c["rotulo"], "bancos": [dict(r) for r in linhas]}, ensure_ascii=False))
        return 0
    cores = C(sys.stdout.isatty())
    print(f"{cores.B}{c['rotulo']}{cores.R}  {cores.D}gastos por banco{cores.R}\n")
    for r in linhas:
        print(f"  {r['banco']:<16} {r['meio']:<7} {r['n']:>4}  {fmt(r['total']):>13}")
    print(f"\n  {'TOTAL':<16} {'':<7} {sum(r['n'] for r in linhas):>4}  {fmt(sum(r['total'] for r in linhas)):>13}")
    if any(r["banco"] == "(sem banco)" for r in linhas):
        print(f"  {cores.D}sem banco: lançado à mão, assinatura do ciclo ou ainda não reconhecido "
              f"pela sincronização{cores.R}")
    return 0


def registrar(sub) -> None:
    r = sub.add_parser("resumo", help="orçamento do mês por categoria")
    r.add_argument("--mes"); r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_resumo)

    rl = sub.add_parser("relatorio", help="evolução: últimos meses fechados contra os anteriores")
    rl.add_argument("--meses", type=int, default=relatorio.JANELA, help="tamanho de cada período (padrão 3)")
    rl.add_argument("--json", action="store_true")
    rl.set_defaults(func=cmd_relatorio)

    bc = sub.add_parser("bancos", help="gastos do mês separados por banco")
    bc.add_argument("mes", nargs="?")
    bc.add_argument("--json", action="store_true")
    bc.set_defaults(func=cmd_bancos)
