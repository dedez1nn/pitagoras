"""Backup diário com rotação, e o avulso antes de uma operação grande."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db  # noqa: E402


class Backup(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.arq = Path(self._tmp.name) / "gastos.db"
        self.pasta = self.arq.parent / "backups"
        with db.sessao(self.arq) as con:
            db.criar_mes(con, "Nov-26", 100000)
            db.inserir_lancamento(con, date(2026, 11, 5), "Padaria", "lazer", 1200)

    def _diarios(self):
        return sorted(p.name for p in self.pasta.glob("gastos-diario-*.db"))

    def test_banco_vazio_nao_gera_copia(self):
        outro = Path(self._tmp.name) / "vazio" / "gastos.db"
        with db.sessao(outro):
            pass
        self.assertFalse((outro.parent / "backups").exists())

    def test_uma_copia_por_dia_com_o_conteudo(self):
        con = db.conectar(self.arq)
        self.addCleanup(con.close)
        feito = db.backup_diario(con, hoje=date(2026, 12, 8))
        self.assertIsNotNone(feito)
        self.assertIsNone(db.backup_diario(con, hoje=date(2026, 12, 8)))   # já existe
        copia = sqlite3.connect(feito)
        self.addCleanup(copia.close)
        self.assertEqual(copia.execute("SELECT nome FROM lancamento").fetchone()[0], "Padaria")
        self.assertEqual(list(self.pasta.glob("*.tmp")), [])

    def test_a_sessao_faz_a_copia_do_dia(self):
        with db.sessao(self.arq):
            pass
        self.assertEqual(self._diarios(), [f"gastos-diario-{date.today():%Y%m%d}.db"])

    def test_rotacao_so_apaga_diarios_antigos(self):
        self.pasta.mkdir(exist_ok=True)
        avulso = self.pasta / "gastos-antes-pluggy-20261208-104037.db"
        avulso.write_bytes(b"manual")
        con = db.conectar(self.arq)
        self.addCleanup(con.close)
        inicio = date(2026, 11, 1)
        for i in range(20):
            db.backup_diario(con, hoje=inicio + timedelta(days=i), manter=14)
        dias = self._diarios()
        self.assertEqual(len(dias), 14)
        self.assertEqual(dias[0], "gastos-diario-20261107.db")
        self.assertEqual(dias[-1], "gastos-diario-20261120.db")
        self.assertTrue(avulso.exists())

    def test_backup_avulso_com_rotulo(self):
        con = db.conectar(self.arq)
        self.addCleanup(con.close)
        feito = db.fazer_backup(con, "antes-substituir")
        self.assertTrue(feito.name.startswith("gastos-antes-substituir-"))
        self.assertEqual(feito.parent, self.pasta)

    def test_falha_no_backup_nao_impede_a_sessao(self):
        (self.arq.parent / "backups").write_text("não é pasta")
        with db.sessao(self.arq) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
