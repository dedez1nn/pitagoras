"""Reincidência de nomes: reconhecer o mesmo lugar e perguntar antes de repetir a categoria."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import cli, csv_import, db, print_import, reincidencia  # noqa: E402
from gastos.cli.importar import _importar_csv  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        sessao = db.sessao(Path(self.tmp.name) / "t.db")
        self.con = sessao.__enter__()
        self.addCleanup(sessao.__exit__, None, None, None)

    def lancar(self, nome, cat, dia=1, valor=1000):
        db.inserir_lancamento(self.con, date(2026, 10, dia), nome, cat, valor)
        self.con.commit()

    def procurar(self, nome):
        return reincidencia.Historico(self.con).procurar(nome)


class Procurar(Base):
    def test_ignora_colunas_de_cidade_caixa_e_acento(self):
        self.lancar("Bar do Zé", "lazer")
        self.assertEqual(self.procurar("BAR DO ZE        Cidade       Bra").categoria, "lazer")

    def test_palavra_solta_em_comum_nao_basta(self):
        self.lancar("Padaria Central Cidade Bra", "lazer")
        self.assertIsNone(self.procurar("Livraria    Cidade    Bra"))
        self.assertIsNone(self.procurar("Oficina Exemplo"))

    def test_nome_curto_so_vale_igual(self):
        self.lancar("Bar", "lazer")
        self.assertIsNone(self.procurar("Barbearia"))
        self.assertIsNotNone(self.procurar("bar"))

    def test_casamento_mais_especifico_ganha(self):
        self.lancar("Panificadora", "lazer", 1)
        self.lancar("Panificadora", "lazer", 2)
        self.lancar("Panificadora Escola", "educacao", 3)
        self.assertEqual(self.procurar("Panificadora Escola Cidade").categoria, "educacao")

    def test_categoria_mais_usada_e_empate_pela_mais_recente(self):
        self.lancar("Professor Silva", "lazer", 1)
        self.lancar("Professor Silva", "educacao", 2)
        a = self.procurar("Professor Silva")
        self.assertEqual((a.categoria, a.vezes, a.total), ("educacao", 1, 2))
        self.lancar("Professor Silva", "lazer", 3)
        self.assertEqual(self.procurar("Professor Silva").categoria, "lazer")

    def test_print_marca_so_as_saidas(self):
        self.lancar("Professor Silva", "educacao")
        itens = [{"data": "2026-11-01", "valor_cents": 1, "nome": "Professor Silva",
                  "entrada": e, "tipo": "Pix enviado"} for e in (False, True)]
        print_import.marcar_duplicados(self.con, itens)
        self.assertEqual(itens[0]["reincidencia"]["categoria"], "educacao")
        self.assertIsNone(itens[1]["reincidencia"])


class Confirmar(Base):
    def setUp(self):
        super().setUp()
        self.lancar("Professor Silva", "educacao")
        self.arq = Path(self.tmp.name) / "e.csv"
        self.arq.write_text(
            "Data Lançamento;Histórico;Descrição;Valor;Saldo\n"
            "05/11/2026;Pix enviado;Professor Silva;-24,00;0,00\n"
            "06/11/2026;Pix enviado;Professor Silva;-24,00;0,00\n", encoding="utf-8")

    def importar(self, *respostas, extra=(), terminal=True):
        args = cli.construir_parser().parse_args(["importar", str(self.arq), *extra])
        entrada = mock.patch("builtins.input", side_effect=list(respostas))
        tty = mock.patch("sys.stdin.isatty", return_value=terminal)
        with entrada as perguntas, tty, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            _importar_csv(args, self.con, self.arq)
        cats = [r[0] for r in self.con.execute(
            "SELECT categoria_id FROM lancamento WHERE origem = 'extrato'")]
        return perguntas.call_count, cats

    def test_sim_pergunta_uma_vez_por_nome(self):
        self.assertEqual(self.importar("s"), (1, ["educacao", "educacao"]))

    def test_nao_permite_trocar_a_categoria(self):
        self.assertEqual(self.importar("n", "inexistente", "Lazer"), (3, ["lazer", "lazer"]))

    def test_nao_sem_categoria_nao_lanca(self):
        self.assertEqual(self.importar("n", ""), (2, []))

    def test_cancelar_nao_grava_nada(self):
        self.assertEqual(self.importar(KeyboardInterrupt()), (1, []))

    def test_sem_perguntar_e_sem_terminal(self):
        self.assertEqual(self.importar(extra=["--sem-perguntar"]), (0, ["educacao", "educacao"]))
        self.con.execute("DELETE FROM lancamento WHERE origem = 'extrato'")
        self.con.commit()
        self.assertEqual(self.importar(terminal=False), (0, ["educacao", "educacao"]))


if __name__ == "__main__":
    unittest.main()
