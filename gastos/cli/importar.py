"""Importar planilha e extrato (com as perguntas de categoria) e exportar."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from .. import csv_import, db, ods_export, ods_import, reincidencia
from ..money import fmt
from .comum import C, _erro


def cmd_importar(args, con) -> int:
    caminho = Path(args.arquivo)
    if not caminho.exists():
        return _erro(f"arquivo não encontrado: {caminho}", args)

    if caminho.suffix.lower() in (".csv", ".pdf"):
        return _importar_csv(args, con, caminho)

    rel = ods_import.importar(con, caminho, substituir=args.substituir)
    con.commit()
    for c in rel["meses"]:
        if c["status"] == "importado":
            print(f"  {c['rotulo']}: {c['n']} lançamentos, {fmt(c['total_cents'])}"
                  f"  ({c['inicio']} → {c['fim']})")
        else:
            print(f"  {c['rotulo']}: {c['status']} (use --substituir para refazer)")
    if rel["assinaturas"]:
        print(f"  {rel['assinaturas']} assinaturas cadastradas")
    return 0


def _confirmar_reincidencias(con, novos: list[dict]) -> tuple[dict, set]:
    """Pergunta, uma vez por nome, se o que já apareceu antes entra na mesma
    categoria. Devolve ({chave: categoria}, {chaves a não lançar})."""
    nomes = {c["id"]: c["nome"] for c in db.listar_categorias(con)}
    aceitas = {reincidencia.chave(t): i for i, n in nomes.items() for t in (i, n)}
    grupos: dict[str, list[dict]] = {}
    for item in novos:
        if item.get("reincidencia"):
            grupos.setdefault(reincidencia.chave(item["nome"]), []).append(item)

    categorias: dict[str, str] = {}
    ignorar: set[str] = set()
    for itens in grupos.values():
        r = itens[0]["reincidencia"]
        outras = f", de {r['total']} lançamentos" if r["total"] > r["vezes"] else ""
        print(f"\n  \"{r['nome']}\" encontrado ({r['vezes']}x em {nomes[r['categoria']]}{outras}).")
        for i in itens:
            print(f"    {date.fromisoformat(i['data']):%d/%m}  {fmt(i['valor_cents']):>12}  {i['nome']}")
        resposta = None
        while resposta not in ("", "s", "sim", "n", "nao", "não"):
            resposta = input("  Deseja adicionar na mesma categoria? [S/n] ").strip().lower()
        cat = r["categoria"]
        if resposta.startswith("n"):
            cat = None
            while cat is None:
                texto = input(f"  Qual categoria? ({', '.join(nomes)}; vazio = não lançar) ").strip()
                if not texto:
                    break
                cat = aceitas.get(reincidencia.chave(texto))
        for i in itens:
            if cat:
                categorias[i["chave"]] = cat
            else:
                ignorar.add(i["chave"])
    return categorias, ignorar


def _importar_csv(args, con, caminho: Path) -> int:
    try:
        categorias, ignorar = None, None
        if sys.stdin.isatty() and not (args.simular or args.json or args.sem_perguntar):
            # primeiro lê sem gravar, para não segurar o banco durante as perguntas
            previa = csv_import.importar(con, caminho)
            con.rollback()
            categorias, ignorar = _confirmar_reincidencias(con, previa.novos)
        rel = csv_import.importar(con, caminho, categorias=categorias, ignorar=ignorar)
    except csv_import.FormatoDesconhecido as e:
        return _erro(str(e), args)
    except (KeyboardInterrupt, EOFError):
        con.rollback()
        return _erro("importação cancelada, nada foi gravado", args)
    if args.simular:
        con.rollback()
    else:
        con.commit()

    if args.json:
        print(json.dumps(vars(rel), ensure_ascii=False))
        return 0

    if args.simular:
        cores = C(sys.stdout.isatty())
        print(f"  {cores.B}simulação: nada foi gravado{cores.R}")
    _imprimir_relatorio(rel)
    return 0


def _imprimir_relatorio(rel: csv_import.RelatorioImportacao) -> None:
    cores = C(sys.stdout.isatty())
    quando = lambda iso: date.fromisoformat(iso).strftime("%d/%m")
    print(f"  extrato {rel.formato}: {rel.lidos} movimentos lidos")

    if rel.formato.endswith("cartao"):
        subs = rel.assinaturas
        print(f"\n  {cores.B}assinaturas{cores.R} ({len(subs)} cobranças batem com as cadastradas)")
        rotulo = {"conferida": "já lançada", "difere": "difere do banco, não alterada", "criada": "criada"}
        for i in subs:
            iof = f" + IOF {fmt(i['iof_cents'], simbolo=False)}" if i["iof_cents"] else ""
            linha = f"    {i['nome']:<16}{quando(i['data'])}  {fmt(i['valor_cents']):>11}{iof}  {cores.D}{rotulo[i['acao']]}{cores.R}"
            print(linha)
            if i["acao"] == "difere":
                a = i["no_banco"]
                print(f"    {cores.D}{'':<16}no banco: {quando(a['data'])}  {fmt(a['valor_cents'])} + IOF {fmt(a['iof_cents'], simbolo=False)}{cores.R}")
        for f in rel.assinaturas_sem_cobranca:
            print(f"    {cores.Y}{f['nome']:<16}sem cobrança em {f['mes']} (continua com o valor cadastrado){cores.R}")
        if rel.parcelas:
            print(f"\n  {cores.B}parcelas{cores.R} ({len(rel.parcelas)}, não importadas: não são gasto novo)")
            for p in rel.parcelas:
                print(f"    {quando(p['data'])}  {fmt(p['valor_cents']):>11}  {p['nome']} {p['parcela']}")
        print(f"\n  {cores.B}gastos{cores.R}")
    print(f"  {rel.inseridos} gastos lançados")
    for i in rel.novos:
        r = i.get("reincidencia")
        if r:   # categoria veio do histórico sem pergunta: mostra para conferir
            print(f"    {quando(i['data'])}  {fmt(i['valor_cents']):>11}  {i['nome']}  "
                  f"{cores.D}{i['categoria']} (como \"{r['nome']}\"){cores.R}")
    if rel.ignorados_usuario:
        print(f"  {rel.ignorados_usuario} não lançados a seu pedido")
    if rel.duplicados:
        print(f"  {rel.duplicados} já lançados antes, pulados")
    if rel.iofs_anexados:
        print(f"  {rel.iofs_anexados} IOF anexados às compras do mesmo dia")
    if rel.ignorados_entrada:
        print(f"  {rel.ignorados_entrada} entradas ignoradas (não são gasto)")
    if rel.ignorados_fatura:
        print(f"  {rel.ignorados_fatura} pagamentos de fatura ignorados")
    for p in rel.pagamentos_fatura:
        print(f"  {quando(p['data'])}  {fmt(p['valor_cents'])} para {p['nome']}: tratado como pagamento da "
              f"fatura de {quando(p['vencimento'])} ({fmt(p['total_cents'])}), não lançado")
    if rel.fatura:
        print(f"  fatura com vencimento em {quando(rel.fatura['vencimento'])}: {fmt(rel.fatura['total_cents'])}")
    if rel.sem_categoria:
        print(f"  {len(rel.sem_categoria)} sem categoria conhecida — lance à mão:")
        for m in rel.sem_categoria:
            d = date.fromisoformat(m["data"]).strftime("%d/%m")
            print(f"    {d}  {fmt(m['valor_cents']):>12}  {m['nome']}")


def cmd_exportar(args, con) -> int:
    destino = ods_export.exportar(con, Path(args.arquivo))
    print(f"exportado: {destino}  ({destino.stat().st_size:,} bytes)".replace(",", "."))
    return 0


def registrar(sub) -> None:
    im = sub.add_parser("importar", help="importa uma planilha .ods ou um extrato .csv/.pdf (Inter, Nubank)")
    im.add_argument("arquivo")
    im.add_argument("--substituir", action="store_true", help="só vale para .ods")
    im.add_argument("--json", action="store_true", help="só vale para .csv")
    im.add_argument("--simular", action="store_true",
                    help="só vale para .csv: mostra o que faria e não grava nada")
    im.add_argument("--sem-perguntar", action="store_true",
                    help="só vale para .csv/.pdf: aceita a categoria do histórico sem confirmar")
    im.set_defaults(func=cmd_importar)

    ex = sub.add_parser("exportar", help="exporta o banco para .ods")
    ex.add_argument("arquivo"); ex.set_defaults(func=cmd_exportar)
