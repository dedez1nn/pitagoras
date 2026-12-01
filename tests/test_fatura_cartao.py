"""Fatura de cartão: assinatura x gasto. CSV sintético, no formato date,title,amount."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import classificar, csv_import, db  # noqa: E402

CSV = """date,title,amount
2026-11-15,Google Streamflix,"21,00"
2026-11-13,Loja Jogos - Parcela 1/3,"33,00"
2026-11-05,IOF de compra internacional,"2,10"
2026-11-05,Servico *Assistente Sub,"60,00"
2026-11-04,IOF de compra internacional,"7,00"
2026-11-04,Nuvem* Redator Sub,"200,00"
2026-10-24,Pagamento recebido,"- 300,00"
2026-10-22,Padaria Nova,"45,00"
"""


def _banco(tmp):
    with db.sessao(Path(tmp) / "t.db") as con:
        db.criar_mes(con, "Nov-26", 100000)
        for nome, v, iof in (("Redator", 19000, 665), ("Assistente", 5500, 193),
                             ("Streamflix", 2100, 0), ("Sem Cobranca", 3000, 0)):
            db.upsert_assinatura(con, nome, v, iof)
        db.lancar_assinaturas(con, db.obter_mes(con, "Nov-26")["id"], date(2026, 10, 19))
        con.commit()


class Classificar(unittest.TestCase):
    def test_casa_nome_ignorando_acento_espaco_e_pontuacao(self):
        assin = [{"nome": "Stream Flix"}, {"nome": "Gym"}]
        self.assertEqual(classificar.casar_assinatura("Google Streamflix", assin)["nome"], "Stream Flix")
        self.assertIsNone(classificar.casar_assinatura("Gym Center", assin))   # nome curto demais

    def test_tipos_e_iof_anexado_pela_taxa(self):
        with tempfile.TemporaryDirectory() as tmp:
            _banco(tmp)
            texto = CSV
            movs = csv_import._ler_nubank_cartao(texto)
            with db.sessao(Path(tmp) / "t.db") as con:
                linhas = classificar.classificar_fatura(movs, db.listar_assinaturas(con))
        tipos = [l.tipo for l in linhas]
        self.assertEqual(tipos.count("assinatura"), 3)
        self.assertEqual(tipos.count("parcela"), 1)
        self.assertEqual(tipos.count("pagamento"), 1)
        self.assertEqual(tipos.count("iof_anexado"), 2)
        iofs = {l.nome_limpo: l.iof_cents for l in linhas if l.tipo == "assinatura"}
        self.assertEqual(iofs["Nuvem* Redator Sub"], 700)
        self.assertEqual(iofs["Servico *Assistente Sub"], 210)


class ImportarFatura(unittest.TestCase):
    def test_assinatura_concilia_em_vez_de_duplicar(self):
        with tempfile.TemporaryDirectory() as tmp:
            _banco(tmp)
            arq = Path(tmp) / "fatura.csv"
            arq.write_text(CSV, encoding="utf-8")
            with db.sessao(Path(tmp) / "t.db") as con:
                antes = con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0]
                rel = csv_import.importar(con, arq)
                depois = con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0]
                redator = con.execute("SELECT data, valor_cents, iof_cents FROM lancamento WHERE nome = 'Redator'").fetchone()
        self.assertEqual(depois, antes)              # nada novo: Padaria Nova ficou sem categoria
        self.assertEqual(tuple(redator), ("2026-10-19", 19000, 665))   # intocado
        self.assertEqual({i["acao"] for i in rel.assinaturas}, {"difere"})
        self.assertEqual([f["nome"] for f in rel.assinaturas_sem_cobranca], ["Sem Cobranca"])
        self.assertEqual(len(rel.parcelas), 1)        # parcela não vira gasto
        self.assertEqual(rel.sem_categoria[0]["nome"], "Padaria Nova")

    def test_categoria_escolhida_ignorar_e_listagem_para_revisao(self):
        with tempfile.TemporaryDirectory() as tmp:
            _banco(tmp)
            arq = Path(tmp) / "fatura.csv"
            arq.write_text(CSV, encoding="utf-8")
            with db.sessao(Path(tmp) / "t.db") as con:
                rel = csv_import.importar(con, arq)
                con.rollback()
                self.assertEqual(len(rel.sem_categoria), 1)          # só a leitura: nada gravado
                chave = rel.sem_categoria[0]["chave"]
                rel2 = csv_import.importar(con, arq, categorias={chave: "lazer"})
                self.assertEqual((rel2.inseridos, rel2.novos[0]["categoria"], rel2.novos[0]["sugerida"]), (1, "lazer", False))
                con.rollback()
                rel3 = csv_import.importar(con, arq, ignorar={chave})
                self.assertEqual((rel3.inseridos, rel3.ignorados_usuario, rel3.sem_categoria), (0, 1, []))

    def test_mes_novo_recebe_a_assinatura_com_os_dados_reais(self):
        with tempfile.TemporaryDirectory() as tmp:
            _banco(tmp)
            arq = Path(tmp) / "fatura.csv"
            arq.write_text('date,title,amount\n2026-12-04,Nuvem* Redator Sub,"210,00"\n', encoding="utf-8")
            with db.sessao(Path(tmp) / "t.db") as con:
                rel = csv_import.importar(con, arq)
                rel2 = csv_import.importar(con, arq)
                linhas = con.execute("SELECT data, valor_cents FROM lancamento "
                                     "WHERE nome = 'Redator' ORDER BY data").fetchall()
        self.assertEqual([i["acao"] for i in rel.assinaturas], ["criada"])
        self.assertEqual([i["acao"] for i in rel2.assinaturas], ["conferida"])
        self.assertEqual([tuple(l) for l in linhas], [("2026-10-19", 19000), ("2026-12-04", 21000)])

    def test_assinatura_ja_lancada_a_mao_nao_repete(self):
        with tempfile.TemporaryDirectory() as tmp:
            _banco(tmp)
            arq = Path(tmp) / "fatura.csv"
            arq.write_text(CSV, encoding="utf-8")
            with db.sessao(Path(tmp) / "t.db") as con:
                con.execute("DELETE FROM lancamento WHERE nome = 'Redator'")
                db.inserir_lancamento(con, date(2026, 11, 4), "redator", "assinaturas", 20000)
                antes = con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0]
                rel = csv_import.importar(con, arq)
                depois = con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0]
        self.assertEqual(depois, antes)
        self.assertEqual(rel.inseridos, 0)

    def test_formato_detectado_pelo_cabecalho(self):
        self.assertEqual(csv_import.detectar_formato(CSV), "nubank-cartao")


class PagamentoDaFatura(unittest.TestCase):
    # a fatura de CSV soma R$ 368,10 e vence em 25/11
    def _conta(self, tmp, *linhas):
        arq = Path(tmp) / "conta.csv"
        arq.write_text("Data Lançamento;Histórico;Descrição;Valor;Saldo\n" + "".join(
            f"{d};{hist};{nome};-{valor};0,00\n" for d, hist, nome, valor in linhas), encoding="utf-8")
        return arq

    def _importar(self, *linhas, com_fatura=True):
        with tempfile.TemporaryDirectory() as tmp:
            _banco(tmp)
            fatura = Path(tmp) / "fatura.csv"
            fatura.write_text(CSV, encoding="utf-8")
            with db.sessao(Path(tmp) / "t.db") as con:
                if com_fatura:
                    csv_import.importar(con, fatura)
                return csv_import.importar(con, self._conta(tmp, *linhas))

    def _pagos(self, rel):
        return [(p["data"], p["valor_cents"]) for p in rel.pagamentos_fatura]

    def test_total_e_vencimento_guardados(self):
        with tempfile.TemporaryDirectory() as tmp:
            _banco(tmp)
            arq = Path(tmp) / "fatura.csv"
            arq.write_text(CSV, encoding="utf-8")
            with db.sessao(Path(tmp) / "t.db") as con:
                rel = csv_import.importar(con, arq)
                rel2 = csv_import.importar(con, arq)
                antigo = Path(tmp) / "antigo.csv"
                antigo.write_text('date,title,amount\n2026-11-01,Loja,"10,00"\n', encoding="utf-8")
                rel3 = csv_import.importar(con, antigo)
                total = con.execute("SELECT total_cents FROM fatura").fetchone()[0]
        self.assertEqual(rel.fatura, {"vencimento": "2026-11-25", "total_cents": 36810, "nova": True})
        self.assertEqual((rel2.fatura["nova"], rel3.fatura["nova"], total), (False, False, 36810))

    def test_pix_proximo_do_total_perto_do_vencimento_nao_vira_gasto(self):
        rel = self._importar(("25/11/2026", "Pix enviado", "Titular", "366,00"))
        self.assertEqual(self._pagos(rel), [("2026-11-25", 36600)])
        self.assertEqual((rel.novos, rel.sem_categoria), ([], []))

    def test_so_o_mais_proximo_e_tratado_como_pagamento(self):
        rel = self._importar(("24/11/2026", "Pix enviado", "Outro", "366,00"),
                             ("25/11/2026", "Pix enviado", "Titular", "369,00"))
        self.assertEqual(self._pagos(rel), [("2026-11-25", 36900)])
        self.assertEqual([i["nome"] for i in rel.sem_categoria], ["Outro"])

    def test_fora_da_folga_da_janela_ou_sem_pix_continua_gasto(self):
        rel = self._importar(("25/11/2026", "Pix enviado", "Valor longe", "300,00"),
                             ("05/11/2026", "Pix enviado", "Antes da janela", "368,50"),
                             ("25/11/2026", "Compra no débito", "Loja", "368,50"))
        self.assertEqual(self._pagos(rel), [])
        self.assertEqual(len(rel.sem_categoria), 3)

    def test_pagamento_identificado_no_arquivo_dispensa_a_suposicao(self):
        rel = self._importar(("25/11/2026", "Pix enviado", "Cp :18236120-Titular", "368,50"),
                             ("26/11/2026", "Pix enviado", "Outro", "368,50"))
        self.assertEqual((self._pagos(rel), rel.ignorados_fatura), ([], 1))
        self.assertEqual([i["nome"] for i in rel.sem_categoria], ["Outro"])

    def test_sem_a_fatura_importada_nada_muda(self):
        rel = self._importar(("25/11/2026", "Pix enviado", "Titular", "368,50"), com_fatura=False)
        self.assertEqual((self._pagos(rel), len(rel.sem_categoria)), ([], 1))


if __name__ == "__main__":
    unittest.main()
