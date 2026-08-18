"""Banco SQLite: schema, conexão e consultas.

Sem ORM de propósito. As consultas aqui são agregações por ciclo e categoria —
exatamente o que SQL faz bem, e o que os SUMIF encadeados da planilha faziam
mal. O arquivo do banco é um só, então backup é copiar um arquivo.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

from . import ciclo as ciclo_mod
from .config import DB_PATH, DIA_FECHAMENTO, garantir_dirs

SCHEMA_VERSAO = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS categoria (
    id     TEXT PRIMARY KEY,
    nome   TEXT NOT NULL,
    ordem  INTEGER NOT NULL DEFAULT 0,
    ativa  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS ciclo (
    id                 INTEGER PRIMARY KEY,
    rotulo             TEXT NOT NULL UNIQUE,
    inicio             TEXT NOT NULL,
    fim                TEXT NOT NULL,
    recebimento_cents  INTEGER NOT NULL DEFAULT 0,
    fechado            INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orcamento (
    ciclo_id     INTEGER NOT NULL REFERENCES ciclo(id) ON DELETE CASCADE,
    categoria_id TEXT    NOT NULL REFERENCES categoria(id),
    pct          REAL    NOT NULL,
    PRIMARY KEY (ciclo_id, categoria_id)
);

CREATE TABLE IF NOT EXISTS assinatura (
    id           INTEGER PRIMARY KEY,
    nome         TEXT NOT NULL UNIQUE,
    valor_cents  INTEGER NOT NULL,
    iof_cents    INTEGER NOT NULL DEFAULT 0,
    categoria_id TEXT NOT NULL REFERENCES categoria(id),
    ativa        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS parcelamento (
    id                INTEGER PRIMARY KEY,
    nome              TEXT NOT NULL,
    valor_cents       INTEGER NOT NULL,
    iof_cents         INTEGER NOT NULL DEFAULT 0,
    categoria_id      TEXT NOT NULL REFERENCES categoria(id),
    n_parcelas        INTEGER NOT NULL,
    ciclo_inicial_id  INTEGER NOT NULL REFERENCES ciclo(id),
    ativo             INTEGER NOT NULL DEFAULT 1,
    criado_em         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lancamento (
    id             INTEGER PRIMARY KEY,
    ciclo_id       INTEGER NOT NULL REFERENCES ciclo(id) ON DELETE CASCADE,
    data           TEXT NOT NULL,
    nome           TEXT NOT NULL,
    categoria_id   TEXT NOT NULL REFERENCES categoria(id),
    valor_cents    INTEGER NOT NULL,
    iof_cents      INTEGER NOT NULL DEFAULT 0,
    origem         TEXT NOT NULL DEFAULT 'manual',
    assinatura_id  INTEGER REFERENCES assinatura(id),
    parcelamento_id INTEGER REFERENCES parcelamento(id),
    parcela_num    INTEGER,
    criado_em      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_lanc_ciclo ON lancamento(ciclo_id);
CREATE INDEX IF NOT EXISTS ix_lanc_data  ON lancamento(data);
CREATE INDEX IF NOT EXISTS ix_lanc_cat   ON lancamento(categoria_id);

CREATE TABLE IF NOT EXISTS indicador (
    serie      INTEGER NOT NULL,
    data       TEXT NOT NULL,
    valor      REAL NOT NULL,
    buscado_em TEXT NOT NULL,
    PRIMARY KEY (serie, data)
);

CREATE TABLE IF NOT EXISTS config (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""

CATEGORIAS_PADRAO = [
    ("investimento", "Investimento", 1, 0.10),
    ("educacao",     "Educação",     2, 0.15),
    ("lazer",        "Lazer",        3, 0.35),
    ("assinaturas",  "Assinaturas",  4, 0.30),
    ("jogos",        "Jogos",        5, 0.10),
]


def conectar(caminho: Path | None = None) -> sqlite3.Connection:
    garantir_dirs()
    alvo = Path(caminho) if caminho else DB_PATH
    alvo.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(alvo, detect_types=0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def migrar(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA)
    atual = con.execute("SELECT valor FROM config WHERE chave='schema_versao'").fetchone()
    versao = int(atual["valor"]) if atual else 0

    if versao == 0:
        con.executemany(
            "INSERT OR IGNORE INTO categoria (id, nome, ordem) VALUES (?,?,?)",
            [(i, n, o) for i, n, o, _ in CATEGORIAS_PADRAO],
        )
        versao = SCHEMA_VERSAO  # banco novo já nasce com o schema atual

    if versao < 2:
        # parcelamento_id/parcela_num não existiam antes da v2 — a tabela
        # lancamento de um banco já existente não ganha coluna nova sozinha
        # só por a SCHEMA ter mudado (CREATE TABLE IF NOT EXISTS é um no-op).
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(lancamento)")}
        if "parcelamento_id" not in colunas:
            con.execute("ALTER TABLE lancamento ADD COLUMN parcelamento_id INTEGER REFERENCES parcelamento(id)")
        if "parcela_num" not in colunas:
            con.execute("ALTER TABLE lancamento ADD COLUMN parcela_num INTEGER")
        versao = 2

    con.execute(
        """INSERT INTO config (chave, valor) VALUES ('schema_versao', ?)
           ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor""",
        (str(versao),),
    )
    con.commit()


@contextmanager
def sessao(caminho: Path | None = None) -> Iterator[sqlite3.Connection]:
    con = conectar(caminho)
    try:
        migrar(con)
        yield con
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------- ciclos

def obter_ciclo(con: sqlite3.Connection, rotulo: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM ciclo WHERE rotulo = ?", (rotulo,)).fetchone()


def ciclo_para_data(con: sqlite3.Connection, d: date) -> sqlite3.Row | None:
    """Acha o ciclo cujo intervalo contém a data — respeita intervalos custom."""
    return con.execute(
        "SELECT * FROM ciclo WHERE ? BETWEEN inicio AND fim ORDER BY fim LIMIT 1",
        (d.isoformat(),),
    ).fetchone()


def criar_ciclo(
    con: sqlite3.Connection,
    rotulo: str,
    recebimento_cents: int,
    inicio: date | None = None,
    fim: date | None = None,
    orcamentos: dict[str, float] | None = None,
) -> int:
    if inicio is None or fim is None:
        inicio, fim = ciclo_mod.intervalo_canonico(rotulo, DIA_FECHAMENTO)
    cur = con.execute(
        "INSERT INTO ciclo (rotulo, inicio, fim, recebimento_cents) VALUES (?,?,?,?)",
        (rotulo, inicio.isoformat(), fim.isoformat(), recebimento_cents),
    )
    ciclo_id = int(cur.lastrowid)

    if orcamentos is None:
        anterior = con.execute(
            "SELECT id FROM ciclo WHERE id != ? ORDER BY fim DESC LIMIT 1", (ciclo_id,)
        ).fetchone()
        if anterior:
            orcamentos = {
                r["categoria_id"]: r["pct"]
                for r in con.execute(
                    "SELECT categoria_id, pct FROM orcamento WHERE ciclo_id = ?",
                    (anterior["id"],),
                )
            }
        else:
            orcamentos = {i: p for i, _, _, p in CATEGORIAS_PADRAO}

    con.executemany(
        "INSERT INTO orcamento (ciclo_id, categoria_id, pct) VALUES (?,?,?)",
        [(ciclo_id, cat, pct) for cat, pct in orcamentos.items()],
    )
    return ciclo_id


def garantir_ciclo_para_data(con: sqlite3.Connection, d: date) -> sqlite3.Row:
    """Devolve o ciclo da data, criando-o (herdando o orçamento anterior) se preciso."""
    achado = ciclo_para_data(con, d)
    if achado:
        return achado

    rotulo = ciclo_mod.rotulo_para_data(d, DIA_FECHAMENTO)
    existente = obter_ciclo(con, rotulo)
    if existente:
        return existente

    ultimo = con.execute(
        "SELECT recebimento_cents FROM ciclo ORDER BY fim DESC LIMIT 1"
    ).fetchone()
    criar_ciclo(con, rotulo, ultimo["recebimento_cents"] if ultimo else 0)
    return obter_ciclo(con, rotulo)  # type: ignore[return-value]


def listar_ciclos(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("SELECT * FROM ciclo ORDER BY fim DESC").fetchall()


def ciclo_atual(con: sqlite3.Connection, hoje: date | None = None) -> sqlite3.Row | None:
    hoje = hoje or date.today()
    return ciclo_para_data(con, hoje) or con.execute(
        "SELECT * FROM ciclo ORDER BY fim DESC LIMIT 1"
    ).fetchone()


# ---------------------------------------------------------- lançamentos

def inserir_lancamento(
    con: sqlite3.Connection,
    d: date,
    nome: str,
    categoria_id: str,
    valor_cents: int,
    iof_cents: int = 0,
    origem: str = "manual",
    assinatura_id: int | None = None,
) -> int:
    c = garantir_ciclo_para_data(con, d)
    cur = con.execute(
        """INSERT INTO lancamento
           (ciclo_id, data, nome, categoria_id, valor_cents, iof_cents,
            origem, assinatura_id, criado_em)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (c["id"], d.isoformat(), nome, categoria_id, valor_cents, iof_cents,
         origem, assinatura_id, datetime.now().isoformat(timespec="seconds")),
    )
    return int(cur.lastrowid)


def listar_lancamentos(
    con: sqlite3.Connection, ciclo_id: int, categoria_id: str | None = None
) -> list[sqlite3.Row]:
    sql = """SELECT l.*, c.nome AS categoria_nome
             FROM lancamento l JOIN categoria c ON c.id = l.categoria_id
             WHERE l.ciclo_id = ?"""
    args: list = [ciclo_id]
    if categoria_id:
        sql += " AND l.categoria_id = ?"
        args.append(categoria_id)
    return con.execute(sql + " ORDER BY l.data DESC, l.id DESC", args).fetchall()


def remover_lancamento(con: sqlite3.Connection, lanc_id: int) -> bool:
    return con.execute("DELETE FROM lancamento WHERE id = ?", (lanc_id,)).rowcount > 0


# ------------------------------------------------------------ agregações

def resumo_categorias(con: sqlite3.Connection, ciclo_id: int) -> list[dict]:
    """Gasto por categoria contra o orçamento — o SUMIF da planilha, em SQL.

    LEFT JOIN a partir de categoria para que uma categoria sem nenhum
    lançamento (investimento, no ciclo importado) apareça zerada em vez de
    sumir do relatório.
    """
    rec = con.execute(
        "SELECT recebimento_cents FROM ciclo WHERE id = ?", (ciclo_id,)
    ).fetchone()["recebimento_cents"]

    linhas = con.execute(
        """SELECT c.id, c.nome, c.ordem,
                  COALESCE(o.pct, 0) AS pct,
                  COALESCE(SUM(l.valor_cents + l.iof_cents), 0) AS gasto_cents,
                  COUNT(l.id) AS n
           FROM categoria c
           LEFT JOIN orcamento  o ON o.categoria_id = c.id AND o.ciclo_id = ?
           LEFT JOIN lancamento l ON l.categoria_id = c.id AND l.ciclo_id = ?
           WHERE c.ativa = 1
           GROUP BY c.id, c.nome, c.ordem, o.pct
           ORDER BY c.ordem""",
        (ciclo_id, ciclo_id),
    ).fetchall()

    out = []
    for r in linhas:
        orcado = round(rec * r["pct"])
        gasto = r["gasto_cents"]
        out.append({
            "id": r["id"],
            "nome": r["nome"],
            "pct_orcado": r["pct"],
            "orcado_cents": orcado,
            "gasto_cents": gasto,
            "n": r["n"],
            "pct_do_orcamento": (gasto / orcado * 100) if orcado else 0.0,
            "pct_do_recebimento": (gasto / rec * 100) if rec else 0.0,
            "saldo_cents": orcado - gasto,
            "estado": _estado(gasto, orcado),
        })
    return out


def _estado(gasto: int, orcado: int) -> str:
    if orcado <= 0:
        return "good" if gasto == 0 else "crit"
    p = gasto / orcado * 100
    return "crit" if p > 100 else "warn" if p >= 85 else "good"


def totais_ciclo(con: sqlite3.Connection, ciclo_id: int) -> dict:
    r = con.execute(
        """SELECT COALESCE(SUM(valor_cents),0) AS valor,
                  COALESCE(SUM(iof_cents),0)   AS iof,
                  COUNT(*)                     AS n
           FROM lancamento WHERE ciclo_id = ?""",
        (ciclo_id,),
    ).fetchone()
    c = con.execute("SELECT * FROM ciclo WHERE id = ?", (ciclo_id,)).fetchone()
    total = r["valor"] + r["iof"]
    rec = c["recebimento_cents"]
    return {
        "total_cents": total,
        "iof_cents": r["iof"],
        "n": r["n"],
        "recebimento_cents": rec,
        "saldo_cents": rec - total,
        "pct": (total / rec * 100) if rec else 0.0,
        "estado": _estado(total, rec),
    }


def serie_diaria(con: sqlite3.Connection, ciclo_id: int) -> list[dict]:
    """Acumulado dia a dia dentro do ciclo, para o gráfico de queima."""
    c = con.execute("SELECT * FROM ciclo WHERE id = ?", (ciclo_id,)).fetchone()
    inicio = date.fromisoformat(c["inicio"])
    fim = date.fromisoformat(c["fim"])

    por_dia = {
        r["data"]: r["t"]
        for r in con.execute(
            """SELECT data, SUM(valor_cents + iof_cents) AS t
               FROM lancamento WHERE ciclo_id = ? GROUP BY data""",
            (ciclo_id,),
        )
    }

    out, acc = [], 0
    d, i = inicio, 0
    while d <= fim:
        acc += por_dia.get(d.isoformat(), 0)
        out.append({"dia": i, "data": d.isoformat(), "acumulado_cents": acc})
        d = date.fromordinal(d.toordinal() + 1)
        i += 1
    return out


def historico_mensal(con: sqlite3.Connection) -> list[dict]:
    """A aba Resumo da planilha: uma linha por ciclo, uma coluna por categoria."""
    out = []
    for c in con.execute("SELECT * FROM ciclo ORDER BY fim").fetchall():
        cats = {
            r["categoria_id"]: r["t"]
            for r in con.execute(
                """SELECT categoria_id, SUM(valor_cents + iof_cents) AS t
                   FROM lancamento WHERE ciclo_id = ? GROUP BY categoria_id""",
                (c["id"],),
            )
        }
        out.append({
            "rotulo": c["rotulo"],
            "inicio": c["inicio"],
            "fim": c["fim"],
            "recebimento_cents": c["recebimento_cents"],
            "categorias": cats,
            "total_cents": sum(cats.values()),
        })
    return out


# ------------------------------------------------------------ categorias

def listar_categorias(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("SELECT * FROM categoria WHERE ativa=1 ORDER BY ordem").fetchall()


def sugerir_categoria(con: sqlite3.Connection, nome: str) -> str | None:
    """Chuta a categoria pelo histórico: qual foi mais usada para esse nome.

    Tenta o nome inteiro primeiro e depois cada palavra, do mais específico
    para o mais genérico — 'padaria avila' casa com 'padaria' quando o nome
    completo é inédito.
    """
    alvo = nome.strip().lower()
    if not alvo:
        return None

    exato = con.execute(
        """SELECT categoria_id, COUNT(*) n FROM lancamento
           WHERE LOWER(nome) = ? GROUP BY categoria_id ORDER BY n DESC LIMIT 1""",
        (alvo,),
    ).fetchone()
    if exato:
        return exato["categoria_id"]

    for palavra in sorted(alvo.split(), key=len, reverse=True):
        if len(palavra) < 3:
            continue
        achado = con.execute(
            """SELECT categoria_id, COUNT(*) n FROM lancamento
               WHERE LOWER(nome) LIKE ? GROUP BY categoria_id ORDER BY n DESC LIMIT 1""",
            (f"%{palavra}%",),
        ).fetchone()
        if achado:
            return achado["categoria_id"]
    return None


# ----------------------------------------------------------- assinaturas

def listar_assinaturas(con: sqlite3.Connection, so_ativas: bool = True) -> list[sqlite3.Row]:
    sql = "SELECT * FROM assinatura"
    if so_ativas:
        sql += " WHERE ativa = 1"
    return con.execute(sql + " ORDER BY valor_cents DESC").fetchall()


def upsert_assinatura(
    con: sqlite3.Connection, nome: str, valor_cents: int,
    iof_cents: int = 0, categoria_id: str = "assinaturas",
) -> int:
    con.execute(
        """INSERT INTO assinatura (nome, valor_cents, iof_cents, categoria_id)
           VALUES (?,?,?,?)
           ON CONFLICT(nome) DO UPDATE SET
             valor_cents=excluded.valor_cents,
             iof_cents=excluded.iof_cents,
             categoria_id=excluded.categoria_id""",
        (nome, valor_cents, iof_cents, categoria_id),
    )
    return int(con.execute("SELECT id FROM assinatura WHERE nome=?", (nome,)).fetchone()["id"])


def lancar_assinaturas(con: sqlite3.Connection, ciclo_id: int, quando: date) -> list[int]:
    """Materializa as assinaturas ativas como lançamentos do ciclo.

    Idempotente: se uma assinatura já foi lançada neste ciclo, é pulada — dá
    para rodar de novo depois de cadastrar um serviço novo sem duplicar nada.
    """
    ja = {
        r["assinatura_id"]
        for r in con.execute(
            "SELECT DISTINCT assinatura_id FROM lancamento WHERE ciclo_id=? AND assinatura_id IS NOT NULL",
            (ciclo_id,),
        )
    }
    criados = []
    for a in listar_assinaturas(con):
        if a["id"] in ja:
            continue
        cur = con.execute(
            """INSERT INTO lancamento
               (ciclo_id, data, nome, categoria_id, valor_cents, iof_cents,
                origem, assinatura_id, criado_em)
               VALUES (?,?,?,?,?,?,'assinatura',?,?)""",
            (ciclo_id, quando.isoformat(), a["nome"], a["categoria_id"],
             a["valor_cents"], a["iof_cents"], a["id"],
             datetime.now().isoformat(timespec="seconds")),
        )
        criados.append(int(cur.lastrowid))
    return criados


# --------------------------------------------------------- parcelamentos

def registrar_parcelamento(
    con: sqlite3.Connection,
    nome: str,
    valor_cents: int,
    n_parcelas: int,
    categoria_id: str,
    iof_cents: int = 0,
    data_compra: date | None = None,
) -> dict:
    """Cadastra uma compra parcelada e lança as parcelas até o ciclo atual.

    A primeira parcela cai no ciclo da data de compra, pela mesma regra de
    qualquer lançamento (rotulo_para_data). Se a compra é retroativa — a data
    caiu num ciclo que já existe e já não é o mais recente —, as parcelas que
    já teriam saído são lançadas de uma vez nos ciclos correspondentes
    (mesmo fechados), para o total desses ciclos bater com a fatura de
    verdade em vez de ficar sub-registrado. Dali em diante — e para uma
    compra não retroativa, desde a segunda parcela — quem materializa é
    lancar_parcelamentos(), chamada por `gastos ciclo novo` a cada ciclo
    novo, do mesmo jeito que lancar_assinaturas().

    Devolve {'id', 'parcelas_lancadas', 'ciclos'} — quantas parcelas saíram
    agora e em quais ciclos, para quem chamou poder avisar o usuário.
    """
    data_compra = data_compra or date.today()
    ciclo_inicial = garantir_ciclo_para_data(con, data_compra)

    cur = con.execute(
        """INSERT INTO parcelamento
           (nome, valor_cents, iof_cents, categoria_id, n_parcelas, ciclo_inicial_id, criado_em)
           VALUES (?,?,?,?,?,?,?)""",
        (nome, valor_cents, iof_cents, categoria_id, n_parcelas, ciclo_inicial["id"],
         datetime.now().isoformat(timespec="seconds")),
    )
    parc_id = int(cur.lastrowid)

    # Todo ciclo que já existe do inicial em diante — inclusive fechados —
    # até o mais recente cadastrado. O que passar disso (parcelas ainda sem
    # ciclo) fica para lancar_parcelamentos() materializar quando o ciclo for
    # criado.
    alvo = con.execute(
        "SELECT * FROM ciclo WHERE fim >= ? ORDER BY fim LIMIT ?",
        (ciclo_inicial["fim"], n_parcelas),
    ).fetchall()

    for i, c in enumerate(alvo, start=1):
        quando = data_compra if i == 1 else date.fromisoformat(c["inicio"])
        con.execute(
            """INSERT INTO lancamento
               (ciclo_id, data, nome, categoria_id, valor_cents, iof_cents,
                origem, parcelamento_id, parcela_num, criado_em)
               VALUES (?,?,?,?,?,?,'parcelamento',?,?,?)""",
            (c["id"], quando.isoformat(), nome, categoria_id, valor_cents, iof_cents,
             parc_id, i, datetime.now().isoformat(timespec="seconds")),
        )

    if len(alvo) >= n_parcelas:
        con.execute("UPDATE parcelamento SET ativo=0 WHERE id=?", (parc_id,))

    return {"id": parc_id, "parcelas_lancadas": len(alvo), "ciclos": [c["rotulo"] for c in alvo]}


def listar_parcelamentos(con: sqlite3.Connection, so_ativos: bool = True) -> list[dict]:
    """Parcelamentos com o progresso já contado (quantas parcelas saíram)."""
    sql = """SELECT p.*, COUNT(l.id) AS parcelas_lancadas
             FROM parcelamento p LEFT JOIN lancamento l ON l.parcelamento_id = p.id"""
    if so_ativos:
        sql += " WHERE p.ativo = 1"
    sql += " GROUP BY p.id ORDER BY p.criado_em DESC"
    return [dict(r) for r in con.execute(sql)]


def lancar_parcelamentos(con: sqlite3.Connection, ciclo_id: int, quando: date) -> list[int]:
    """Materializa a próxima parcela de cada parcelamento ativo neste ciclo.

    Idempotente como lancar_assinaturas: se este ciclo já tem a parcela do
    parcelamento, pula. Desativa sozinho quando a última parcela sai — depois
    disso o parcelamento para de aparecer em ciclos novos.
    """
    ja = {
        r["parcelamento_id"]
        for r in con.execute(
            "SELECT DISTINCT parcelamento_id FROM lancamento WHERE ciclo_id=? AND parcelamento_id IS NOT NULL",
            (ciclo_id,),
        )
    }
    criados = []
    for p in con.execute("SELECT * FROM parcelamento WHERE ativo = 1").fetchall():
        if p["id"] in ja:
            continue
        lancadas = con.execute(
            "SELECT COUNT(*) n FROM lancamento WHERE parcelamento_id = ?", (p["id"],)
        ).fetchone()["n"]
        if lancadas >= p["n_parcelas"]:
            con.execute("UPDATE parcelamento SET ativo=0 WHERE id=?", (p["id"],))
            continue

        num = lancadas + 1
        cur = con.execute(
            """INSERT INTO lancamento
               (ciclo_id, data, nome, categoria_id, valor_cents, iof_cents,
                origem, parcelamento_id, parcela_num, criado_em)
               VALUES (?,?,?,?,?,?,'parcelamento',?,?,?)""",
            (ciclo_id, quando.isoformat(), p["nome"], p["categoria_id"],
             p["valor_cents"], p["iof_cents"], p["id"], num,
             datetime.now().isoformat(timespec="seconds")),
        )
        criados.append(int(cur.lastrowid))
        if num >= p["n_parcelas"]:
            con.execute("UPDATE parcelamento SET ativo=0 WHERE id=?", (p["id"],))
    return criados
