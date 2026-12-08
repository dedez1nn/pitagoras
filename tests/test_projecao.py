"""Projeção do fechamento pelo ritmo dos meses anteriores."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db, projecao  # noqa: E402


class Projecao(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.con = db.conectar(Path(self._tmp.name) / "t.db")
        self.addCleanup(self.con.close)
        db.migrar(self.con)
        for r in ("Jun-26", "Jul-26", "Ago-26", "Set-26"):
            db.criar_mes(self.con, r, 300000)
        self.set = db.obter_mes(self.con, "Set-26")

    def _dias_conta(self, rotulo):
        ini, fim = db.intervalo_conta(self.con, db.obter_mes(self.con, rotulo))
        return (fim - ini).days + 1

    def _lazer_no_mes(self, rotulo, cents, nome="Bar"):
        ini, _ = db.intervalo_conta(self.con, db.obter_mes(self.con, rotulo))
        db.inserir_lancamento(self.con, ini, nome, "lazer", cents, meio="conta")

    def test_projeta_o_variavel_pelo_ritmo_dos_meses_anteriores(self):
        for r in ("Jun-26", "Jul-26", "Ago-26"):
            self._lazer_no_mes(r, 3000 * self._dias_conta(r))   # R$ 30 por dia
        hoje = date(2026, 9, 10)
        self._lazer_no_mes("Set-26", 5000)
        p = projecao.projetar(self.con, self.set, hoje)
        ini, fim = db.intervalo_conta(self.con, self.set)
        faltam = (fim - hoje).days
        self.assertEqual(p["base"], "historico")
        self.assertEqual(p["meses_base"], ["Ago-26", "Jul-26", "Jun-26"])
        self.assertEqual(p["categorias"]["lazer"]["projecao_cents"], 5000 + 3000 * faltam)
        self.assertEqual(p["total_cents"], 5000 + 3000 * faltam)

    def test_fixos_nao_ganham_ritmo(self):
        # parcela (reconhecida pelo "n/t" no fim do nome) e assinatura
        aid = db.upsert_assinatura(self.con, "Streaming", 2990)
        for r, parcela in (("Jun-26", "1/4"), ("Jul-26", "2/4"), ("Ago-26", "3/4"), ("Set-26", "4/4")):
            m = db.obter_mes(self.con, r)
            inicio = date.fromisoformat(m["inicio"])
            db.inserir_lancamento(self.con, inicio, f"Loja {parcela}", "jogos", 5000, meio="cartao")
            db.inserir_lancamento(self.con, inicio, "Streaming", "assinaturas", 2990,
                                  origem="assinatura", assinatura_id=aid, meio="cartao")
        p = projecao.projetar(self.con, self.set, date(2026, 8, 25))
        self.assertEqual(p["categorias"]["jogos"]["projecao_cents"], 5000)
        self.assertEqual(p["categorias"]["assinaturas"]["projecao_cents"], 2990)

    def test_mes_vazio_nao_conta_como_economia(self):
        for r in ("Jul-26", "Ago-26"):              # Jun-26 fica sem nada
            self._lazer_no_mes(r, 3000 * self._dias_conta(r))
        p = projecao.projetar(self.con, self.set, date(2026, 9, 10))
        self.assertEqual(p["meses_base"], ["Ago-26", "Jul-26"])

    def test_sem_historico_usa_o_ritmo_do_mes(self):
        self._lazer_no_mes("Set-26", 10000)
        p = projecao.projetar(self.con, self.set, date(2026, 9, 10))
        ini, fim = db.intervalo_conta(self.con, self.set)
        self.assertEqual(p["base"], "mes")
        corridos = (date(2026, 9, 10) - ini).days + 1
        esperado = 10000 + round(10000 / corridos * ((fim - ini).days + 1 - corridos))
        self.assertEqual(p["total_cents"], esperado)

    def test_mes_encerrado_projeta_o_que_ja_foi(self):
        for r in ("Jun-26", "Jul-26", "Ago-26"):
            self._lazer_no_mes(r, 3000 * self._dias_conta(r))
        self._lazer_no_mes("Set-26", 7000)
        p = projecao.projetar(self.con, self.set, date(2026, 12, 1))
        self.assertEqual(p["base"], "encerrado")
        self.assertEqual(p["total_cents"], 7000)

    def test_investimento_nao_e_projetado(self):
        for r in ("Jun-26", "Jul-26", "Ago-26"):
            ini, _ = db.intervalo_conta(self.con, db.obter_mes(self.con, r))
            db.inserir_lancamento(self.con, ini, "Aporte", "investimento", 50000)
        p = projecao.projetar(self.con, self.set, date(2026, 9, 10))
        self.assertEqual(p["categorias"]["investimento"]["projecao_cents"], 0)
        self.assertEqual(p["total_cents"], 0)


if __name__ == "__main__":
    unittest.main()
