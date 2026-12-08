"""Servidor do painel.

http.server da stdlib em vez de um framework: o painel tem meia dúzia de rotas,
não precisa de ASGI, e assim o pacote continua sem dependências — o que importa
porque este processo é iniciado a partir de um clique na waybar e precisa
responder na hora.

Escuta só em 127.0.0.1 por padrão. São dados financeiros; expor na rede é uma
escolha explícita, não o padrão.
"""

from __future__ import annotations

import base64
import json
import subprocess
import tempfile
import threading
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import ciclo as ciclo_mod
from . import csv_import, db, indicadores, juros, pluggy, print_import, relatorio, sincronizar
from .config import DIA_FECHAMENTO, DIA_VENCIMENTO, PORTA_PAINEL, WALLPAPERS_DIR, WALLPAPER_ESCOLHIDO
from .money import parse as parse_money
from .parser import mapa_categorias, parse_linha

RAIZ_UI = Path(__file__).parent / "ui"
HYPRPAPER = Path.home() / ".config/hypr/hyprpaper.conf"
EXT_IMAGEM = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
              ".webp": "image/webp", ".jxl": "image/jxl", ".bmp": "image/bmp"}


def _wallpaper_manual() -> Path | None:
    """Resolve o arquivo escolhido manualmente no painel, se houver e existir."""
    if not WALLPAPER_ESCOLHIDO.is_file():
        return None
    try:
        nome = WALLPAPER_ESCOLHIDO.read_text(errors="replace").strip()
    except OSError:
        return None
    if not nome:
        return None
    return _resolver_wallpaper(nome)


def _resolver_wallpaper(nome: str) -> Path | None:
    """Valida um nome de arquivo dentro de WALLPAPERS_DIR, sem escapar da pasta."""
    if not nome or "/" in nome or "\\" in nome:
        return None
    caminho = WALLPAPERS_DIR / nome
    try:
        if caminho.resolve().parent != WALLPAPERS_DIR.resolve():
            return None
    except OSError:
        return None
    if caminho.is_file() and caminho.suffix.lower() in EXT_IMAGEM:
        return caminho
    return None


def _wallpaper_hyprpaper() -> Path | None:
    """Lê o wallpaper ativo do hyprpaper.conf.

    O painel usa a mesma imagem de fundo do desktop, então os painéis de vidro
    ficam sobre o wallpaper de verdade em vez de um gradiente inventado — é o
    que faz o blur parecer contínuo com a waybar.
    """
    if not HYPRPAPER.is_file():
        return None
    try:
        linhas = HYPRPAPER.read_text(errors="replace").splitlines()
    except OSError:
        return None

    candidatos = []
    for linha in linhas:
        limpa = linha.split("#", 1)[0].strip()
        chave, sep, valor = limpa.partition("=")
        if sep and chave.strip() in ("path", "preload"):
            candidatos.append(valor.strip().split(",")[-1].strip())

    for bruto in reversed(candidatos):
        caminho = Path(bruto).expanduser()
        if caminho.is_file() and caminho.suffix.lower() in EXT_IMAGEM:
            return caminho
    return None


def _wallpaper() -> Path | None:
    """Wallpaper efetivo do painel: escolha manual, senão o do hyprpaper."""
    return _wallpaper_manual() or _wallpaper_hyprpaper()


def _estado(con, rotulo: str | None = None) -> dict:
    alvo = (ciclo_mod.normalizar_rotulo(rotulo) or rotulo) if rotulo else None
    c = db.obter_mes(con, alvo) if alvo else db.mes_atual(con)
    if c is None:
        return {"vazio": True, "meses": []}

    resumo = db.resumo_categorias(con, c["id"])
    tot = db.totais_mes(con, c["id"])
    fim = date.fromisoformat(c["fim"])
    inicio = date.fromisoformat(c["inicio"])
    hoje = date.today()

    ind = indicadores.todos(con)
    cdi = (ind["cdi"]["valor"] or 0.0) / 100.0
    ipca_valor = ind["ipca"]["valor"]
    ipca = (ipca_valor / 100.0) if ipca_valor is not None else None
    saldo_investido = db.saldo_investido(con)

    return {
        "vazio": False,
        "mes": {
            "rotulo": c["rotulo"], "inicio": c["inicio"], "fim": c["fim"],
            "recebimento_cents": c["recebimento_cents"],
            "dias": (fim - inicio).days + 1,
            "dia_corrido": max(0, min((fim - inicio).days + 1, (hoje - inicio).days + 1)),
            "restam": (fim - hoje).days,
            "proximo_rotulo": ciclo_mod.proximo_rotulo(c["rotulo"]),
        },
        "totais": tot,
        "categorias": resumo,
        "lancamentos": [dict(r) for r in db.listar_lancamentos(con, c["id"])],
        "serie": db.serie_diaria(con, c["id"]),
        "assinaturas": [dict(a) for a in db.listar_assinaturas(con)],
        "parcelamentos": db.listar_parcelamentos(con),
        "indicadores": ind,
        "investimento": {
            "saldo_cents": saldo_investido,
            "projecao": juros.projetar_investimento(saldo_investido / 100.0, cdi, ipca),
            "resgates": db.listar_resgates(con),
        },
        "meses": [r["rotulo"] for r in db.listar_meses(con)],
        "historico": db.historico_mensal(con),
        "wallpaper": _wallpaper() is not None,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "gastos"

    def log_message(self, *a):  # o painel não polui o terminal
        pass

    # ------------------------------------------------------------ util
    def _json(self, dados, status: int = 200) -> None:
        corpo = json.dumps(dados, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def _arquivo(self, nome: str) -> None:
        caminho = (RAIZ_UI / nome).resolve()
        if not caminho.is_file() or RAIZ_UI.resolve() not in caminho.parents:
            self.send_error(404)
            return
        tipo = {".html": "text/html", ".css": "text/css",
                ".js": "text/javascript"}.get(caminho.suffix, "application/octet-stream")
        corpo = caminho.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{tipo}; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _corpo_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    # -------------------------------------------------------------- GET
    def do_GET(self) -> None:
        u = urlparse(self.path)
        q = parse_qs(u.query)

        if u.path in ("/", "/index.html"):
            return self._arquivo("index.html")

        if u.path == "/api/estado":
            with db.sessao() as con:
                return self._json(_estado(con, (q.get("mes") or [None])[0]))

        if u.path == "/api/wallpaper":
            arquivo = (q.get("arquivo") or [None])[0]
            wp = _resolver_wallpaper(arquivo) if arquivo else _wallpaper()
            if wp is None:
                self.send_error(404)
                return
            try:
                corpo = wp.read_bytes()
            except OSError:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", EXT_IMAGEM[wp.suffix.lower()])
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            self.wfile.write(corpo)
            return

        if u.path == "/api/wallpapers":
            try:
                itens = sorted(
                    p.name for p in WALLPAPERS_DIR.iterdir()
                    if p.is_file() and p.suffix.lower() in EXT_IMAGEM
                )
            except OSError:
                itens = []
            manual = WALLPAPER_ESCOLHIDO.read_text(errors="replace").strip() \
                if WALLPAPER_ESCOLHIDO.is_file() else ""
            return self._json({"itens": itens, "escolhido": manual or None})

        if u.path == "/api/relatorio":
            with db.sessao() as con:
                return self._json(relatorio.gerar(con))

        if u.path == "/api/indicadores":
            with db.sessao() as con:
                return self._json(indicadores.todos(con, forcar="atualizar" in q))

        self.send_error(404)

    # ------------------------------------------------------------- POST
    def do_POST(self) -> None:
        u = urlparse(self.path)
        dados = self._corpo_json()

        if u.path == "/api/lancamento":
            with db.sessao() as con:
                cats = db.listar_categorias(con)
                if dados.get("linha"):
                    l = parse_linha(
                        dados["linha"], mapa_categorias(cats),
                        sugerir=lambda n: db.sugerir_categoria(con, n),
                    )
                    if not l.completo:
                        falta = ("valor" if l.valor_cents is None else
                                 "nome" if not l.nome else "categoria")
                        return self._json({"ok": False, "erro": f"faltou informar: {falta}"}, 400)
                    nome, valor, cat = l.nome, l.valor_cents, l.categoria_id
                    quando, iof, meio = l.data, l.iof_cents, l.meio
                    if not l.data_explicita and dados.get("mes"):
                        alvo = db.obter_mes(con, dados["mes"])
                        if alvo:
                            # Encaixa no período do meio: conta e cartão
                            # contam o mesmo mês em intervalos diferentes.
                            if meio == "cartao":
                                inicio, fim = date.fromisoformat(alvo["inicio"]), date.fromisoformat(alvo["fim"])
                            else:
                                inicio, fim = db.intervalo_conta(con, alvo)
                            quando = min(max(quando, inicio), fim)
                else:
                    try:
                        nome = str(dados["nome"]).strip()
                        valor = parse_money(dados["valor"])
                        cat = str(dados["categoria"])
                        iof = parse_money(dados.get("iof") or 0)
                        quando = (date.fromisoformat(dados["data"])
                                  if dados.get("data") else date.today())
                        meio = "cartao" if str(dados.get("meio") or "") in ("cartao", "cartão") else "conta"
                    except (KeyError, ValueError) as e:
                        return self._json({"ok": False, "erro": f"campo inválido: {e}"}, 400)

                if not any(c["id"] == cat for c in cats):
                    return self._json({"ok": False, "erro": f"categoria desconhecida: {cat}"}, 400)

                novo = db.inserir_lancamento(con, quando, nome, cat, valor, iof, meio=meio)
                m = db.mes_do_lancamento(con, novo)
                return self._json({"ok": True, "id": novo, "estado": _estado(con, m["rotulo"] if m else None)})

        # ---- importar extrato/fatura (.csv ou .pdf): primeiro lê sem gravar, o
        # painel mostra uma caixa para escolher a categoria de cada gasto, e só
        # então o /aplicar grava.
        if u.path in ("/api/extrato/ler", "/api/extrato/aplicar"):
            try:
                bruto = base64.b64decode(dados.get("dados") or "", validate=False)
            except (ValueError, TypeError):
                bruto = b""
            sufixo = Path(str(dados.get("nome") or "")).suffix.lower()
            if not bruto or sufixo not in {".csv", ".pdf"}:
                return self._json({"ok": False, "erro": "escolha um extrato .csv ou .pdf"}, 400)
            aplicar = u.path.endswith("/aplicar")
            cats = {str(k): str(v) for k, v in (dados.get("categorias") or {}).items() if v}
            pular = {str(c) for c in (dados.get("ignorar") or [])}
            with tempfile.TemporaryDirectory(prefix="pitagoras-extrato-") as tmp:
                arq = Path(tmp) / f"extrato{sufixo}"
                arq.write_bytes(bruto)
                with db.sessao() as con:
                    validas = {c["id"] for c in db.listar_categorias(con)}
                    if any(v not in validas for v in cats.values()):
                        return self._json({"ok": False, "erro": "categoria desconhecida"}, 400)
                    try:
                        rel = csv_import.importar(con, arq, categorias=cats, ignorar=pular)
                    except csv_import.FormatoDesconhecido as e:
                        return self._json({"ok": False, "erro": str(e)}, 400)
                    except (subprocess.SubprocessError, OSError):
                        return self._json({"ok": False, "erro": "não consegui ler esse arquivo"}, 422)
                    if not aplicar:
                        con.rollback()   # só leitura: nada fica gravado
                        return self._json({"ok": True, "relatorio": vars(rel)})
                    return self._json({"ok": True, "relatorio": vars(rel),
                                       "estado": _estado(con, dados.get("mes") or None)})

        # ---- sincronizar com o Meu Pluggy: mesma caixa de revisão do extrato.
        # /ler mostra o que entraria (nada fica gravado); /aplicar grava com as
        # categorias escolhidas. Os dois leem a Pluggy de novo.
        if u.path in ("/api/pluggy/ler", "/api/pluggy/aplicar"):
            aplicar = u.path.endswith("/aplicar")
            cats = {str(k): str(v) for k, v in (dados.get("categorias") or {}).items() if v}
            pular = {str(c) for c in (dados.get("ignorar") or [])}
            with db.sessao() as con:
                validas = {c["id"] for c in db.listar_categorias(con)}
                if any(v not in validas for v in cats.values()):
                    return self._json({"ok": False, "erro": "categoria desconhecida"}, 400)
                try:
                    res, avisos = sincronizar.executar(con, categorias=cats, ignorar=pular)
                except pluggy.PluggyErro as e:
                    con.rollback()
                    return self._json({"ok": False, "erro": str(e)}, 502)
                rel = {**sincronizar.relatorio_unico(res), "avisos": avisos}
                if not aplicar:
                    con.rollback()
                    return self._json({"ok": True, "relatorio": rel})
                sincronizar.registrar(con, date.fromisoformat(rel["ate"]), res)
                return self._json({"ok": True, "relatorio": rel,
                                   "estado": _estado(con, dados.get("mes") or None)})

        # ---- importar prints do extrato (OCR). Nada grava até o /confirmar.
        if u.path == "/api/print/ler":
            try:
                bruto = base64.b64decode(dados.get("imagem") or "", validate=False)
            except (ValueError, TypeError):
                bruto = b""
            if not bruto:
                return self._json({"ok": False, "erro": "imagem vazia"}, 400)
            sufixo = Path(str(dados.get("nome") or "")).suffix.lower()
            if sufixo not in {".png", ".jpg", ".jpeg", ".webp"}:
                sufixo = ".png"
            try:
                itens = print_import.parse_texto(print_import.ler_imagem(bruto, sufixo))
            except print_import.OcrIndisponivel as e:
                return self._json({"ok": False, "erro": str(e)}, 503)
            except (subprocess.SubprocessError, OSError):
                return self._json({"ok": False, "erro": "não consegui ler essa imagem"}, 422)
            return self._json({"ok": True, "itens": itens})

        if u.path == "/api/print/mesclar":
            listas = dados.get("listas")
            if not isinstance(listas, list):
                return self._json({"ok": False, "erro": "faltou a lista de prints"}, 400)
            with db.sessao() as con:
                itens = print_import.marcar_duplicados(con, print_import.mesclar(listas))
            return self._json({"ok": True, "itens": itens})

        if u.path == "/api/print/confirmar":
            linhas = dados.get("itens")
            if not isinstance(linhas, list) or not linhas:
                return self._json({"ok": False, "erro": "nenhum gasto para lançar"}, 400)
            with db.sessao() as con:
                validas = {c["id"] for c in db.listar_categorias(con)}
                prontos = []
                for n, it in enumerate(linhas, 1):
                    try:
                        quando = date.fromisoformat(str(it["data"]))
                        nome = str(it["nome"]).strip()
                        valor = int(it["valor_cents"])
                        cat = str(it["categoria"])
                    except (KeyError, ValueError, TypeError):
                        return self._json({"ok": False, "erro": f"linha {n}: data, nome ou valor inválido"}, 400)
                    if not nome or valor <= 0:
                        return self._json({"ok": False, "erro": f"linha {n}: nome e valor são obrigatórios"}, 400)
                    if cat not in validas:
                        return self._json({"ok": False, "erro": f"linha {n}: escolha a categoria"}, 400)
                    prontos.append({"data": quando.isoformat(), "nome": nome,
                                    "categoria": cat, "valor_cents": valor})
                # Mesma data e valor já no banco: pergunta antes de lançar.
                conflitos = print_import.achar_conflitos(con, prontos)
                resolucao = dados.get("resolucao")
                if conflitos and resolucao not in ("substituir", "duplicar"):
                    return self._json({"ok": False, "conflitos": [
                        {"indice": n, "data": prontos[n]["data"], "valor_cents": prontos[n]["valor_cents"],
                         "nome": prontos[n]["nome"], "existente": c["nome"]}
                        for n, c in conflitos.items()]}, 409)
                substituidos = 0
                for n, it in enumerate(prontos):
                    if n in conflitos and resolucao == "substituir":
                        db.atualizar_lancamento(con, conflitos[n]["id"], it["nome"],
                                                it["categoria"], it["valor_cents"])
                        substituidos += 1
                    else:
                        db.inserir_lancamento(con, date.fromisoformat(it["data"]), it["nome"],
                                              it["categoria"], it["valor_cents"], origem="print")
                return self._json({"ok": True, "n": len(prontos), "substituidos": substituidos,
                                   "estado": _estado(con, dados.get("mes") or None)})

        if u.path == "/api/mes":
            with db.sessao() as con:
                bruto = str(dados.get("rotulo") or "").strip()
                if not bruto:
                    return self._json({"ok": False, "erro": "informe o rótulo, ex: Set-26"}, 400)
                rotulo = ciclo_mod.normalizar_rotulo(bruto)
                if rotulo is None:
                    return self._json({"ok": False, "erro": f"não reconheci o mês {bruto!r}"}, 400)
                if db.obter_mes(con, rotulo):
                    return self._json({"ok": False, "erro": f"mês {rotulo} já existe"}, 400)

                if dados.get("recebimento"):
                    try:
                        rec = parse_money(dados["recebimento"])
                    except ValueError as e:
                        return self._json({"ok": False, "erro": str(e)}, 400)
                else:
                    ult = con.execute(
                        "SELECT recebimento_cents FROM ciclo ORDER BY fim DESC LIMIT 1"
                    ).fetchone()
                    rec = ult["recebimento_cents"] if ult else 0

                try:
                    mid = db.criar_mes(con, rotulo, rec)
                except ValueError as e:
                    return self._json({"ok": False, "erro": str(e)}, 400)
                if dados.get("recebimento"):   # digitado: a sincronização não recalcula
                    con.execute("UPDATE ciclo SET recebimento_manual = 1 WHERE id = ?", (mid,))

                c = db.obter_mes(con, rotulo)
                inicio = date.fromisoformat(c["inicio"])
                db.lancar_assinaturas(con, mid, inicio)
                db.lancar_parcelamentos(con, mid, inicio)
                return self._json({"ok": True, "estado": _estado(con, rotulo)})

        if u.path == "/api/parcela":
            with db.sessao() as con:
                try:
                    vista = parse_money(dados["valor"]) / 100.0
                    opcoes = [{
                        "nome": o.get("nome") or f"opção {i}",
                        "n_meses": int(o["n"]),
                        "pmt": parse_money(o["pmt"]) / 100.0,
                    } for i, o in enumerate(dados["opcoes"], start=1)]
                except (KeyError, ValueError, TypeError) as e:
                    return self._json({"ok": False, "erro": f"entrada inválida: {e}"}, 400)

                cdi = (float(str(dados["cdi"]).replace(",", ".")) / 100.0
                       if dados.get("cdi") else indicadores.cdi_anual(con))
                if not cdi:
                    return self._json({"ok": False, "erro": "CDI indisponível"}, 400)

                res, melhor = juros.comparar(vista, opcoes, cdi, DIA_FECHAMENTO, DIA_VENCIMENTO)
                return self._json({
                    "ok": True, "cdi": cdi,
                    "cenarios": [vars(r) for r in res], "melhor": vars(melhor),
                })

        if u.path == "/api/resgate":
            with db.sessao() as con:
                try:
                    valor = parse_money(dados["valor"])
                except (KeyError, ValueError) as e:
                    return self._json({"ok": False, "erro": f"valor inválido: {e}"}, 400)

                nome = str(dados.get("nome") or "").strip() or None
                lanc_id = dados.get("lancamento_id")
                if lanc_id is not None:
                    try:
                        lanc_id = int(lanc_id)
                    except ValueError:
                        return self._json({"ok": False, "erro": "lancamento_id inválido"}, 400)
                    if not con.execute("SELECT 1 FROM lancamento WHERE id=?", (lanc_id,)).fetchone():
                        return self._json({"ok": False, "erro": "lançamento não encontrado"}, 404)

                novo = db.registrar_resgate(con, valor, nome, lanc_id)
                return self._json({"ok": True, "id": novo, "estado": _estado(con)})

        if u.path == "/api/wallpaper":
            arquivo = str(dados.get("arquivo") or "").strip()
            if not arquivo:
                WALLPAPER_ESCOLHIDO.unlink(missing_ok=True)
                return self._json({"ok": True, "escolhido": None})
            if _resolver_wallpaper(arquivo) is None:
                return self._json({"ok": False, "erro": "imagem não encontrada"}, 404)
            WALLPAPER_ESCOLHIDO.parent.mkdir(parents=True, exist_ok=True)
            WALLPAPER_ESCOLHIDO.write_text(arquivo)
            return self._json({"ok": True, "escolhido": arquivo})

        self.send_error(404)

    # -------------------------------------------------------------- PUT
    def do_PUT(self) -> None:
        u = urlparse(self.path)
        if u.path.startswith("/api/lancamento/"):
            try:
                lid = int(u.path.rsplit("/", 1)[1])
            except ValueError:
                return self._json({"ok": False, "erro": "id inválido"}, 400)
            dados = self._corpo_json()
            with db.sessao() as con:
                cats = db.listar_categorias(con)
                try:
                    nome = str(dados["nome"]).strip()
                    valor = parse_money(dados["valor"])
                    cat = str(dados["categoria"])
                    quando = date.fromisoformat(str(dados["data"])) if dados.get("data") else None
                except (KeyError, ValueError) as e:
                    return self._json({"ok": False, "erro": f"campo inválido: {e}"}, 400)
                # Ano digitado pela metade (0026) criaria um mês sem sentido.
                if quando and not 2000 <= quando.year <= date.today().year + 5:
                    return self._json({"ok": False, "erro": "data fora do intervalo, confira o ano"}, 400)
                if not nome:
                    return self._json({"ok": False, "erro": "informe o nome"}, 400)
                if not any(c["id"] == cat for c in cats):
                    return self._json({"ok": False, "erro": f"categoria desconhecida: {cat}"}, 400)
                if not db.atualizar_lancamento(con, lid, nome, cat, valor, quando):
                    return self._json({"ok": False, "erro": "não encontrado"}, 404)
                return self._json({"ok": True, "mes": db.mes_do_lancamento(con, lid)["rotulo"]})

        self.send_error(404)

    # ----------------------------------------------------------- DELETE
    def do_DELETE(self) -> None:
        u = urlparse(self.path)
        if u.path.startswith("/api/lancamento/"):
            try:
                lid = int(u.path.rsplit("/", 1)[1])
            except ValueError:
                return self._json({"ok": False, "erro": "id inválido"}, 400)
            with db.sessao() as con:
                if not db.remover_lancamento(con, lid):
                    return self._json({"ok": False, "erro": "não encontrado"}, 404)
                return self._json({"ok": True, "estado": _estado(con)})

        if u.path.startswith("/api/mes/"):
            bruto = unquote(u.path[len("/api/mes/"):])
            rotulo = ciclo_mod.normalizar_rotulo(bruto) or bruto
            with db.sessao() as con:
                c = db.obter_mes(con, rotulo)
                if c is None:
                    return self._json({"ok": False, "erro": "não encontrado"}, 404)
                try:
                    db.remover_mes(con, c["id"])
                except ValueError as e:
                    return self._json({"ok": False, "erro": str(e)}, 400)
                return self._json({"ok": True, "estado": _estado(con)})

        self.send_error(404)


def servir(porta: int = PORTA_PAINEL, host: str = "127.0.0.1", abrir: bool = True) -> None:
    httpd = ThreadingHTTPServer((host, porta), Handler)
    url = f"http://{host}:{porta}"
    print(f"painel em {url}  (ctrl-c para parar)")
    if abrir:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nencerrado")
    finally:
        httpd.server_close()
