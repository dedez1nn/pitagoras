"""Conta (débito/Pix) conta pelo mês do calendário ou pelo recebimento; cartão, pela fatura."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db  # noqa: E402


def _banco(tmp):
    con = db.conectar(Path(tmp) / "t.db")
    db.migrar(con)
    for r in ("Set-26", "Out-26", "Nov-26"):
        db.criar_mes(con, r, 100000)
    con.commit()
    return con


def _rotulo(con, lanc_id):
    return db.mes_do_lancamento(con, lanc_id)["rotulo"]


class ContaCartao(unittest.TestCase):
    def test_conta_segue_calendario_e_cartao_segue_fatura(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = _banco(tmp)
            # 25/10: conta é Out (calendário), cartão é Nov (fatura fecha 18)
            conta = db.inserir_lancamento(con, date(2026, 10, 25), "Padaria", "lazer", 1200, meio="conta")
            cartao = db.inserir_lancamento(con, date(2026, 10, 25), "Loja", "lazer", 1200, meio="cartao")
            self.assertEqual(_rotulo(con, conta), "Out-26")
            self.assertEqual(_rotulo(con, cartao), "Nov-26")

    def test_dia_1_a_18_so_difere_no_cartao(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = _banco(tmp)
            c = db.inserir_lancamento(con, date(2026, 11, 3), "Pix", "lazer", 500, meio="conta")
            k = db.inserir_lancamento(con, date(2026, 11, 3), "Cartao", "lazer", 500, meio="cartao")
            self.assertEqual(_rotulo(con, c), "Nov-26")
            self.assertEqual(_rotulo(con, k), "Nov-26")

    def test_recebimento_no_dia_3_empurra_dias_1_e_2_para_o_mes_anterior(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = _banco(tmp)
            nov = db.obter_mes(con, "Nov-26")
            db.definir_recebimento_data(con, nov["id"], date(2026, 11, 3))
            dia2 = db.inserir_lancamento(con, date(2026, 11, 2), "A", "lazer", 100, meio="conta")
            dia3 = db.inserir_lancamento(con, date(2026, 11, 3), "B", "lazer", 100, meio="conta")
            self.assertEqual(_rotulo(con, dia2), "Out-26")
            self.assertEqual(_rotulo(con, dia3), "Nov-26")

    def test_definir_recebimento_realoca_o_que_ja_estava_lancado(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = _banco(tmp)
            lid = db.inserir_lancamento(con, date(2026, 11, 1), "Lanche", "lazer", 1990, meio="conta")
            self.assertEqual(_rotulo(con, lid), "Nov-26")
            movidos = db.definir_recebimento_data(con, db.obter_mes(con, "Nov-26")["id"], date(2026, 11, 3))
            self.assertEqual(movidos, 1)
            self.assertEqual(_rotulo(con, lid), "Out-26")

    def test_intervalo_da_conta_vai_ate_a_vespera_do_proximo_recebimento(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = _banco(tmp)
            db.definir_recebimento_data(con, db.obter_mes(con, "Out-26")["id"], date(2026, 10, 1))
            db.definir_recebimento_data(con, db.obter_mes(con, "Nov-26")["id"], date(2026, 11, 3))
            ini, fim = db.intervalo_conta(con, db.obter_mes(con, "Out-26"))
            self.assertEqual((ini, fim), (date(2026, 10, 1), date(2026, 11, 2)))

    def test_mes_inedito_da_conta_e_criado(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = _banco(tmp)
            lid = db.inserir_lancamento(con, date(2026, 12, 5), "Pix", "lazer", 100, meio="conta")
            self.assertEqual(_rotulo(con, lid), "Dez-26")

    def test_migracao_marca_assinatura_e_parcela_como_cartao(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = db.conectar(Path(tmp) / "t.db")
            db.migrar(con)
            db.criar_mes(con, "Nov-26", 100000)
            db.upsert_assinatura(con, "Streamflix", 2100, 0)
            db.lancar_assinaturas(con, db.obter_mes(con, "Nov-26")["id"], date(2026, 10, 19))
            meios = {r["meio"] for r in con.execute("SELECT meio FROM lancamento")}
            self.assertEqual(meios, {"cartao"})

    def test_meio_invalido_e_rejeitado(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = _banco(tmp)
            with self.assertRaises(ValueError):
                db.inserir_lancamento(con, date(2026, 11, 3), "X", "lazer", 100, meio="dinheiro")


if __name__ == "__main__":
    unittest.main()
