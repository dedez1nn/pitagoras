"""Banco SQLite: schema, conexão e consultas.

Sem ORM de propósito. As consultas aqui são agregações por mês e categoria —
exatamente o que SQL faz bem, e o que os SUMIF encadeados da planilha faziam
mal. O arquivo do banco é um só, então backup é copiar um arquivo.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator

from . import ciclo as ciclo_mod
from .config import DB_PATH, DIA_FECHAMENTO, garantir_dirs

SCHEMA_VERSAO = 9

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
    fechado            INTEGER NOT NULL DEFAULT 0,
    conta_inicio       TEXT,
    recebimento_manual INTEGER NOT NULL DEFAULT 0   -- 1 = digitado: a sincronização não recalcula
);

-- Entradas das fontes de renda (Pluggy): a base do recebimento de cada mês.
CREATE TABLE IF NOT EXISTS entrada_banco (
    pluggy_id   TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    valor_cents INTEGER NOT NULL,
    descricao   TEXT,
    banco       TEXT,
    rotulo      TEXT     -- mês em que conta, quando escolhido à mão (adiantamento)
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
    investida         INTEGER NOT NULL DEFAULT 0,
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
    criado_em      TEXT NOT NULL,
    meio           TEXT NOT NULL DEFAULT 'conta',
    banco          TEXT,          -- "Banco Inter", "Nu Pagamentos"...; nulo = não sabido
    pluggy_id      TEXT,          -- transação da Pluggy que deu origem ou confirmou
    grupo          TEXT,          -- tipo de gasto informado pelo banco ("Comer fora"...)
    aplicado_cents INTEGER        -- aplicação abatida por resgates: o valor aplicado de fato
);

-- Resgates que o banco informa (Pluggy). Não são lançamento: abatem as
-- aplicações anteriores (ver sincronizar.abater_resgates).
CREATE TABLE IF NOT EXISTS resgate_banco (
    pluggy_id   TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    valor_cents INTEGER NOT NULL,
    descricao   TEXT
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

-- total de cada fatura do cartão importada, para reconhecer o pagamento dela
-- no extrato da conta. `ate` é a compra mais recente do arquivo que deu o total.
CREATE TABLE IF NOT EXISTS fatura (
    vencimento  TEXT PRIMARY KEY,
    total_cents INTEGER NOT NULL,
    ate         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resgate (
    id            INTEGER PRIMARY KEY,
    data          TEXT NOT NULL,
    valor_cents   INTEGER NOT NULL,
    nome          TEXT,
    lancamento_id INTEGER REFERENCES lancamento(id) ON DELETE SET NULL,
    criado_em     TEXT NOT NULL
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

    if versao < 3:
        # investida não existia antes da v3, mesmo motivo do bloco acima.
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(parcelamento)")}
        if "investida" not in colunas:
            con.execute("ALTER TABLE parcelamento ADD COLUMN investida INTEGER NOT NULL DEFAULT 0")
        versao = 3

    if versao < 4:
        # meio (conta | cartao) e conta_inicio (data do recebimento) não
        # existiam antes da v4. Lançamento de assinatura ou parcelamento já era
        # do cartão; o resto fica como conta e o importador corrige o que for
        # do Nubank (ver reclassificar_meio).
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(lancamento)")}
        if "meio" not in colunas:
            con.execute("ALTER TABLE lancamento ADD COLUMN meio TEXT NOT NULL DEFAULT 'conta'")
            con.execute("""UPDATE lancamento SET meio = 'cartao'
                           WHERE assinatura_id IS NOT NULL OR parcelamento_id IS NOT NULL
                              OR origem IN ('assinatura', 'parcelamento', 'import')""")
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(ciclo)")}
        if "conta_inicio" not in colunas:
            con.execute("ALTER TABLE ciclo ADD COLUMN conta_inicio TEXT")
        versao = 4

    if versao < 5:
        # banco e pluggy_id (sincronização com o Meu Pluggy). Os lançamentos que
        # já existiam ficam sem banco até a sincronização reconhecê-los.
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(lancamento)")}
        if "banco" not in colunas:
            con.execute("ALTER TABLE lancamento ADD COLUMN banco TEXT")
        if "pluggy_id" not in colunas:
            con.execute("ALTER TABLE lancamento ADD COLUMN pluggy_id TEXT")
        versao = 5

    if versao < 6:
        # grupo: o tipo de gasto que o banco informa (comer fora, mercado,
        # transporte...), mais fino que a categoria do orçamento. Usado pelo
        # relatório de evolução; quem não veio da Pluggy fica sem grupo.
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(lancamento)")}
        if "grupo" not in colunas:
            con.execute("ALTER TABLE lancamento ADD COLUMN grupo TEXT")
        versao = 6

    if versao < 7:
        # aplicado_cents: dinheiro que foi para o CDB e voltou para pagar a
        # fatura não é investimento; a aplicação passa a valer o que ficou
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(lancamento)")}
        if "aplicado_cents" not in colunas:
            con.execute("ALTER TABLE lancamento ADD COLUMN aplicado_cents INTEGER")
        versao = 7

    if versao < 8:
        # recebimento pelas entradas reais (sincronizar.atualizar_recebimentos);
        # o que já estava cadastrado conta como automático
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(ciclo)")}
        if "recebimento_manual" not in colunas:
            con.execute("ALTER TABLE ciclo ADD COLUMN recebimento_manual INTEGER NOT NULL DEFAULT 0")
        versao = 8

    if versao < 9:
        colunas = {r["name"] for r in con.execute("PRAGMA table_info(entrada_banco)")}
        if "rotulo" not in colunas:
            con.execute("ALTER TABLE entrada_banco ADD COLUMN rotulo TEXT")
        versao = 9

    # fora do SCHEMA porque num banco antigo a coluna só existe depois do ALTER
    con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS ix_lanc_pluggy
                   ON lancamento(pluggy_id) WHERE pluggy_id IS NOT NULL""")

    con.execute(
        """INSERT INTO config (chave, valor) VALUES ('schema_versao', ?)
           ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor""",
        (str(versao),),
    )
    con.commit()


# ---------------------------------------------------------------- backup
#
# As cópias ficam em backups/, ao lado do banco. A do dia sai sozinha na
# primeira sessão de cada dia (a waybar abre uma a cada 5 minutos) e só as
# DIARIOS_MANTIDOS mais recentes ficam. As de antes de uma operação grande
# (`fazer_backup` com um rótulo) nunca são apagadas.

DIARIOS_MANTIDOS = 14
_PREFIXO_DIARIO = "gastos-diario-"


def _arquivo_do_banco(con: sqlite3.Connection) -> Path | None:
    nome = con.execute("PRAGMA database_list").fetchone()["file"]
    return Path(nome) if nome else None   # vazio = banco em memória


def _copiar(con: sqlite3.Connection, destino: Path) -> Path:
    """Cópia consistente (API de backup do SQLite, inclui o WAL). Escreve num
    temporário e renomeia, para nunca deixar uma cópia pela metade."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".tmp")
    copia = sqlite3.connect(tmp)
    try:
        con.backup(copia)
    finally:
        copia.close()
    tmp.replace(destino)
    return destino


def fazer_backup(con: sqlite3.Connection, rotulo: str) -> Path:
    """Cópia avulsa antes de uma operação grande; não entra na rotação."""
    con.commit()
    arq = _arquivo_do_banco(con)
    if arq is None:
        raise ValueError("banco em memória não tem backup")
    return _copiar(con, arq.parent / "backups" / f"gastos-{rotulo}-{datetime.now():%Y%m%d-%H%M%S}.db")


def backup_diario(con: sqlite3.Connection, hoje: date | None = None,
                  manter: int = DIARIOS_MANTIDOS) -> Path | None:
    """Faz a cópia do dia, se ainda não existe, e apaga as diárias além de
    `manter`. Devolve a cópia criada (None se já havia ou não se aplica)."""
    arq = _arquivo_do_banco(con)
    if arq is None:
        return None
    pasta = arq.parent / "backups"
    destino = pasta / f"{_PREFIXO_DIARIO}{(hoje or date.today()):%Y%m%d}.db"
    if destino.exists():
        return None
    if not con.execute("SELECT 1 FROM lancamento LIMIT 1").fetchone():
        return None   # banco ainda vazio: nada a proteger
    feito = _copiar(con, destino)
    diarios = sorted(pasta.glob(f"{_PREFIXO_DIARIO}*.db"), reverse=True)
    for velho in diarios[manter:]:
        velho.unlink(missing_ok=True)
    return feito


@contextmanager
def sessao(caminho: Path | None = None) -> Iterator[sqlite3.Connection]:
    con = conectar(caminho)
    try:
        # Antes de migrar: se uma migração der errado, a cópia do dia ainda
        # tem o schema anterior. Num banco novo a tabela nem existe ainda.
        try:
            backup_diario(con)
        except (OSError, sqlite3.Error):
            pass   # backup nunca impede de usar o programa
        migrar(con)
        yield con
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------- meses

def obter_mes(con: sqlite3.Connection, rotulo: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM ciclo WHERE rotulo = ?", (rotulo,)).fetchone()


def mes_para_data(con: sqlite3.Connection, d: date) -> sqlite3.Row | None:
    """Acha o mês cujo intervalo contém a data — respeita intervalos custom."""
    return con.execute(
        "SELECT * FROM ciclo WHERE ? BETWEEN inicio AND fim ORDER BY fim LIMIT 1",
        (d.isoformat(),),
    ).fetchone()


def criar_mes(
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
    mes_id = int(cur.lastrowid)

    if orcamentos is None:
        anterior = con.execute(
            "SELECT id FROM ciclo WHERE id != ? ORDER BY fim DESC LIMIT 1", (mes_id,)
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
        [(mes_id, cat, pct) for cat, pct in orcamentos.items()],
    )
    return mes_id


def abrir_mes(
    con: sqlite3.Connection, rotulo: str, recebimento_cents: int | None = None,
) -> tuple[sqlite3.Row, list, list]:
    """Cria o mês pronto para uso: herda o orçamento do anterior e lança as
    assinaturas e as parcelas que caem nele. É o único caminho de um mês novo
    (CLI, painel e lançamento num mês inédito).

    Sem recebimento, herda o do último mês e a sincronização pode recalculá-lo
    pelas entradas de renda; um valor informado fica fixo.

    Devolve (mês, assinaturas lançadas, parcelas lançadas).
    """
    if recebimento_cents is None:
        ultimo = con.execute(
            "SELECT recebimento_cents FROM ciclo ORDER BY fim DESC LIMIT 1"
        ).fetchone()
        mes_id = criar_mes(con, rotulo, ultimo["recebimento_cents"] if ultimo else 0)
    else:
        mes_id = criar_mes(con, rotulo, recebimento_cents)
        con.execute("UPDATE ciclo SET recebimento_manual = 1 WHERE id = ?", (mes_id,))
    novo = obter_mes(con, rotulo)
    inicio = date.fromisoformat(novo["inicio"])
    assinaturas = lancar_assinaturas(con, mes_id, inicio)
    parcelas = lancar_parcelamentos(con, mes_id, inicio)
    return novo, assinaturas, parcelas  # type: ignore[return-value]


def garantir_mes_por_rotulo(con: sqlite3.Connection, rotulo: str) -> sqlite3.Row:
    """Devolve o mês pelo rótulo, criando-o (como `mes novo`) se preciso."""
    return obter_mes(con, rotulo) or abrir_mes(con, rotulo)[0]


def garantir_mes_para_data(con: sqlite3.Connection, d: date) -> sqlite3.Row:
    """Mês da FATURA que contém a data (meio = cartão). Sem ele, um
    `gastos add` batendo num mês inédito criava o mês "pelado"."""
    achado = mes_para_data(con, d)
    if achado:
        return achado
    return garantir_mes_por_rotulo(con, ciclo_mod.rotulo_para_data(d, DIA_FECHAMENTO))


# ---------------------------------------------------- mês da conta (saldo)
#
# Gasto de débito/Pix sai do saldo na hora, então conta no mês do calendário
# (ou a partir do dia em que o recebimento caiu). Só o cartão segue a fatura
# (fecha dia 18) e é pago no mês seguinte.

MEIOS = ("conta", "cartao")


def _ano_mes(rotulo: str) -> tuple[int, int]:
    return ciclo_mod.parse_rotulo(rotulo)


def conta_inicio(mes: sqlite3.Row) -> date:
    """Primeiro dia do mês da conta: a data do recebimento, se informada,
    senão o dia 1 do mês do rótulo."""
    if mes["conta_inicio"]:
        return date.fromisoformat(mes["conta_inicio"])
    ano, m = _ano_mes(mes["rotulo"])
    return date(ano, m, 1)


def _conta_inicio_rotulo(con: sqlite3.Connection, rotulo: str) -> date:
    existente = obter_mes(con, rotulo)
    if existente:
        return conta_inicio(existente)
    ano, m = _ano_mes(rotulo)
    return date(ano, m, 1)


def intervalo_conta(con: sqlite3.Connection, mes: sqlite3.Row) -> tuple[date, date]:
    """(início, fim) do mês da conta: vai até o dia anterior ao início do mês
    seguinte (o próximo recebimento, se já informado)."""
    ini = conta_inicio(mes)
    prox = _conta_inicio_rotulo(con, ciclo_mod.proximo_rotulo(mes["rotulo"]))
    return ini, prox - timedelta(days=1)


def garantir_mes_conta_para_data(con: sqlite3.Connection, d: date) -> sqlite3.Row:
    """Mês cujo período da CONTA contém a data (meio = conta)."""
    return garantir_mes_por_rotulo(con, rotulo_conta_para_data(con, d))


def rotulo_conta_para_data(con: sqlite3.Connection, d: date) -> str:
    """Rótulo do mês cujo período da conta contém a data, sem criar nada."""
    ano, m = d.year, d.month
    atual = ciclo_mod.rotulo_de(ano, m)
    ant = ciclo_mod.rotulo_de(ano - 1, 12) if m == 1 else ciclo_mod.rotulo_de(ano, m - 1)
    prox = ciclo_mod.proximo_rotulo(atual)
    escolhido = ant
    for r in (ant, atual, prox):
        if _conta_inicio_rotulo(con, r) <= d:
            escolhido = r
    return escolhido


def mes_para_lancamento(con: sqlite3.Connection, d: date, meio: str) -> sqlite3.Row:
    if meio not in MEIOS:
        raise ValueError(f"meio inválido: {meio!r} (use conta ou cartao)")
    return (garantir_mes_conta_para_data(con, d) if meio == "conta"
            else garantir_mes_para_data(con, d))


def definir_recebimento_data(con: sqlite3.Connection, mes_id: int, d: date | None) -> int:
    """Define a data em que o recebimento caiu (início do mês da conta) e
    realoca os lançamentos da conta. Devolve quantos mudaram de mês."""
    con.execute("UPDATE ciclo SET conta_inicio = ? WHERE id = ?",
                (d.isoformat() if d else None, mes_id))
    return reatribuir_ciclos(con)


def reatribuir_ciclos(con: sqlite3.Connection) -> int:
    """Recalcula o mês dos lançamentos da conta pela data. Não cria mês antes
    do primeiro existente (histórico importado fica onde estava)."""
    primeiro = con.execute("SELECT MIN(inicio) AS i FROM ciclo").fetchone()["i"]
    mudou = 0
    for l in con.execute(
            "SELECT id, data, ciclo_id FROM lancamento WHERE meio = 'conta'").fetchall():
        d = date.fromisoformat(l["data"])
        if primeiro and l["data"] < primeiro:
            continue
        alvo = garantir_mes_conta_para_data(con, d)
        if alvo["id"] != l["ciclo_id"]:
            con.execute("UPDATE lancamento SET ciclo_id = ? WHERE id = ?", (alvo["id"], l["id"]))
            mudou += 1
    return mudou


def mes_do_lancamento(con: sqlite3.Connection, lanc_id: int) -> sqlite3.Row | None:
    return con.execute(
        "SELECT c.* FROM ciclo c JOIN lancamento l ON l.ciclo_id = c.id WHERE l.id = ?",
        (lanc_id,)).fetchone()


def listar_meses(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("SELECT * FROM ciclo ORDER BY fim DESC").fetchall()


def remover_mes(con: sqlite3.Connection, mes_id: int) -> bool:
    """Apaga um mês inteiro. Lançamentos e orçamento somem junto — são
    ON DELETE CASCADE em cima de ciclo_id. Assinaturas são cadastro à parte e
    não são afetadas; um parcelamento que começou neste mês trava a exclusão
    (ciclo_inicial_id não é CASCADE, de propósito, para não sumir a origem de
    um parcelamento ainda ativo)."""
    try:
        return con.execute("DELETE FROM ciclo WHERE id = ?", (mes_id,)).rowcount > 0
    except sqlite3.IntegrityError as exc:
        raise ValueError(
            "não dá para apagar: há um parcelamento registrado neste mês"
        ) from exc


def mes_atual(con: sqlite3.Connection, hoje: date | None = None) -> sqlite3.Row | None:
    hoje = hoje or date.today()
    return mes_para_data(con, hoje) or con.execute(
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
    meio: str = "conta",
    banco: str | None = None,
    pluggy_id: str | None = None,
) -> int:
    m = mes_para_lancamento(con, d, meio)
    cur = con.execute(
        """INSERT INTO lancamento
           (ciclo_id, data, nome, categoria_id, valor_cents, iof_cents,
            origem, assinatura_id, criado_em, meio, banco, pluggy_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (m["id"], d.isoformat(), nome, categoria_id, valor_cents, iof_cents,
         origem, assinatura_id, datetime.now().isoformat(timespec="seconds"), meio, banco, pluggy_id),
    )
    return int(cur.lastrowid)


def listar_lancamentos(
    con: sqlite3.Connection, mes_id: int, categoria_id: str | None = None
) -> list[sqlite3.Row]:
    sql = """SELECT l.*, c.nome AS categoria_nome
             FROM lancamento l JOIN categoria c ON c.id = l.categoria_id
             WHERE l.ciclo_id = ?"""
    args: list = [mes_id]
    if categoria_id:
        sql += " AND l.categoria_id = ?"
        args.append(categoria_id)
    return con.execute(sql + " ORDER BY l.data DESC, l.id DESC", args).fetchall()


def remover_lancamento(con: sqlite3.Connection, lanc_id: int) -> bool:
    return con.execute("DELETE FROM lancamento WHERE id = ?", (lanc_id,)).rowcount > 0


def atualizar_lancamento(
    con: sqlite3.Connection,
    lanc_id: int,
    nome: str,
    categoria_id: str,
    valor_cents: int,
    d: date | None = None,
) -> bool:
    """Com uma data nova, o lançamento vai para o mês correspondente a ela. Sem
    mudança de data o mês fica como está (histórico importado não se move)."""
    if d is not None:
        atual = con.execute(
            "SELECT data, meio FROM lancamento WHERE id = ?", (lanc_id,)).fetchone()
        if atual and atual["data"] != d.isoformat():
            m = mes_para_lancamento(con, d, atual["meio"])
            con.execute("UPDATE lancamento SET data = ?, ciclo_id = ? WHERE id = ?",
                        (d.isoformat(), m["id"], lanc_id))
    cur = con.execute(
        "UPDATE lancamento SET nome = ?, categoria_id = ?, valor_cents = ? WHERE id = ?",
        (nome, categoria_id, valor_cents, lanc_id),
    )
    return cur.rowcount > 0


# ------------------------------------------------------------ agregações

def resumo_categorias(con: sqlite3.Connection, mes_id: int) -> list[dict]:
    """Gasto por categoria contra o orçamento — o SUMIF da planilha, em SQL.

    LEFT JOIN a partir de categoria para que uma categoria sem nenhum
    lançamento (investimento, no mês importado) apareça zerada em vez de
    sumir do relatório.
    """
    rec = con.execute(
        "SELECT recebimento_cents FROM ciclo WHERE id = ?", (mes_id,)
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
        (mes_id, mes_id),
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
            # investimento é meta, não teto: passar dela é bom
            "estado": "good" if r["id"] == "investimento" else _estado(gasto, orcado),
        })
    return out


def _estado(gasto: int, orcado: int) -> str:
    if orcado <= 0:
        return "good" if gasto == 0 else "crit"
    p = gasto / orcado * 100
    return "crit" if p > 100 else "warn" if p >= 85 else "good"


def totais_mes(con: sqlite3.Connection, mes_id: int) -> dict:
    """Total do mês. Investimento não é gasto: o dinheiro aplicado continua
    seu (e o que volta por resgate paga a fatura, cujas compras já contam).
    Ele aparece à parte, em investido_cents, e na barra da categoria."""
    r = con.execute(
        """SELECT COALESCE(SUM(CASE WHEN categoria_id != 'investimento' THEN valor_cents END),0) AS valor,
                  COALESCE(SUM(CASE WHEN categoria_id != 'investimento' THEN iof_cents END),0)   AS iof,
                  COALESCE(SUM(CASE WHEN categoria_id = 'investimento' THEN valor_cents + iof_cents END),0)
                                                                                          AS investido,
                  COUNT(*)                     AS n
           FROM lancamento WHERE ciclo_id = ?""",
        (mes_id,),
    ).fetchone()
    m = con.execute("SELECT * FROM ciclo WHERE id = ?", (mes_id,)).fetchone()
    total = r["valor"] + r["iof"]
    rec = m["recebimento_cents"]
    return {
        "total_cents": total,
        "investido_cents": r["investido"],
        "iof_cents": r["iof"],
        "n": r["n"],
        "recebimento_cents": rec,
        "saldo_cents": rec - total,
        "pct": (total / rec * 100) if rec else 0.0,
        "estado": _estado(total, rec),
    }


def serie_diaria(con: sqlite3.Connection, mes_id: int) -> list[dict]:
    """Acumulado dia a dia dentro do mês, para o gráfico de queima."""
    m = con.execute("SELECT * FROM ciclo WHERE id = ?", (mes_id,)).fetchone()
    inicio = date.fromisoformat(m["inicio"])
    fim = date.fromisoformat(m["fim"])

    por_dia = {
        r["data"]: r["t"]
        for r in con.execute(
            """SELECT data, SUM(valor_cents + iof_cents) AS t
               FROM lancamento WHERE ciclo_id = ? AND categoria_id != 'investimento' GROUP BY data""",
            (mes_id,),
        )
    }

    # compra que conta neste mês mas tem data fora dele (cai na fatura
    # seguinte, ou parcela futura) entra no começo ou no fim do gráfico
    out, acc = [], sum(v for k, v in por_dia.items() if k < inicio.isoformat())
    d, i = inicio, 0
    while d <= fim:
        if d == fim:
            acc += sum(v for k, v in por_dia.items() if k > fim.isoformat())
        acc += por_dia.get(d.isoformat(), 0)
        out.append({"dia": i, "data": d.isoformat(), "acumulado_cents": acc})
        d = date.fromordinal(d.toordinal() + 1)
        i += 1
    return out


def historico_mensal(con: sqlite3.Connection) -> list[dict]:
    """A aba Resumo da planilha: uma linha por mês, uma coluna por categoria."""
    out = []
    for m in con.execute("SELECT * FROM ciclo ORDER BY fim").fetchall():
        cats = {
            r["categoria_id"]: r["t"]
            for r in con.execute(
                """SELECT categoria_id, SUM(valor_cents + iof_cents) AS t
                   FROM lancamento WHERE ciclo_id = ? GROUP BY categoria_id""",
                (m["id"],),
            )
        }
        out.append({
            "rotulo": m["rotulo"],
            "inicio": m["inicio"],
            "fim": m["fim"],
            "recebimento_cents": m["recebimento_cents"],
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
    para o mais genérico — 'padaria central' casa com 'padaria' quando o nome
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


def lancar_assinaturas(con: sqlite3.Connection, mes_id: int, quando: date) -> list[int]:
    """Materializa as assinaturas ativas como lançamentos do mês.

    Idempotente: se uma assinatura já foi lançada neste mês, é pulada — dá
    para rodar de novo depois de cadastrar um serviço novo sem duplicar nada.
    """
    ja = {
        r["assinatura_id"]
        for r in con.execute(
            "SELECT DISTINCT assinatura_id FROM lancamento WHERE ciclo_id=? AND assinatura_id IS NOT NULL",
            (mes_id,),
        )
    }
    criados = []
    for a in listar_assinaturas(con):
        if a["id"] in ja:
            continue
        cur = con.execute(
            """INSERT INTO lancamento
               (ciclo_id, data, nome, categoria_id, valor_cents, iof_cents,
                origem, assinatura_id, criado_em, meio)
               VALUES (?,?,?,?,?,?,'assinatura',?,?,'cartao')""",
            (mes_id, quando.isoformat(), a["nome"], a["categoria_id"],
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
    investida: bool = False,
) -> dict:
    """Cadastra uma compra parcelada e lança as parcelas até o mês atual.

    A primeira parcela cai no mês da data de compra, pela mesma regra de
    qualquer lançamento (rotulo_para_data). Se a compra é retroativa — a data
    caiu num mês que já existe e já não é o mais recente —, as parcelas que
    já teriam saído são lançadas de uma vez nos meses correspondentes
    (mesmo fechados), para o total desses meses bater com a fatura de
    verdade em vez de ficar sub-registrado. Dali em diante — e para uma
    compra não retroativa, desde a segunda parcela — quem materializa é
    lancar_parcelamentos(), chamada por `gastos mes novo` a cada mês
    novo, do mesmo jeito que lancar_assinaturas().

    Com investida=True, o valor cheio da compra (todas as parcelas) vai de
    uma vez para o investimento na data da compra — o dinheiro "cai no
    porquinho" — e cada parcela lançada sai de lá: um resgate do mesmo valor
    fica associado a ela, aqui e nas parcelas futuras que lancar_parcelamentos
    for materializando. A parcela continua contando no orçamento da categoria
    dela normalmente; o resgate só documenta de onde saiu o dinheiro.

    Devolve {'id', 'parcelas_lancadas', 'meses'} — quantas parcelas saíram
    agora e em quais meses, para quem chamou poder avisar o usuário.
    """
    data_compra = data_compra or date.today()
    mes_inicial = garantir_mes_para_data(con, data_compra)

    cur = con.execute(
        """INSERT INTO parcelamento
           (nome, valor_cents, iof_cents, categoria_id, n_parcelas, ciclo_inicial_id, investida, criado_em)
           VALUES (?,?,?,?,?,?,?,?)""",
        (nome, valor_cents, iof_cents, categoria_id, n_parcelas, mes_inicial["id"],
         int(investida), datetime.now().isoformat(timespec="seconds")),
    )
    parc_id = int(cur.lastrowid)

    # Todo mês que já existe do inicial em diante — inclusive fechados —
    # até o mais recente cadastrado. O que passar disso (parcelas ainda sem
    # mês) fica para lancar_parcelamentos() materializar quando o mês for
    # criado.
    alvo = con.execute(
        "SELECT * FROM ciclo WHERE fim >= ? ORDER BY fim LIMIT ?",
        (mes_inicial["fim"], n_parcelas),
    ).fetchall()

    lancadas: list[tuple[int, date]] = []
    for i, m in enumerate(alvo, start=1):
        quando = data_compra if i == 1 else date.fromisoformat(m["inicio"])
        cur = con.execute(
            """INSERT INTO lancamento
               (ciclo_id, data, nome, categoria_id, valor_cents, iof_cents,
                origem, parcelamento_id, parcela_num, criado_em, meio)
               VALUES (?,?,?,?,?,?,'parcelamento',?,?,?,'cartao')""",
            (m["id"], quando.isoformat(), nome, categoria_id, valor_cents, iof_cents,
             parc_id, i, datetime.now().isoformat(timespec="seconds")),
        )
        lancadas.append((int(cur.lastrowid), quando))

    if len(alvo) >= n_parcelas:
        con.execute("UPDATE parcelamento SET ativo=0 WHERE id=?", (parc_id,))

    if investida:
        total_cents = (valor_cents + iof_cents) * n_parcelas
        inserir_lancamento(con, data_compra, nome, "investimento", total_cents, origem="parcelamento")
        for lanc_id, quando in lancadas:
            registrar_resgate(con, valor_cents + iof_cents, nome, lanc_id, quando)

    return {"id": parc_id, "parcelas_lancadas": len(alvo), "meses": [m["rotulo"] for m in alvo]}


def listar_parcelamentos(con: sqlite3.Connection, so_ativos: bool = True) -> list[dict]:
    """Parcelamentos com o progresso já contado (quantas parcelas saíram)."""
    sql = """SELECT p.*, COUNT(l.id) AS parcelas_lancadas
             FROM parcelamento p LEFT JOIN lancamento l ON l.parcelamento_id = p.id"""
    if so_ativos:
        sql += " WHERE p.ativo = 1"
    sql += " GROUP BY p.id ORDER BY p.criado_em DESC"
    return [dict(r) for r in con.execute(sql)]


def lancar_parcelamentos(con: sqlite3.Connection, mes_id: int, quando: date) -> list[int]:
    """Materializa a próxima parcela de cada parcelamento ativo neste mês.

    Idempotente como lancar_assinaturas: se este mês já tem a parcela do
    parcelamento, pula. Desativa sozinho quando a última parcela sai — depois
    disso o parcelamento para de aparecer em meses novos. Se o parcelamento
    é investida, cada parcela nova sai automaticamente do porquinho — mesmo
    resgate associado que registrar_parcelamento() faz na hora da compra.
    """
    ja = {
        r["parcelamento_id"]
        for r in con.execute(
            "SELECT DISTINCT parcelamento_id FROM lancamento WHERE ciclo_id=? AND parcelamento_id IS NOT NULL",
            (mes_id,),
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
                origem, parcelamento_id, parcela_num, criado_em, meio)
               VALUES (?,?,?,?,?,?,'parcelamento',?,?,?,'cartao')""",
            (mes_id, quando.isoformat(), p["nome"], p["categoria_id"],
             p["valor_cents"], p["iof_cents"], p["id"], num,
             datetime.now().isoformat(timespec="seconds")),
        )
        novo_id = int(cur.lastrowid)
        criados.append(novo_id)
        if p["investida"]:
            registrar_resgate(con, p["valor_cents"] + p["iof_cents"], p["nome"], novo_id, quando)
        if num >= p["n_parcelas"]:
            con.execute("UPDATE parcelamento SET ativo=0 WHERE id=?", (p["id"],))
    return criados


# --------------------------------------------------------- investimento

def saldo_investido(con: sqlite3.Connection) -> int:
    """Quanto está de fato investido: soma de todo aporte (lançamento na
    categoria investimento, em qualquer mês) menos os resgates já feitos."""
    aportado = con.execute(
        "SELECT COALESCE(SUM(valor_cents + iof_cents), 0) v FROM lancamento WHERE categoria_id = 'investimento'"
    ).fetchone()["v"]
    resgatado = con.execute("SELECT COALESCE(SUM(valor_cents), 0) v FROM resgate").fetchone()["v"]
    return aportado - resgatado


def registrar_resgate(
    con: sqlite3.Connection,
    valor_cents: int,
    nome: str | None = None,
    lancamento_id: int | None = None,
    quando: date | None = None,
) -> int:
    """Tira dinheiro do investimento. Se `lancamento_id` for informado, o
    resgate fica associado a um gasto já lançado (ex: o jogo pago com o
    dinheiro do porquinho) — o gasto continua contando no orçamento do mês
    normalmente, o resgate só documenta de onde o dinheiro saiu."""
    quando = quando or date.today()
    cur = con.execute(
        """INSERT INTO resgate (data, valor_cents, nome, lancamento_id, criado_em)
           VALUES (?,?,?,?,?)""",
        (quando.isoformat(), valor_cents, nome, lancamento_id,
         datetime.now().isoformat(timespec="seconds")),
    )
    return int(cur.lastrowid)


def listar_resgates(con: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in con.execute(
        """SELECT r.*, l.nome AS lancamento_nome
           FROM resgate r LEFT JOIN lancamento l ON l.id = r.lancamento_id
           ORDER BY r.data DESC, r.id DESC"""
    )]
