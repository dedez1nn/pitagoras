"""Sincronização com o Meu Pluggy e a leitura direta dos bancos."""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

from .. import db, pluggy, reincidencia, sincronizar
from ..money import fmt
from .comum import C, _erro
from .importar import _confirmar_reincidencias, _imprimir_relatorio


def cmd_sincronizar(args, con) -> int:
    """Traz os gastos do Meu Pluggy para o Pitágoras (ver sincronizar.py)."""
    if args.substituir:
        return _substituir_pela_pluggy(args, con)
    if args.automatico:
        # para o timer: sem perguntas, e só depois da primeira sincronização
        # feita à mão, que é onde as categorias dos nomes novos são decididas
        if not con.execute("SELECT 1 FROM config WHERE chave = 'pluggy_ultima'").fetchone():
            print("primeira sincronização ainda não feita: rode `pitagoras sincronizar` no terminal")
            return 0
        args.sem_perguntar = True
    ate = date.today()
    try:
        if args.desde:
            desde = date.fromisoformat(args.desde)
        elif args.dias:
            desde = ate - timedelta(days=args.dias)
        else:
            desde = sincronizar.janela_padrao(con, ate)
    except ValueError:
        return _erro(f"data inválida: {args.desde} (use AAAA-MM-DD)", args)
    try:
        leitura = pluggy.ler(pluggy.Cliente(*pluggy.credenciais()), pluggy.itens_configurados(), desde, ate)
    except pluggy.PluggyErro as e:
        return _erro(str(e), args)

    try:
        categorias, ignorar = None, None
        if sys.stdin.isatty() and not (args.simular or args.json or args.sem_perguntar):
            # prévia sem gravar, perguntas, e só então grava de verdade
            previa = sincronizar.gravar(con, sincronizar.preparar(con, leitura, desde, ate))
            con.rollback()
            novos = [i for r in previa.relatorios() for i in r.novos]
            sem = [i for r in previa.relatorios() for i in r.sem_categoria]
            categorias, ignorar = _confirmar_reincidencias(con, novos)
            mais_cat, mais_ign = _perguntar_sem_categoria(con, sem)
            categorias.update(mais_cat)
            ignorar |= mais_ign
        res = sincronizar.gravar(con, sincronizar.preparar(con, leitura, desde, ate), categorias, ignorar)
        if not args.simular:
            sincronizar.registrar(con, ate, res)
    except (KeyboardInterrupt, EOFError):
        con.rollback()
        return _erro("sincronização cancelada, nada foi gravado", args)
    if args.simular:
        con.rollback()
    else:
        con.commit()

    plano = res.plano
    if args.automatico and not args.simular:
        _avisar_sincronizacao(res, leitura.avisos)
    if args.json:
        print(json.dumps({"desde": plano.desde, "ate": plano.ate, "avisos": leitura.avisos,
                          "reconhecidos": plano.reconhecidos, "descartados": plano.descartados,
                          "conta": vars(res.conta) if res.conta else None,
                          "cartao": vars(res.cartao) if res.cartao else None}, ensure_ascii=False))
        return 0

    cores = C(sys.stdout.isatty())
    if args.simular:
        print(f"  {cores.B}simulação: nada foi gravado{cores.R}")
    print(f"  {cores.B}Meu Pluggy{cores.R}  {desde:%d/%m/%Y} a {ate:%d/%m/%Y}")
    for a in leitura.avisos:
        print(f"  {cores.Y}{a}{cores.R}")
    print(f"  {plano.reconhecidos} saídas já estavam lançadas (marcadas com o banco)")
    for motivo, itens in plano.descartados.items():
        total = sum(i["valor_cents"] for i in itens)
        print(f"  {cores.D}{len(itens)} fora: {motivo} ({fmt(total)}){cores.R}")
        if args.detalhes:
            for i in itens:
                print(f"    {cores.D}{date.fromisoformat(i['data']):%d/%m/%y}  {fmt(i['valor_cents']):>12}"
                      f"  {i['banco']}  {i['descricao']}{cores.R}")
    for rel in res.relatorios():
        print()
        _imprimir_relatorio(rel)
    return 0


def _perguntar_sem_categoria(con, itens: list[dict]) -> tuple[dict, set]:
    """Para gasto que nem o histórico conhece: pergunta a categoria uma vez por
    nome. Vazio = decidir depois: fica pendente e volta na próxima
    sincronização (ver sincronizar.registrar)."""
    nomes = {c["id"]: c["nome"] for c in db.listar_categorias(con)}
    aceitas = {reincidencia.chave(t): i for i, n in nomes.items() for t in (i, n)}
    grupos: dict[str, list[dict]] = {}
    for item in itens:
        grupos.setdefault(reincidencia.chave(item["nome"]) or item["nome"], []).append(item)
    categorias: dict[str, str] = {}
    ignorar: set[str] = set()
    if grupos:
        print(f"\n  {len(itens)} gastos sem categoria conhecida ({', '.join(nomes)}; vazio = deixar para depois)")
    for itens_nome in grupos.values():
        print()
        for i in itens_nome:
            print(f"    {date.fromisoformat(i['data']):%d/%m}  {fmt(i['valor_cents']):>12}  {i['nome']}")
        cat = None
        while cat is None:
            texto = input("  Categoria? ").strip()
            if not texto:
                break
            cat = aceitas.get(reincidencia.chave(texto))
        for i in itens_nome:
            if cat:
                categorias[i["chave"]] = cat
    return categorias, ignorar


def _backup(con, rotulo: str) -> Path:
    """Cópia consistente do banco (API de backup do SQLite) em DATA_DIR/backups."""
    import sqlite3
    from datetime import datetime

    from ..config import DATA_DIR
    pasta = DATA_DIR / "backups"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"gastos-{rotulo}-{datetime.now():%Y%m%d-%H%M%S}.db"
    con.commit()
    copia = sqlite3.connect(destino)
    try:
        con.backup(copia)
    finally:
        copia.close()
    return destino


def _substituir_pela_pluggy(args, con) -> int:
    """Troca todos os lançamentos pelos da Pluggy (ver sincronizar.substituir)."""
    ate = date.today()
    try:
        desde = (date.fromisoformat(args.desde) if args.desde
                 else ate - timedelta(days=args.dias) if args.dias else date(ate.year - 1, ate.month, 1))
    except ValueError:
        return _erro(f"data inválida: {args.desde} (use AAAA-MM-DD)", args)
    try:
        leitura = pluggy.ler(pluggy.Cliente(*pluggy.credenciais()), pluggy.itens_configurados(), desde, ate)
    except pluggy.PluggyErro as e:
        return _erro(str(e), args)

    antes = con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0]
    if not args.simular and not args.confirmar:
        if not sys.stdin.isatty():
            return _erro("substituir apaga os lançamentos: confirme com --confirmar", args)
        print(f"  Isto apaga os {antes} lançamentos e recria a partir da Pluggy ({desde:%d/%m/%Y} a hoje).")
        print("  Um backup do banco é feito antes.")
        if input("  Digite SUBSTITUIR para continuar: ").strip() != "SUBSTITUIR":
            return _erro("cancelado, nada foi alterado", args)
    backup = None if args.simular else _backup(con, "antes-substituir")

    sub = sincronizar.substituir(con, leitura, desde, ate)
    if args.simular:
        con.rollback()
    else:
        con.commit()

    cores = C(sys.stdout.isatty())
    res = sub.resultado
    if args.simular:
        print(f"  {cores.B}simulação: nada foi gravado{cores.R}")
    else:
        print(f"  backup: {backup}")
    print(f"  {cores.B}Pitágoras recriado pela Pluggy{cores.R}  {desde:%d/%m/%Y} a {ate:%d/%m/%Y}")
    for a in leitura.avisos:
        print(f"  {cores.Y}{a}{cores.R}")
    novos = sum(r.inseridos for r in res.relatorios()) + sum(
        1 for r in res.relatorios() for a in r.assinaturas if a["acao"] == "criada")
    print(f"  {sub.removidos} lançamentos antigos removidos · {novos} lançados a partir da Pluggy")
    if sub.parcelamentos_desativados:
        print(f"  {sub.parcelamentos_desativados} parcelamentos cadastrados desativados "
              "(as parcelas agora vêm da fatura)")
    if sub.previsoes_removidas:
        print(f"  {sub.previsoes_removidas} previsões de assinatura sem cobrança em meses passados removidas")
    print("  categorias: " + " · ".join(f"{n} por {regra}" for regra, n in sub.categorias.items()))
    for motivo, itens in res.plano.descartados.items():
        print(f"  {cores.D}{len(itens)} fora: {motivo} ({fmt(sum(i['valor_cents'] for i in itens))}){cores.R}")
    linhas = con.execute(
        """SELECT c.rotulo, COALESCE(l.banco, '(sem banco)') AS banco, COUNT(*) AS n,
                  SUM(l.valor_cents + l.iof_cents) AS total
           FROM lancamento l JOIN ciclo c ON c.id = l.ciclo_id
           GROUP BY c.id, 2 ORDER BY c.inicio, 2""").fetchall() if not args.simular else []
    if linhas:
        print(f"\n  {'mês':<8}{'banco':<16}{'n':>4}{'total':>14}")
        for r in linhas:
            print(f"  {r['rotulo']:<8}{r['banco']:<16}{r['n']:>4}{fmt(r['total']):>14}")
    return 0


def _avisar_sincronizacao(res, avisos: list[str]) -> None:
    """Notificação do desktop quando a sincronização automática trouxe algo
    ou deixou algo para decidir. Sem notify-send, só a saída (vai para o log)."""
    import shutil
    import subprocess
    novos = sum(r.inseridos for r in res.relatorios())
    pendentes = sum(len(r.sem_categoria) for r in res.relatorios())
    partes = []
    if novos:
        partes.append(f"{novos} gasto{'s' if novos > 1 else ''} lançado{'s' if novos > 1 else ''}")
    if pendentes:
        partes.append(f"{pendentes} sem categoria: abra o painel e clique em 🏦 bancos")
    partes += avisos
    if not partes or not shutil.which("notify-send"):
        return
    subprocess.run(["notify-send", "-a", "Pitágoras", "Pitágoras · bancos", "\n".join(partes)],
                   check=False, timeout=10)


def cmd_pluggy(args, con) -> int:
    """Mostra conta e cartão do Meu Pluggy. Só leitura: o `con` só é lido, e
    só com --comparar."""
    ate = date.today()
    try:
        if args.desde:
            desde = date.fromisoformat(args.desde)
        elif args.dias is None and args.comparar:
            # sem janela pedida, compara desde o primeiro lançamento do Pitágoras
            primeiro = con.execute("SELECT MIN(data) FROM lancamento").fetchone()[0]
            desde = date.fromisoformat(primeiro) if primeiro else ate - timedelta(days=30)
        else:
            desde = ate - timedelta(days=args.dias or 30)
    except ValueError:
        return _erro(f"data inválida: {args.desde} (use AAAA-MM-DD)", args)
    try:
        cliente = pluggy.Cliente(*pluggy.credenciais())
        leitura = pluggy.ler(cliente, pluggy.itens_configurados(), desde, ate)
    except pluggy.PluggyErro as e:
        return _erro(str(e), args)

    if args.comparar:
        return _pluggy_comparar(args, con, leitura, desde, ate)
    if args.json:
        print(json.dumps(leitura.como_dict(), ensure_ascii=False))
        return 0

    cores = C(sys.stdout.isatty())
    print(f"  {cores.B}Open Finance (Meu Pluggy){cores.R}  {desde:%d/%m/%Y} a {ate:%d/%m/%Y}"
          f"  {cores.D}só leitura, nada é gravado no Pitágoras{cores.R}")
    for a in leitura.avisos:
        print(f"  {cores.Y}{a}{cores.R}")
    for c in leitura.contas:
        saldo = "fatura em aberto" if c.tipo == "cartao" else "saldo"
        print(f"\n  {cores.B}{c.banco} · {c.nome}{cores.R}  {saldo} {fmt(c.saldo_cents)}")
        print(f"    {cores.D}saídas {fmt(c.saidas_cents)} · entradas {fmt(c.entradas_cents)}"
              f" · {len(c.transacoes)} movimentos{cores.R}")
        if args.resumo:
            continue
        for t in c.transacoes:
            cor = cores.G if t.valor_cents > 0 else ""
            extra = []
            if t.parcela:
                extra.append(f"parcela {t.parcela}")
            if t.status == "PENDING":
                extra.append("pendente")
            obs = f"  {cores.D}{', '.join(extra)}{cores.R}" if extra else ""
            print(f"    {date.fromisoformat(t.data):%d/%m}  {cor}{fmt(t.valor_cents):>13}{cores.R}"
                  f"  {t.descricao}{obs}")
    if not leitura.contas:
        print("  nenhuma conta encontrada nos itens configurados")
    return 0


def _pluggy_comparar(args, con, leitura, desde: date, ate: date) -> int:
    from dataclasses import asdict

    from .. import comparar
    comp = comparar.comparar(leitura, con, desde, ate)
    if args.json:
        print(json.dumps(asdict(comp), ensure_ascii=False))
        return 0

    cores = C(sys.stdout.isatty())
    print(f"  {cores.B}Pluggy x Pitágoras{cores.R}  {desde:%d/%m/%Y} a {ate:%d/%m/%Y}"
          f"  {cores.D}só leitura dos dois lados{cores.R}")
    for a in leitura.avisos:
        print(f"  {cores.Y}{a}{cores.R}")
    print(f"\n  {'mês':<8}{'Pluggy (saídas)':>24}{'Pitágoras':>24}{'casados':>10}")
    for m in comp.meses:
        print(f"  {m.mes:<8}{m.pluggy_n:>5} {fmt(m.pluggy_cents):>18}"
              f"{m.pitagoras_n:>5} {fmt(m.pitagoras_cents):>18}{m.casados:>10}")

    soma = lambda itens: fmt(sum(i.valor_cents for i in itens))
    rotulo = {"iof": "IOF", "nao_gasto": "fatura/aplicação", "transferencia": "Pix para você mesmo"}
    print(f"\n  {comp.casados} saídas da Pluggy batem com lançamentos do Pitágoras")
    print(f"  {len(comp.so_pluggy)} só na Pluggy ({soma(comp.so_pluggy)})")
    print(f"  {len(comp.so_pitagoras)} só no Pitágoras ({soma(comp.so_pitagoras)})")
    for tipo, nome in rotulo.items():
        itens = [i for i in comp.fora_da_conta if i.tipo == tipo]
        if itens:
            print(f"  {cores.D}fora da conta: {len(itens)} {nome} ({soma(itens)}){cores.R}")
    if not args.detalhes:
        print(f"  {cores.D}use --detalhes para ver cada um{cores.R}")
        return 0

    quando = lambda iso: date.fromisoformat(iso).strftime("%d/%m/%y")
    print(f"\n  {cores.B}só na Pluggy{cores.R}")
    for i in comp.so_pluggy:
        print(f"    {quando(i.data)}  {fmt(i.valor_cents):>12}  {i.banco} {i.meio:<7} {i.descricao}")
    if comp.fora_da_conta:
        print(f"\n  {cores.B}fora da conta{cores.R}")
        for i in comp.fora_da_conta:
            print(f"    {cores.D}{quando(i.data)}  {fmt(i.valor_cents):>12}  {i.banco} {i.meio:<7}"
                  f" {rotulo[i.tipo]:<20} {i.descricao}{cores.R}")
    print(f"\n  {cores.B}só no Pitágoras{cores.R}")
    for i in comp.so_pitagoras:
        print(f"    {quando(i.data)}  {fmt(i.valor_cents):>12}  {i.meio:<7} {i.origem:<12} {i.descricao}")
    return 0


def registrar(sub) -> None:
    sy = sub.add_parser("sincronizar", help="traz os gastos do Meu Pluggy (Open Finance)")
    sy.add_argument("--dias", type=int, help="janela a partir de hoje (padrão: desde a última sincronização)")
    sy.add_argument("--desde", help="data inicial AAAA-MM-DD")
    sy.add_argument("--simular", action="store_true", help="mostra o que faria e não grava nada")
    sy.add_argument("--sem-perguntar", action="store_true",
                    help="aceita a categoria do histórico e deixa os sem categoria para depois")
    sy.add_argument("--detalhes", action="store_true", help="lista o que ficou de fora e por quê")
    sy.add_argument("--substituir", action="store_true",
                    help="apaga os lançamentos e recria tudo pela Pluggy (faz backup antes; padrão: 12 meses)")
    sy.add_argument("--confirmar", action="store_true", help="com --substituir: não pergunta")
    sy.add_argument("--automatico", action="store_true",
                    help="para o timer: sem perguntas, avisa por notificação; não roda antes da 1ª sincronização")
    sy.add_argument("--json", action="store_true")
    sy.set_defaults(func=cmd_sincronizar)

    pl = sub.add_parser("pluggy", help="mostra conta e cartão do Meu Pluggy (só leitura)")
    pl.add_argument("--dias", type=int, help="janela a partir de hoje (padrão 30)")
    pl.add_argument("--desde", help="data inicial AAAA-MM-DD, no lugar de --dias")
    pl.add_argument("--resumo", action="store_true", help="só saldos e totais, sem a lista")
    pl.add_argument("--comparar", action="store_true",
                    help="compara com os lançamentos do Pitágoras (padrão: desde o primeiro)")
    pl.add_argument("--detalhes", action="store_true", help="com --comparar: lista cada diferença")
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(func=cmd_pluggy)
