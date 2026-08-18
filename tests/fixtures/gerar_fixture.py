#!/usr/bin/env python3
"""Gera tests/fixtures/exemplo.ods — a planilha sintética dos testes.

Os testes precisavam da planilha pessoal para provar que a importação
reconcilia, o que obrigava a versionar dados financeiros reais. Este gerador
produz uma planilha equivalente com números inventados.

Ela reproduz de propósito a armadilha que quebrou a primeira versão do
importador: nem toda linha tem o registro nas mesmas colunas. Algumas linhas
levam uma célula vazia com `number-columns-repeated` altíssimo no início, que
o leitor precisa tratar sem deslocar o registro. É o que garante que a leitura
ancorada na data continue sendo exercitada.

Rode depois de mudar o layout esperado:
    python3 tests/fixtures/gerar_fixture.py
"""

from __future__ import annotations

import zipfile
from pathlib import Path

DESTINO = Path(__file__).parent / "exemplo.ods"

RECEBIMENTO = 2000.00
ROTULO = "Mai-24"
PERIODO = "GASTOS (18 abr – 18 mai)"

ORCAMENTO = [
    ("Investimento", 0.20),
    ("Educação",     0.10),
    ("Lazer",        0.30),
    ("Assinaturas",  0.25),
    ("Jogos",        0.15),
]

# (nome, categoria, iof, valor, data, deslocar)
# "deslocar" injeta a célula repetida que provoca a irregularidade de colunas.
LANCAMENTOS = [
    ("mercado central",   "lazer",       0.00,  120.50, "2024-04-18", False),
    ("apostila",          "educação",    0.00,   85.00, "2024-04-19", True),
    ("loja de jogos",     "jogos",       3.40,   97.30, "2024-04-22", False),
    ("assinaturas",       "assinaturas", 9.15,  310.40, "2024-04-25", True),
    ("padaria do bairro", "lazer",       0.00,   18.75, "2024-05-02", True),
    ("cinema",            "lazer",       0.00,   64.00, "2024-05-05", False),
    ("curso online",      "educação",    2.10,   49.90, "2024-05-08", True),
    ("lanchonete",        "lazer",       0.00,   32.60, "2024-05-11", False),
    ("dlc de jogo",       "jogos",       0.00,   45.00, "2024-05-14", True),
    ("farmácia",          "lazer",       0.00,   27.40, "2024-05-18", False),
]

ASSINATURAS = [
    ("Serviço A", 140.00, 4.20),
    ("Serviço B",  90.40, 2.71),
    ("Serviço C",  50.00, 1.50),
    ("Serviço D",  30.00, 0.74),
]

CAB_ESQ = ["CATEGORIA", "PCT ESTIP.", "VALOR"]
CAB_MEIO = ["NOME", "CATEGORIA", "IMPOSTO", "VALOR", "DATA"]
CAB_DIR = ["CATEGORIA", "SUBTOTAL", "%"]


def esc(t: str) -> str:
    return (str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def c_txt(v) -> str:
    return f'<table:table-cell office:value-type="string"><text:p>{esc(v)}</text:p></table:table-cell>'


def c_moeda(v: float) -> str:
    return (f'<table:table-cell office:value-type="currency" office:currency="BRL"'
            f' office:value="{v:.2f}"><text:p>R$ {v:.2f}</text:p></table:table-cell>')


def c_pct(v: float) -> str:
    return (f'<table:table-cell office:value-type="percentage" office:value="{v:.6f}">'
            f'<text:p>{v * 100:.2f}%</text:p></table:table-cell>')


def c_data(iso: str) -> str:
    d, m, a = iso[8:10], iso[5:7], iso[2:4]
    return (f'<table:table-cell office:value-type="date" office:date-value="{iso}">'
            f'<text:p>{d}/{m}/{a}</text:p></table:table-cell>')


def c_vazio(n: int = 1) -> str:
    if n <= 0:
        return ""
    rep = f' table:number-columns-repeated="{n}"' if n > 1 else ""
    return f"<table:table-cell{rep}/>"


def linha(celulas: str) -> str:
    return f"<table:table-row>{celulas}</table:table-row>"


def montar() -> str:
    linhas: list[str] = []

    linhas.append(linha(c_txt("RECEBIMENTO") + c_vazio(3) + c_txt(PERIODO)))
    linhas.append(linha(c_txt("TOTAL")))
    linhas.append(linha(c_moeda(RECEBIMENTO)))

    cab = "".join(c_txt(t) for t in CAB_ESQ) + c_vazio(3)
    cab += "".join(c_txt(t) for t in CAB_MEIO) + c_vazio(1)
    cab += "".join(c_txt(t) for t in CAB_DIR)
    linhas.append(linha(cab))

    total_por_cat: dict[str, float] = {}
    for nome, cat, iof, valor, _data, _desl in LANCAMENTOS:
        chave = cat.lower()
        total_por_cat[chave] = total_por_cat.get(chave, 0.0) + valor + iof

    n = max(len(LANCAMENTOS), len(ORCAMENTO))
    for i in range(n):
        cel = ""

        if i < len(ORCAMENTO):
            nome_cat, pct = ORCAMENTO[i]
            cel += c_txt(nome_cat) + c_pct(pct) + c_moeda(RECEBIMENTO * pct)
        else:
            cel += c_vazio(3)
        cel += c_vazio(3)

        if i < len(LANCAMENTOS):
            nome, cat, iof, valor, data, deslocar = LANCAMENTOS[i]
            if deslocar:
                # Célula vazia com repetição enorme: é o preenchimento até o fim
                # da planilha que o LibreOffice grava, e a origem do
                # desalinhamento de colunas entre linhas.
                cel += c_vazio(1024)
            cel += c_txt(nome) + c_txt(cat) + c_moeda(iof) + c_moeda(valor) + c_data(data)
        else:
            cel += c_vazio(5)

        if i < len(ORCAMENTO):
            nome_cat, _ = ORCAMENTO[i]
            gasto = total_por_cat.get(nome_cat.lower(), 0.0)
            cel += c_vazio(1) + c_txt(nome_cat) + c_moeda(gasto) + c_pct(gasto / RECEBIMENTO)

        linhas.append(linha(cel))

    linhas.append(linha(""))
    linhas.append(linha("".join(c_txt(t) for t in ["NOME", "VALOR", "TAXAS (IOF)", "SUBTOTAL"])))
    for nome, valor, iof in ASSINATURAS:
        linhas.append(linha(c_txt(nome) + c_moeda(valor) + c_moeda(iof)))

    corpo = "".join(linhas)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<office:document-content'
        ' xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
        ' xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"'
        ' xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
        ' office:version="1.3">'
        "<office:body><office:spreadsheet>"
        f'<table:table table:name="{ROTULO}">'
        '<table:table-column table:number-columns-repeated="16"/>'
        f"{corpo}"
        "</table:table>"
        "</office:spreadsheet></office:body></office:document-content>"
    )


MANIFEST = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"'
    ' manifest:version="1.3">'
    '<manifest:file-entry manifest:full-path="/" manifest:version="1.3"'
    ' manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/>'
    '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
    "</manifest:manifest>"
)


def gerar(destino: Path = DESTINO) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            zipfile.ZipInfo("mimetype"),
            b"application/vnd.oasis.opendocument.spreadsheet",
            compress_type=zipfile.ZIP_STORED,
        )
        z.writestr("META-INF/manifest.xml", MANIFEST)
        z.writestr("content.xml", montar())
    return destino


def totais() -> tuple[dict[str, int], int]:
    """Os totais esperados, em centavos — a resposta que o teste compara."""
    por_cat = {c.lower().replace("ç", "c").replace("ã", "a"): 0
               for c, _ in ORCAMENTO}
    for _nome, cat, iof, valor, _d, _x in LANCAMENTOS:
        chave = cat.lower().replace("ç", "c").replace("ã", "a")
        por_cat[chave] += round(valor * 100) + round(iof * 100)
    return por_cat, sum(por_cat.values())


if __name__ == "__main__":
    caminho = gerar()
    cats, total = totais()
    print(f"{caminho}  ({caminho.stat().st_size} bytes)")
    for k, v in cats.items():
        print(f"  {k:<14}{v / 100:>10.2f}")
    print(f"  {'TOTAL':<14}{total / 100:>10.2f}")
