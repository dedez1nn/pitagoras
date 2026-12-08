"""Importa extrato bancário em CSV ou PDF (Inter, Nubank, ...) para o banco.

Cada banco exporta um layout diferente. No CSV o formato é detectado pelo
cabeçalho, não pela extensão, então um `gastos importar extrato.csv` funciona
para qualquer um dos dois sem flag. O PDF passa antes por `pdftotext` (poppler)
e é reconhecido pelo texto que sai dele.

Só saída de dinheiro (valor negativo) vira gasto. Entrada (Pix recebido,
resgate, transferência recebida) é o banco te devolvendo ou te pagando, não
você gastando. Pagamento de fatura também fica de fora: é a conta corrente
saldando compras que — se já lançadas uma a uma — já viraram gasto na hora da
compra; contar de novo duplicaria. Aplicação é a exceção: sai da conta como as
outras, mas vira gasto na categoria "investimento", que é exatamente o que
essa categoria mede.

Extrato tem janela móvel (baixar de novo cobre datas já importadas), então
cada movimento é conferido contra o banco antes de virar lançamento: mesma data
e valor, um para um (ver `_Existentes`). A importação só insere, nunca altera
um lançamento que já existia.
"""

from __future__ import annotations

import csv
import io
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .config import DIA_FECHAMENTO, DIA_VENCIMENTO
from .money import parse as parse_money
from .reincidencia import Historico

_FATURA = re.compile(r"pagamento\s+(de\s+fatura|recebido)", re.IGNORECASE)
_ENTRADA = re.compile(
    r"recebid[ao]|\bresgate\b|cr[ée]dito em conta", re.IGNORECASE
)
_APLICACAO = re.compile(r"aplica[cç][ãa]o", re.IGNORECASE)

# Pix do próprio titular para o Nubank (ISPB 18236120): é o pagamento da
# fatura do cartão feito pela conta Inter, não um gasto.
_PIX_PARA_NUBANK = re.compile(r"cp\s*:\s*18236120\b", re.IGNORECASE)

# Pagamento de fatura sem nada que o identifique (o CSV do Inter só traz o nome
# do titular): um Pix perto do vencimento com valor quase igual ao da fatura. A
# folga cobre arredondamento e centavos que ficam para a fatura seguinte.
_PIX = re.compile(r"\bpix\b", re.IGNORECASE)
_PAGA_ANTES = timedelta(days=10)
_PAGA_DEPOIS = timedelta(days=7)
_FOLGA_MINIMA_CENTS = 500
_FOLGA_PROPORCIONAL = 0.01

_DATA_BR = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$")

_MESES_PT = {
    "janeiro": 1, "fevereiro": 2, "março": 3, "marco": 3, "abril": 4,
    "maio": 5, "junho": 6, "julho": 7, "agosto": 8, "setembro": 9,
    "outubro": 10, "novembro": 11, "dezembro": 12,
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
}
# "27 de Setembro de 2026 Saldo do dia: ..." (Inter)
_PDF_INTER_DIA = re.compile(r"^\s*(\d{1,2}) de (\w+) de (\d{4})\s+Saldo do dia", re.IGNORECASE)
# 'Pix enviado: "Cp :12345678-Loja Exemplo"   -R$ 10,00   R$ 100,00'
_PDF_INTER_MOV = re.compile(
    r'^\s*(?P<hist>[^:"]+?):\s*"(?P<desc>.*)"\s+(?P<neg>-?)R\$\s*(?P<valor>[\d.]+,\d{2})\s+-?R\$\s*[\d.]+,\d{2}\s*$'
)
# "24 SET 2026       Total de entradas   + 100,00" (Nubank)
_PDF_NU_DIA = re.compile(r"^\s*(\d{1,2}) ([A-Za-zçÇ]{3}) (\d{4})\s+Total de (entradas|saídas)", re.IGNORECASE)
_PDF_NU_BLOCO = re.compile(r"^\s+Total de (entradas|saídas)\s", re.IGNORECASE)
_PDF_NU_MOV = re.compile(r"^\s{10,}(?P<desc>\S.*?)\s+[-+]?\s*(?P<valor>[\d.]+,\d{2})\s*$")


class FormatoDesconhecido(ValueError):
    pass


@dataclass
class Movimento:
    data: date
    nome: str
    valor_cents: int          # sinal original do extrato: negativo = saída
    categoria_sugerida: str | None = None
    origem_txt: str = ""      # histórico/descrição bruta, só para o regex de filtro
    # vindos da Pluggy: o lançamento guarda de onde veio (ver pluggy.py)
    banco: str | None = None
    pluggy_id: str | None = None

    @property
    def origem(self) -> str:
        return "pluggy" if self.pluggy_id else "extrato"


@dataclass
class RelatorioImportacao:
    formato: str
    lidos: int = 0
    inseridos: int = 0
    duplicados: int = 0
    ignorados_entrada: int = 0
    ignorados_fatura: int = 0
    sem_categoria: list[dict] = field(default_factory=list)
    # só fatura de cartão: o que é assinatura, o que é parcela, o que sobrou
    assinaturas: list[dict] = field(default_factory=list)
    assinaturas_sem_cobranca: list[dict] = field(default_factory=list)
    parcelas: list[dict] = field(default_factory=list)
    iofs_anexados: int = 0
    # revisão no painel: o que entraria (com a categoria usada) e o que o usuário pulou
    novos: list[dict] = field(default_factory=list)
    ignorados_usuario: int = 0
    # fatura de cartão: o total guardado. Conta: Pix reconhecidos como pagamento dela
    fatura: dict | None = None
    pagamentos_fatura: list[dict] = field(default_factory=list)


def _data_br(texto: str) -> date:
    m = _DATA_BR.match(texto.strip())
    if not m:
        raise ValueError(f"data inválida: {texto!r}")
    dia, mes, ano = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if ano < 100:
        ano += 2000
    return date(ano, mes, dia)


def detectar_formato(texto: str) -> str:
    for linha in texto.splitlines()[:8]:
        baixo = linha.strip().lower()
        if baixo.startswith("data,valor,identificador"):
            return "nubank"
        if baixo.replace(" ", "") == "date,title,amount":
            return "nubank-cartao"
        if "data lançamento" in baixo and ";" in linha:
            return "inter"
    raise FormatoDesconhecido(
        "formato de extrato não reconhecido — modelos aceitos: Inter, Nubank (conta e cartão)"
    )


def _ler_inter(texto: str) -> list[Movimento]:
    linhas = texto.splitlines()
    inicio = next(
        (i for i, l in enumerate(linhas) if l.strip().lower().startswith("data lançamento")),
        None,
    )
    if inicio is None:
        raise FormatoDesconhecido("cabeçalho do extrato Inter não encontrado")

    leitor = csv.DictReader(linhas[inicio:], delimiter=";")
    out = []
    for row in leitor:
        data_txt = (row.get("Data Lançamento") or "").strip()
        valor_txt = (row.get("Valor") or "").strip()
        if not data_txt or not valor_txt:
            continue
        try:
            d = _data_br(data_txt)
            valor_cents = parse_money(valor_txt)
        except ValueError:
            continue

        historico = (row.get("Histórico") or "").strip()
        descricao = (row.get("Descrição") or "").strip()
        nome = descricao or historico or "(sem nome)"
        out.append(Movimento(
            data=d, nome=nome, valor_cents=valor_cents,
            origem_txt=f"{historico} {descricao}",
        ))
    return out


def _ler_nubank(texto: str) -> list[Movimento]:
    leitor = csv.DictReader(io.StringIO(texto))
    out = []
    for row in leitor:
        data_txt = (row.get("Data") or "").strip()
        valor_txt = (row.get("Valor") or "").strip()
        if not data_txt or not valor_txt:
            continue
        try:
            d = _data_br(data_txt)
            valor_cents = parse_money(valor_txt)
        except ValueError:
            continue

        nome = (row.get("Descrição") or "").strip() or "(sem nome)"
        out.append(Movimento(data=d, nome=nome, valor_cents=valor_cents, origem_txt=nome))
    return out


def _ler_nubank_cartao(texto: str) -> list[Movimento]:
    """Fatura do cartão (date,title,amount): compra é valor positivo e o
    pagamento da fatura vem negativo. Aqui o sinal é invertido para o padrão do
    resto do módulo (negativo = saída)."""
    out = []
    for row in csv.DictReader(io.StringIO(texto)):
        try:
            d = date.fromisoformat((row.get("date") or "").strip())
            bruto = (row.get("amount") or "").replace(" ", "")
            valor = parse_money(bruto.lstrip("-"))
        except ValueError:
            continue
        titulo = (row.get("title") or "").strip() or "(sem nome)"
        sinal = -1 if bruto.startswith("-") else 1
        out.append(Movimento(data=d, nome=titulo, valor_cents=-sinal * valor, origem_txt=titulo))
    return out


def _texto_pdf(caminho: Path) -> str:
    if not shutil.which("pdftotext"):
        raise FormatoDesconhecido(
            "para ler extrato em PDF é preciso ter o `pdftotext` (pacote poppler) instalado"
        )
    r = subprocess.run(
        ["pdftotext", "-layout", str(caminho), "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        raise FormatoDesconhecido(f"não consegui ler o PDF: {r.stderr.strip() or caminho}")
    return r.stdout


def _nome_inter_pdf(hist: str, desc: str) -> str:
    """Tira o ruído do PDF ("Cp :12345678-", "No estabelecimento") e deixa o
    nome em Title Case, como o CSV do Inter já entrega."""
    nome = re.sub(r"^cp\s*:\s*\d+-", "", desc.strip(), flags=re.IGNORECASE)
    nome = re.sub(r"^no estabelecimento\s+", "", nome, flags=re.IGNORECASE)
    return " ".join(nome.title().split()) or hist.strip() or "(sem nome)"


def _ler_inter_pdf(texto: str) -> list[Movimento]:
    out = []
    dia: date | None = None
    for linha in texto.splitlines():
        m = _PDF_INTER_DIA.match(linha)
        if m:
            mes = _MESES_PT.get(m.group(2).lower())
            dia = date(int(m.group(3)), mes, int(m.group(1))) if mes else None
            continue
        m = _PDF_INTER_MOV.match(linha)
        if not m or dia is None:
            continue
        cents = parse_money(m.group("valor"))
        if m.group("neg"):
            cents = -cents
        hist = m.group("hist").strip()
        desc = m.group("desc")
        out.append(Movimento(
            data=dia, nome=_nome_inter_pdf(hist, desc), valor_cents=cents,
            origem_txt=f"{hist} {desc}",
        ))
    return out


def _ler_nubank_pdf(texto: str) -> list[Movimento]:
    out = []
    dia: date | None = None
    sinal = 1
    for linha in texto.splitlines():
        m = _PDF_NU_DIA.match(linha)
        if m:
            mes = _MESES_PT.get(m.group(2).lower())
            dia = date(int(m.group(3)), mes, int(m.group(1))) if mes else None
            sinal = 1 if m.group(4).lower() == "entradas" else -1
            continue
        m = _PDF_NU_BLOCO.match(linha)
        if m:
            sinal = 1 if m.group(1).lower() == "entradas" else -1
            continue
        m = _PDF_NU_MOV.match(linha)
        if not m or dia is None:
            continue
        nome = " ".join(m.group("desc").split()).rstrip("-+ ").strip()
        out.append(Movimento(
            data=dia, nome=nome or "(sem nome)",
            valor_cents=sinal * parse_money(m.group("valor")), origem_txt=nome,
        ))
    return out


def _ler_pdf(caminho: Path) -> tuple[str, list[Movimento]]:
    texto = _texto_pdf(caminho)
    if "Saldo do dia" in texto and "Banco Inter" in texto:
        return "inter", _ler_inter_pdf(texto)
    if "Nu Pagamentos" in texto or "Nu Financeira" in texto:
        return "nubank", _ler_nubank_pdf(texto)
    raise FormatoDesconhecido(
        "formato de extrato não reconhecido — modelos aceitos: Inter, Nubank"
    )


_LEITORES = {"inter": _ler_inter, "nubank": _ler_nubank, "nubank-cartao": _ler_nubank_cartao}


def ler_csv(caminho: Path) -> tuple[str, list[Movimento]]:
    if Path(caminho).suffix.lower() == ".pdf":
        return _ler_pdf(Path(caminho))
    texto = Path(caminho).read_text(encoding="utf-8-sig", errors="replace")
    formato = detectar_formato(texto)
    return formato, _LEITORES[formato](texto)


def extrair_gastos(movimentos: list[Movimento]) -> tuple[list[Movimento], dict[str, int]]:
    """Separa os movimentos que são gasto de verdade — ver docstring do módulo."""
    gastos = []
    ignorados = {"entradas": 0, "fatura": 0}
    for m in movimentos:
        if _pagamento_identificado(m):
            ignorados["fatura"] += 1
            continue
        if m.valor_cents >= 0 or _ENTRADA.search(m.origem_txt):
            ignorados["entradas"] += 1
            continue
        if _APLICACAO.search(m.origem_txt):
            m.categoria_sugerida = "investimento"
        gastos.append(m)
    return gastos, ignorados


def _pagamento_identificado(m: Movimento) -> bool:
    """O próprio extrato diz que é pagamento de fatura."""
    return bool(_FATURA.search(m.origem_txt) or _PIX_PARA_NUBANK.search(m.origem_txt))


def _guardar_fatura(con, movimentos: list[Movimento]) -> dict | None:
    """Guarda o total da fatura (compras, IOF e parcelas, menos estornos). Um
    arquivo mais antigo da mesma fatura não substitui o total de um mais novo."""
    from . import ciclo as ciclo_mod

    compras = [m for m in movimentos if not _FATURA.search(m.origem_txt)]
    total = -sum(m.valor_cents for m in compras)
    if total <= 0:
        return None
    ate = max(m.data for m in compras)
    # no Nubank a compra do dia do fechamento já cai na fatura seguinte
    ano, mes = ciclo_mod.parse_rotulo(ciclo_mod.rotulo_para_data(ate, DIA_FECHAMENTO - 1))
    venc = date(ano, mes, DIA_VENCIMENTO).isoformat()

    atual = con.execute("SELECT total_cents, ate FROM fatura WHERE vencimento = ?", (venc,)).fetchone()
    nova = atual is None or (ate.isoformat() >= atual["ate"]
                             and (total, ate.isoformat()) != (atual["total_cents"], atual["ate"]))
    if nova:
        con.execute("""INSERT INTO fatura (vencimento, total_cents, ate) VALUES (?,?,?)
                       ON CONFLICT(vencimento) DO UPDATE SET total_cents=excluded.total_cents,
                       ate=excluded.ate""", (venc, total, ate.isoformat()))
    return {"vencimento": venc, "total_cents": total, "nova": nova}


def _separar_pagamentos(con, movimentos: list[Movimento],
                        gastos: list[Movimento]) -> tuple[list[Movimento], list[dict]]:
    """Tira dos gastos o Pix que paga uma fatura conhecida: no máximo um por
    fatura, o de valor mais próximo. Se o arquivo já tem um pagamento
    identificado naquele período, nada é presumido."""
    sobra = list(gastos)
    achados = []
    for f in con.execute("SELECT vencimento, total_cents FROM fatura ORDER BY vencimento"):
        venc = date.fromisoformat(f["vencimento"])
        ini, fim = venc - _PAGA_ANTES, venc + _PAGA_DEPOIS
        if any(ini <= m.data <= fim and _pagamento_identificado(m) for m in movimentos):
            continue
        folga = max(_FOLGA_MINIMA_CENTS, round(f["total_cents"] * _FOLGA_PROPORCIONAL))
        candidatos = [m for m in sobra
                      if ini <= m.data <= fim and _PIX.search(m.origem_txt)
                      and abs(abs(m.valor_cents) - f["total_cents"]) <= folga]
        if not candidatos:
            continue
        m = min(candidatos, key=lambda m: (abs(abs(m.valor_cents) - f["total_cents"]),
                                           abs((m.data - venc).days)))
        sobra.remove(m)
        achados.append({"data": m.data.isoformat(), "nome": m.nome, "valor_cents": abs(m.valor_cents),
                        "vencimento": f["vencimento"], "total_cents": f["total_cents"]})
    return sobra, achados


def _chaves(movimentos: list[Movimento]) -> list[str]:
    """Identificador de cada linha entre a leitura e a aplicação no painel.
    Linhas iguais (mesma data, valor e nome) ganham um sufixo, para dar para
    desmarcar uma sem desmarcar a outra."""
    vezes: Counter = Counter()
    chaves = []
    for m in movimentos:
        base = f"{m.data.isoformat()}|{abs(m.valor_cents)}|{m.nome.strip().lower()}"
        vezes[base] += 1
        chaves.append(base if vezes[base] == 1 else f"{base}|{vezes[base]}")
    return chaves


def _decidir(historico: Historico, m, ctxt: str, iof_cents: int, rel: "RelatorioImportacao",
             categorias: dict | None, ignorar: set | None) -> str | None:
    """Categoria para um gasto novo, ou None se ele fica de fora.

    A escolha da pessoa vale mais que o histórico. Sem escolha, vale a categoria
    de um nome que já apareceu, e o item sai com `reincidencia` para o painel e a
    CLI pedirem confirmação. Sem nenhuma das duas o gasto vai para
    `sem_categoria`."""
    if ignorar and ctxt in ignorar:
        rel.ignorados_usuario += 1
        return None
    escolhida = (categorias or {}).get(ctxt)
    cat = escolhida or m.categoria_sugerida
    achado = None if cat else historico.procurar(m.nome)
    if achado:
        cat = achado.categoria
    item = {"chave": ctxt, "data": m.data.isoformat(), "nome": m.nome,
            "valor_cents": abs(m.valor_cents), "iof_cents": iof_cents}
    if not cat:
        rel.sem_categoria.append(item)
        return None
    novo = {**item, "categoria": cat, "sugerida": not escolhida}
    if achado:
        novo["reincidencia"] = asdict(achado)
    rel.novos.append(novo)
    return cat


def _nome_comparavel(nome: str) -> str:
    return "".join(c for c in nome.lower() if c.isalnum())


class _Existentes:
    """Os lançamentos que já estavam no banco antes desta importação.

    Uma linha do extrato é repetida quando existe um deles com a mesma data e
    valor, qualquer que seja o nome: print, PDF, CSV e lançamento à mão escrevem
    o mesmo lugar de jeitos diferentes. Cada lançamento cobre uma linha só, então
    duas compras iguais no mesmo dia pedem dois lançamentos.

    Ficam de fora os criados por assinatura (tratados na conciliação) e os que
    vieram do extrato de outro meio (compra no cartão não repete compra na
    conta). Lançamento à mão ou de print vale para os dois, porque o meio dele
    nem sempre está certo."""

    def __init__(self, con):
        self.con = con
        self.ultimo_id = con.execute("SELECT COALESCE(MAX(id), 0) FROM lancamento").fetchone()[0]
        self.usados: set[int] = set()
        self.par: dict[int, int] = {}   # índice do movimento -> id do lançamento

    def casar(self, movimentos: list[Movimento], meio: str) -> set[int]:
        """Índices dos movimentos que já estão lançados. Primeiro casa os de nome
        igual, para que a sobra apontada como nova seja a linha certa."""
        repetidos: set[int] = set()
        for exige_nome in (True, False):
            for n, m in enumerate(movimentos):
                if n in repetidos:
                    continue
                for r in self.con.execute(
                        """SELECT id, nome FROM lancamento
                           WHERE data = ? AND valor_cents = ? AND id <= ?
                             AND assinatura_id IS NULL
                             AND NOT (origem IN ('extrato', 'pluggy') AND meio != ?)
                           ORDER BY id""",
                        (m.data.isoformat(), abs(m.valor_cents), self.ultimo_id, meio)).fetchall():
                    if r["id"] in self.usados:
                        continue
                    if exige_nome and _nome_comparavel(r["nome"]) != _nome_comparavel(m.nome):
                        continue
                    self.usados.add(r["id"])
                    self.par[n] = r["id"]
                    repetidos.add(n)
                    break
        for n in repetidos:
            _marcar_origem(self.con, self.par[n], movimentos[n])
        return repetidos


def _marcar_origem(con, lanc_id: int, m: "Movimento") -> None:
    """Um lançamento que já existia e foi reconhecido num movimento da Pluggy
    ganha o banco e o id dela, se ainda não tinha. Nada mais nele muda."""
    if m.banco or m.pluggy_id:
        con.execute("""UPDATE lancamento SET banco = COALESCE(banco, ?),
                       pluggy_id = COALESCE(pluggy_id, ?) WHERE id = ?
                         AND NOT EXISTS (SELECT 1 FROM lancamento WHERE pluggy_id = ?)""",
                    (m.banco, m.pluggy_id, lanc_id, m.pluggy_id))


def _conciliar_assinatura(con, linha, rel: RelatorioImportacao, feitas: set,
                          existentes: _Existentes) -> bool:
    """Liga a cobrança de uma assinatura cadastrada ao lançamento do mês, para
    ela não virar gasto novo. Lançamento que já existia não é alterado: se a
    cobrança tem outro dia, valor ou IOF, o relatório só aponta a diferença. Num
    mês criado por esta importação, o lançamento automático recebe os dados
    reais. Devolve False quando a assinatura já foi conciliada neste mês (a
    segunda cobrança é compra à parte e segue como gasto)."""
    from . import db

    m, a = linha.mov, linha.assinatura
    mes = db.garantir_mes_para_data(con, m.data)
    if (mes["id"], a["id"]) in feitas:
        return False

    valor = abs(m.valor_cents)
    novo = {"data": m.data.isoformat(), "valor_cents": valor, "iof_cents": linha.iof_cents}
    atual = con.execute(
        "SELECT id, data, valor_cents, iof_cents FROM lancamento WHERE ciclo_id = ? AND assinatura_id = ?",
        (mes["id"], a["id"])).fetchone()
    feitas.add((mes["id"], a["id"]))

    item = {"nome": a["nome"], "titulo": m.nome, "mes": mes["rotulo"], **novo}
    if atual is None and existentes.casar([m], "cartao"):
        item["acao"] = "conferida"   # já estava lançada como gasto comum
    elif atual is None:
        db.inserir_lancamento(con, m.data, a["nome"], a["categoria_id"], valor,
                              iof_cents=linha.iof_cents, origem="assinatura", assinatura_id=a["id"],
                              meio="cartao", banco=m.banco, pluggy_id=m.pluggy_id)
        item["acao"] = "criada"
    elif atual["id"] > existentes.ultimo_id:
        con.execute("UPDATE lancamento SET data = ?, valor_cents = ?, iof_cents = ? WHERE id = ?",
                    (novo["data"], valor, linha.iof_cents, atual["id"]))
        _marcar_origem(con, atual["id"], m)
        item["acao"] = "criada"
    else:
        _marcar_origem(con, atual["id"], m)
        antes = {"data": atual["data"], "valor_cents": atual["valor_cents"], "iof_cents": atual["iof_cents"]}
        item["acao"] = "conferida" if antes == novo else "difere"
        if antes != novo:
            item["no_banco"] = antes
    item["_ciclo"] = mes["id"]
    rel.assinaturas.append(item)
    return True


def _importar_fatura(con, formato: str, movimentos: list[Movimento],
                     categorias: dict | None = None, ignorar: set | None = None,
                     guardar_fatura: bool = True) -> RelatorioImportacao:
    """Fatura de cartão: separa assinaturas de gastos (ver classificar.py).
    `guardar_fatura` fica desligado quando os movimentos não são uma fatura
    inteira (ex.: uma janela de datas vinda da Pluggy): o total sairia errado."""
    from . import classificar, db

    cadastradas = db.listar_assinaturas(con)
    linhas = classificar.classificar_fatura(movimentos, cadastradas)
    rel = RelatorioImportacao(formato=formato, lidos=len(movimentos))
    rel.ignorados_fatura = sum(1 for l in linhas if l.tipo == "pagamento")
    rel.iofs_anexados = sum(1 for l in linhas if l.tipo == "iof_anexado")
    rel.fatura = _guardar_fatura(con, movimentos) if guardar_fatura else None

    feitas: set[tuple[int, int]] = set()
    existentes = _Existentes(con)
    historico = Historico(con)
    chaves = _chaves([l.mov for l in linhas])
    gastos = []
    # assinaturas saem na hora; o resto é comparado em bloco com o que já existe
    for l, chave in zip(linhas, chaves):
        m = l.mov
        if l.tipo in ("pagamento", "iof_anexado"):
            continue
        if l.tipo == "parcela":
            # compra parcelada não é gasto novo: o parcelamento tem que estar
            # cadastrado (pitagoras parcelamento), senão conta em dobro
            rel.parcelas.append({"data": m.data.isoformat(), "nome": l.nome_limpo,
                                 "valor_cents": abs(m.valor_cents), "parcela": f"{l.parcela[0]}/{l.parcela[1]}"})
            continue
        if l.tipo == "assinatura" and _conciliar_assinatura(con, l, rel, feitas, existentes):
            continue
        gastos.append((l, chave))

    repetidos = existentes.casar([l.mov for l, _ in gastos], "cartao")
    for n, (l, chave) in enumerate(gastos):
        if n in repetidos:
            rel.duplicados += 1
            continue
        m = l.mov
        cat = _decidir(historico, m, chave, l.iof_cents, rel, categorias, ignorar)
        if not cat:
            continue
        db.inserir_lancamento(con, m.data, m.nome, cat, abs(m.valor_cents), iof_cents=l.iof_cents,
                              origem=m.origem, meio="cartao", banco=m.banco, pluggy_id=m.pluggy_id)
        rel.inseridos += 1

    # assinaturas cadastradas sem cobrança nos meses que a fatura cobre
    ciclos = {i.pop("_ciclo") for i in rel.assinaturas}
    for cid in sorted(ciclos):
        mes = con.execute("SELECT rotulo FROM ciclo WHERE id = ?", (cid,)).fetchone()
        conciliadas = {i["nome"] for i in rel.assinaturas if i["mes"] == mes["rotulo"]}
        for a in cadastradas:
            if a["nome"] not in conciliadas:
                rel.assinaturas_sem_cobranca.append({"nome": a["nome"], "mes": mes["rotulo"]})
    return rel


def importar(con, caminho: Path, categorias: dict | None = None,
             ignorar: set | None = None) -> RelatorioImportacao:
    """Importa um extrato. `categorias` ({chave: categoria}) e `ignorar` ({chave})
    vêm da caixa de revisão do painel; sem eles a sugestão do histórico decide."""
    formato, movimentos = ler_csv(caminho)
    if formato == "nubank-cartao":
        return _importar_fatura(con, formato, movimentos, categorias, ignorar)
    return importar_conta(con, formato, movimentos, categorias, ignorar)


def importar_cartao(con, formato: str, movimentos: list[Movimento],
                    categorias: dict | None = None, ignorar: set | None = None) -> RelatorioImportacao:
    """Movimentos de cartão que não vieram de um arquivo de fatura (sinal do
    módulo: negativo = compra). Mesmo tratamento da fatura, sem guardar total."""
    return _importar_fatura(con, formato, movimentos, categorias, ignorar, guardar_fatura=False)


def importar_conta(con, formato: str, movimentos: list[Movimento],
                   categorias: dict | None = None, ignorar: set | None = None) -> RelatorioImportacao:
    """Movimentos de conta corrente, venham de arquivo ou de API."""
    from . import db

    gastos, ignorados = extrair_gastos(movimentos)
    gastos, pagamentos = _separar_pagamentos(con, movimentos, gastos)
    rel = RelatorioImportacao(
        formato=formato, lidos=len(movimentos),
        ignorados_entrada=ignorados["entradas"], ignorados_fatura=ignorados["fatura"],
        pagamentos_fatura=pagamentos,
    )

    repetidos = _Existentes(con).casar(gastos, "conta")
    historico = Historico(con)
    for n, (m, chave) in enumerate(zip(gastos, _chaves(gastos))):
        if n in repetidos:
            rel.duplicados += 1
            continue

        cat = _decidir(historico, m, chave, 0, rel, categorias, ignorar)
        if not cat:
            continue

        db.inserir_lancamento(con, m.data, m.nome, cat, abs(m.valor_cents), origem=m.origem, meio="conta",
                              banco=m.banco, pluggy_id=m.pluggy_id)
        rel.inseridos += 1

    return rel
