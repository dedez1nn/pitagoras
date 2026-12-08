"""Orçado x real, divisão sugerida e ajuste do orçamento."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db, orcamento  # noqa: E402

HOJE = date(2026, 10, 25)


class Orcamento(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.con = db.conectar(Path(self._tmp.name) / "t.db")
        self.addCleanup(self.con.close)
        db.migrar(self.con)
        for r in ("Jun-26", "Jul-26", "Ago-26", "Set-26", "Out-26", "Nov-26"):
            db.criar_mes(self.con, r, 100000)
        self.out = db.obter_mes(self.con, "Out-26")

    def _gastos(self, lazer: int, jogos: int):
        for r in ("Jun-26", "Jul-26", "Ago-26", "Set-26"):
            inicio = date.fromisoformat(db.obter_mes(self.con, r)["inicio"])
            db.inserir_lancamento(self.con, inicio, "Bar", "lazer", lazer, meio="cartao")
            db.inserir_lancamento(self.con, inicio, "Loja", "jogos", jogos, meio="cartao")

    def _cat(self, sug, cid):
        return next(c for c in sug["categorias"] if c["id"] == cid)

    def test_sugere_o_real_e_a_sobra_vai_para_investimento(self):
        self._gastos(lazer=40000, jogos=12400)
        sug = orcamento.sugerir(self.con, self.out, HOJE)
        self.assertEqual(sug["meses_base"], ["Jul-26", "Ago-26", "Set-26"])
        self.assertTrue(sug["cabe"])
        self.assertAlmostEqual(self._cat(sug, "lazer")["real_pct"], 40.0)
        self.assertEqual(self._cat(sug, "lazer")["sugerido_pct"], 40)
        self.assertEqual(self._cat(sug, "jogos")["sugerido_pct"], 12)
        self.assertEqual(self._cat(sug, "investimento")["sugerido_pct"], 48)
        self.assertEqual(sum(c["sugerido_pct"] for c in sug["categorias"]), 100)

    def test_gasto_acima_do_recebimento_nao_inventa_divisao(self):
        self._gastos(lazer=90000, jogos=20000)
        sug = orcamento.sugerir(self.con, self.out, HOJE)
        self.assertFalse(sug["cabe"])
        self.assertIsNone(self._cat(sug, "lazer")["sugerido_pct"])
        self.assertEqual(sug["cortar_cents"], 10000)
        with self.assertRaises(ValueError):
            orcamento.aplicar(self.con, sug, self.out)

    def test_definir_muda_do_mes_em_diante(self):
        meses = orcamento.definir(self.con, "lazer", 45, self.out)
        self.assertEqual(meses, ["Out-26", "Nov-26"])
        pct = lambda r: self.con.execute(
            "SELECT pct FROM orcamento o JOIN ciclo c ON c.id = o.ciclo_id "
            "WHERE c.rotulo = ? AND categoria_id = 'lazer'", (r,)).fetchone()[0]
        self.assertAlmostEqual(pct("Out-26"), 0.45)
        self.assertAlmostEqual(pct("Nov-26"), 0.45)
        self.assertAlmostEqual(pct("Set-26"), 0.35)      # o passado fica
        self.assertAlmostEqual(orcamento.soma(self.con, self.out), 110)

    def test_definir_recusa(self):
        for cat, pct in (("xyz", 10), ("lazer", 150), ("lazer", -1)):
            with self.subTest(cat=cat, pct=pct), self.assertRaises(ValueError):
                orcamento.definir(self.con, cat, pct, self.out)

    def test_aplicar_fecha_100(self):
        self._gastos(lazer=40000, jogos=12400)
        orcamento.aplicar(self.con, orcamento.sugerir(self.con, self.out, HOJE), self.out)
        self.assertAlmostEqual(orcamento.soma(self.con, self.out), 100)
        self.assertAlmostEqual(orcamento.soma(self.con, db.obter_mes(self.con, "Nov-26")), 100)

    def test_sem_mes_fechado(self):
        sug = orcamento.sugerir(self.con, self.out, date(2026, 5, 1))
        self.assertEqual(sug["meses_base"], [])
        self.assertFalse(sug["cabe"])
        self.assertEqual(sug["cortar_cents"], 0)


if __name__ == "__main__":
    unittest.main()
