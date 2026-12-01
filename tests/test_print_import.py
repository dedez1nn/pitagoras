"""Leitura de prints do extrato: parser do texto OCR e mescla de prints.

O texto de exemplo é sintético (nomes inventados), no formato que o tesseract
devolveu para os prints reais, com o mesmo tipo de ruído: ícones lidos como
lixo antes do nome e a data do dia ora como cabeçalho, ora ao lado do valor.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db, print_import as P  # noqa: E402

PRINT_1 = """\
231129 w T e )
&  Transagoes R
Extrato Agendamentos
Novembro
Dom, 15/11/2026
1\\ Pix enviado -R$ 31,11
Loja Exemplo International
Qua, 11/11/2026
Compra no débito -R$ 14,00
6 Padaria Modelo
Cidade Bra
Seg, 09/11/2026
Compra no débito -R$ 4,44
B Acougue Teste Lcidade Bra
"""

# começa onde o anterior terminou (repete o último item) e não traz o
# cabeçalho do dia dos primeiros itens
PRINT_2 = """\
&  Transagoes R
Compra no débito -R$ 4,44
B Acougue Teste Lcidade Bra
Compra no débito -R$ 20,00
& Oficina Exemplo
Cidade Bra
\\l, Pix recebido R$ 50,00
Maria Exemplo Silva
Sab, 07/11/2026
1\\ Pix enviado -R$ 41,23
Servico Ficticio Sa
"""

PRINT_DATA_AO_LADO = """\
Qui, 29/10/2026
Compra no débito -R$ 18,25
6 Mercado Alfa 29/10/2026
Vila Bra
" Resgate R$ 222,22
Banco Exemplo CDB 29/10/2026
2 Aplicação -R$ 100,00
Banco Exemplo CDB 29/10/2026
"""


class ParseTexto(unittest.TestCase):
    def test_extrai_tipo_nome_valor_e_data_do_cabecalho(self):
        it = P.parse_texto(PRINT_1)
        self.assertEqual(len(it), 3)
        self.assertEqual(it[0]["tipo"], "Pix enviado")
        self.assertEqual(it[0]["nome"], "Loja Exemplo International")
        self.assertEqual(it[0]["valor_cents"], 3111)
        self.assertEqual(it[0]["data"], "2026-11-15")
        self.assertFalse(it[0]["entrada"])

    def test_compra_tira_icone_e_cidade(self):
        it = P.parse_texto(PRINT_1)
        self.assertEqual(it[1]["nome"], "Padaria Modelo")        # "6" e "Cidade Bra" somem
        self.assertEqual(it[2]["nome"], "Acougue Teste")         # "B" e "Lcidade Bra" somem

    def test_entrada_e_prefixo_de_icone_no_pix(self):
        it = P.parse_texto(PRINT_2)
        recebido = next(i for i in it if i["tipo"] == "Pix recebido")
        self.assertTrue(recebido["entrada"])
        self.assertEqual(recebido["nome"], "Maria Exemplo Silva")   # "\l," some

    def test_item_sem_cabecalho_fica_sem_data(self):
        it = P.parse_texto(PRINT_2)
        self.assertIsNone(it[0]["data"])
        self.assertEqual(it[-1]["data"], "2026-11-07")

    def test_data_ao_lado_do_valor_e_tipos(self):
        it = P.parse_texto(PRINT_DATA_AO_LADO)
        self.assertEqual([i["tipo"] for i in it], ["Compra no débito", "Resgate", "Aplicação"])
        self.assertEqual(it[0]["nome"], "Mercado Alfa")
        self.assertEqual(it[0]["data"], "2026-10-29")
        self.assertTrue(it[1]["entrada"])
        self.assertFalse(it[2]["entrada"])

    def test_texto_sem_transacao(self):
        self.assertEqual(P.parse_texto("Extrato Agendamentos\nNovembro\n"), [])


class Mesclar(unittest.TestCase):
    def test_sobreposicao_nao_duplica(self):
        m = P.mesclar([P.parse_texto(PRINT_1), P.parse_texto(PRINT_2)])
        valores = [i["valor_cents"] for i in m]
        self.assertEqual(valores.count(444), 1)
        self.assertEqual(len(m), 3 + 3)   # 3 do primeiro + 3 novos do segundo

    def test_data_herdada_do_print_anterior(self):
        m = P.mesclar([P.parse_texto(PRINT_1), P.parse_texto(PRINT_2)])
        oficina = next(i for i in m if i["nome"] == "Oficina Exemplo")
        self.assertEqual(oficina["data"], "2026-11-09")
        self.assertTrue(oficina["data_inferida"])

    def test_print_repetido_inteiro_e_ignorado(self):
        a = P.parse_texto(PRINT_1)
        self.assertEqual(len(P.mesclar([a, a])), len(a))

    def test_mesmo_valor_em_dias_diferentes_nao_e_sobreposicao(self):
        x = [{"data": "2026-10-28", "tipo": "Compra no débito", "nome": "Mercado", "valor_cents": 1825, "entrada": False}]
        y = [{"data": "2026-10-26", "tipo": "Compra no débito", "nome": "Mercado", "valor_cents": 1825, "entrada": False}]
        self.assertEqual(len(P.mesclar([x, y])), 2)


class MarcarDuplicados(unittest.TestCase):
    def test_marca_ja_lancado_e_sugere_so_gastos(self):
        with tempfile.TemporaryDirectory() as tmp:
          with db.sessao(Path(tmp) / "t.db") as con:
            db.criar_mes(con, "Nov-26", 100000)
            db.inserir_lancamento(con, date(2026, 11, 11), "Padaria", "lazer", 1400)
            itens = P.mesclar([P.parse_texto(PRINT_1), P.parse_texto(PRINT_DATA_AO_LADO)])
            P.marcar_duplicados(con, itens)
            por_nome = {i["nome"]: i for i in itens}
            self.assertTrue(por_nome["Padaria Modelo"]["ja_lancado"])
            self.assertFalse(por_nome["Padaria Modelo"]["marcado"])
            self.assertTrue(por_nome["Loja Exemplo International"]["marcado"])
            resgate = next(i for i in itens if i["tipo"] == "Resgate")
            aplicacao = next(i for i in itens if i["tipo"] == "Aplicação")
            self.assertFalse(resgate["marcado"])      # entrada
            self.assertFalse(aplicacao["marcado"])    # investimento, não gasto


class Conflitos(unittest.TestCase):
    def _item(self, d, nome, v):
        return {"data": d, "nome": nome, "valor_cents": v}

    def test_acha_mesma_data_e_valor_e_nao_reaproveita_o_mesmo_lancamento(self):
        with tempfile.TemporaryDirectory() as tmp:
            with db.sessao(Path(tmp) / "t.db") as con:
                db.criar_mes(con, "Nov-26", 100000)
                antigo = db.inserir_lancamento(con, date(2026, 11, 11), "Padaria", "lazer", 1400)
                itens = [self._item("2026-11-11", "Padaria Modelo", 1400),
                         self._item("2026-11-11", "Padaria Modelo 2", 1400),   # só há um antigo
                         self._item("2026-11-12", "Outro", 1400)]
                achados = P.achar_conflitos(con, itens)
                self.assertEqual(list(achados), [0])
                self.assertEqual(achados[0], {"id": antigo, "nome": "Padaria"})


if __name__ == "__main__":
    unittest.main()
