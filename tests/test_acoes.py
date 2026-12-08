"""Criar mês e lançar: as regras que a CLI e o painel compartilham."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import acoes, db  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.con = db.conectar(Path(self._tmp.name) / "t.db")
        self.addCleanup(self.con.close)
        db.migrar(self.con)
        db.criar_mes(self.con, "Set-26", 150000)
        db.upsert_assinatura(self.con, "Streaming", 2990)


class NovoMes(Base):
    def test_herda_recebimento_e_lanca_assinaturas(self):
        r = acoes.novo_mes(self.con, "outubro-2026")
        self.assertEqual(r.mes["rotulo"], "Out-26")
        self.assertEqual(r.mes["recebimento_cents"], 150000)
        self.assertEqual(r.mes["recebimento_manual"], 0)
        self.assertEqual(len(r.assinaturas), 1)

    def test_recebimento_informado_fica_fixo(self):
        r = acoes.novo_mes(self.con, "Out-26", "2.000,00")
        self.assertEqual(r.mes["recebimento_cents"], 200000)
        self.assertEqual(r.mes["recebimento_manual"], 1)

    def test_recusas(self):
        for rotulo, rec, trecho in (("", None, "informe o rótulo"),
                                    ("Xyz-26", None, "não reconheci"),
                                    ("Set-26", None, "já existe"),
                                    ("Out-26", "abc", "recebimento inválido")):
            with self.subTest(rotulo=rotulo, rec=rec):
                with self.assertRaises(acoes.Recusado) as ctx:
                    acoes.novo_mes(self.con, rotulo, rec)
                self.assertIn(trecho, str(ctx.exception))
        self.assertIsNone(db.obter_mes(self.con, "Out-26"))

    def test_lancamento_em_mes_inedito_cria_igual_ao_mes_novo(self):
        criado = db.garantir_mes_por_rotulo(self.con, "Out-26")
        self.assertEqual(criado["recebimento_cents"], 150000)
        n = self.con.execute("SELECT COUNT(*) FROM lancamento WHERE nome = 'Streaming'").fetchone()[0]
        self.assertEqual(n, 1)


class LancarLinha(Base):
    def test_lanca_e_devolve_o_mes(self):
        r = acoes.lancar_linha(self.con, "padaria 12,50 lazer 05/09/26")
        self.assertEqual((r.linha.nome, r.linha.valor_cents, r.linha.meio), ("padaria", 1250, "conta"))
        self.assertEqual(r.mes["rotulo"], "Set-26")

    def test_recusas(self):
        for linha, trecho in (("padaria lazer", "faltou o valor"),
                              ("12,50 lazer", "faltou o nome"),
                              ("coisa inedita 12,50", "categoria")):
            with self.subTest(linha=linha):
                with self.assertRaises(acoes.Recusado) as ctx:
                    acoes.lancar_linha(self.con, linha)
                self.assertIn(trecho, str(ctx.exception))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
