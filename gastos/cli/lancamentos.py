"""Lançar, listar e remover gastos."""

from __future__ import annotations

import json
import sys
from datetime import date

from .. import acoes, db
from ..money import fmt
from .comum import C, _erro, _mes_alvo


def cmd_add(args, con) -> int:
    cores = C(sys.stdout.isatty() and not args.json)
    try:
        r = acoes.lancar_linha(con, " ".join(args.linha))
    except acoes.Recusado as e:
        return _erro(str(e), args)
    con.commit()

    l, c = r.linha, r.mes
    nomes = {k["id"]: k["nome"] for k in db.listar_categorias(con)}
    tot = db.totais_mes(con, c["id"])

    marca_json = " (categoria inferida)" if l.inferida else ""
    texto = (f"{l.nome} · {fmt(l.valor_cents)} · "
             f"{nomes[l.categoria_id]}{marca_json}")
    detalhe = (f"{c['rotulo']}: {fmt(tot['total_cents'])} de "
               f"{fmt(tot['recebimento_cents'])} ({tot['pct']:.0f}%)")

    if args.json:
        print(json.dumps({
            "ok": True, "id": r.id, "nome": l.nome,
            "valor_cents": l.valor_cents, "categoria": l.categoria_id,
            "data": r.data.isoformat(), "inferida": l.inferida,
            "mes": c["rotulo"], "total_mes_cents": tot["total_cents"],
            # Texto já formatado, para o script do rofi não ter que
            # reimplementar a formatação de moeda em pt-BR no shell.
            "texto": texto, "detalhe": detalhe,
        }, ensure_ascii=False))
        return 0

    marca = f" {cores.D}(categoria inferida){cores.R}" if l.inferida else ""
    print(f"{cores.G}✓{cores.R} {l.nome} · {fmt(l.valor_cents)} · "
          f"{nomes[l.categoria_id]}{marca} · {r.data.strftime('%d/%m')}")
    print(f"  {cores.D}{c['rotulo']}: {fmt(tot['total_cents'])} de "
          f"{fmt(tot['recebimento_cents'])} ({tot['pct']:.0f}%){cores.R}")
    return 0


def cmd_lancamentos(args, con) -> int:
    cores = C(sys.stdout.isatty() and not args.json)
    c = _mes_alvo(con, args.mes)
    linhas = db.listar_lancamentos(con, c["id"], args.categoria)

    if args.json:
        print(json.dumps([dict(r) for r in linhas], ensure_ascii=False, default=str))
        return 0

    if not linhas:
        print("nenhum lançamento neste mês.")
        return 0
    for r in linhas:
        d = date.fromisoformat(r["data"]).strftime("%d/%m")
        iof = f" {cores.D}+{fmt(r['iof_cents'], simbolo=False)} IOF{cores.R}" if r["iof_cents"] else ""
        print(f"  {cores.D}{r['id']:>4}{cores.R}  {d}  {r['nome'][:30]:<30} "
              f"{cores.D}{r['categoria_nome']:<13}{cores.R}{fmt(r['valor_cents']):>12}{iof}")
    print(f"\n  {cores.D}{len(linhas)} lançamentos · use `gastos rm <id>` para remover{cores.R}")
    return 0


def cmd_rm(args, con) -> int:
    alvo = con.execute("SELECT * FROM lancamento WHERE id = ?", (args.id,)).fetchone()
    if alvo is None:
        return _erro(f"lançamento {args.id} não existe", args)
    db.remover_lancamento(con, args.id)
    con.commit()
    print(f"removido: {alvo['nome']} · {fmt(alvo['valor_cents'])} · {alvo['data']}")
    return 0


def registrar(sub) -> None:
    a = sub.add_parser("add", help="lança um gasto a partir de uma linha livre")
    a.add_argument("linha", nargs="+", help='ex: lanchonete 23,45 lazer')
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_add)

    l = sub.add_parser("lancamentos", help="lista os lançamentos do mês")
    l.add_argument("--mes"); l.add_argument("--categoria")
    l.add_argument("--json", action="store_true")
    l.set_defaults(func=cmd_lancamentos)

    rm = sub.add_parser("rm", help="remove um lançamento pelo id")
    rm.add_argument("id", type=int); rm.set_defaults(func=cmd_rm)
