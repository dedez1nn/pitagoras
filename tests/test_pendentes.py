"""Gastos que a sincronização deixou sem categoria: contados e avisados."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db, server, sincronizar  # noqa: E402
from gastos.cli import main, superficies  # noqa: E402


def _resultado(*datas):
    rel = SimpleNamespace(sem_categoria=[{"data": d} for d in datas])
    return SimpleNamespace(relatorios=lambda: [rel])


class Pendentes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.arq = Path(self._tmp.name) / "t.db"
        with db.sessao(self.arq) as con:
            db.criar_mes(con, "Dez-26", 100000)

    def _status(self, oculto=False):
        flag = Path(self._tmp.name) / ("oculto" if oculto else "nao-existe")
        if oculto:
            flag.touch()
        saida = io.StringIO()
        with mock.patch.object(superficies, "OCULTO_FLAG", flag), contextlib.redirect_stdout(saida):
            main(["--db", str(self.arq), "status", "--json"])
        return json.loads(saida.getvalue())

    def test_registrar_guarda_a_contagem_e_zera_quando_decide(self):
        with db.sessao(self.arq) as con:
            sincronizar.registrar(con, date(2026, 12, 8), _resultado("2026-12-01", "2026-12-03"))
            self.assertEqual(sincronizar.pendentes(con), 2)
        self.assertEqual(self._status()["pendentes"], 2)
        with db.sessao(self.arq) as con:
            sincronizar.registrar(con, date(2026, 12, 9), _resultado())
            self.assertEqual(sincronizar.pendentes(con), 0)

    def test_aparece_mesmo_com_o_saldo_oculto(self):
        with db.sessao(self.arq) as con:
            sincronizar.registrar(con, date(2026, 12, 8), _resultado("2026-12-01"))
        st = self._status(oculto=True)
        self.assertEqual((st["estado"], st["pendentes"]), ("oculto", 1))
        self.assertNotIn("total_cents", st)

    def test_sem_sincronizacao_nao_ha_pendente(self):
        self.assertEqual(self._status()["pendentes"], 0)


class PainelComOutroBanco(unittest.TestCase):
    def test_servir_usa_o_banco_pedido(self):
        original = db.DB_PATH
        self.addCleanup(setattr, db, "DB_PATH", original)
        with mock.patch.object(server, "ThreadingHTTPServer") as srv:
            srv.return_value.serve_forever.side_effect = KeyboardInterrupt
            with contextlib.redirect_stdout(io.StringIO()):
                server.servir(porta=0, abrir=False, banco=Path("/tmp/outro.db"))
        self.assertEqual(db.DB_PATH, Path("/tmp/outro.db"))


if __name__ == "__main__":
    unittest.main()
