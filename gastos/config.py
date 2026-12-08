"""Caminhos e configuração padrão.

Segue a XDG Base Directory spec: o banco vive em ~/.local/share/gastos/,
o cache de indicadores junto dele, e nada é escrito dentro do repositório.
"""

from __future__ import annotations

import os
from pathlib import Path


def _xdg(var: str, padrao: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / padrao)


DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / "gastos"
DB_PATH = Path(os.environ.get("GASTOS_DB") or DATA_DIR / "gastos.db")

# Configuração do usuário (fora do repositório). Hoje só os itens da Pluggy:
# as credenciais ficam em variáveis de ambiente, nunca em arquivo do projeto.
CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config") / "gastos"
PLUGGY_CONFIG = Path(os.environ.get("GASTOS_PLUGGY") or CONFIG_DIR / "pluggy.json")
# Credenciais da Pluggy também podem vir de um .env: o da raiz do projeto
# (ignorado pelo git) ou o de CONFIG_DIR. Variável já exportada no shell vence.
ENV_ARQUIVOS = [Path(__file__).resolve().parent.parent / ".env", CONFIG_DIR / ".env"]

# Existência do arquivo = saldo oculto na waybar. Um flag simples em vez de
# uma coluna no banco porque é estado de UI da barra, não dado financeiro.
OCULTO_FLAG = DATA_DIR / "oculto"

# Pasta de onde o painel deixa escolher o wallpaper manualmente. Por padrão
# é a mesma pasta que o hyprpaper já usa; dá para apontar para outro lugar
# via env var sem mexer em código.
WALLPAPERS_DIR = Path(os.environ.get("GASTOS_WALLPAPERS") or Path.home() / "Imagens" / "wallpapers")

# Nome do arquivo escolhido manualmente no painel, se houver. Arquivo vazio
# ou ausente = usa o wallpaper ativo do hyprpaper (comportamento automático).
WALLPAPER_ESCOLHIDO = DATA_DIR / "wallpaper_escolhido"

# Mês da fatura: fecha dia 18, vence dia 25 (mesmos valores de t.py).
DIA_FECHAMENTO = 18
DIA_VENCIMENTO = 25

# IOF sobre compras internacionais, usado para estimar o imposto das assinaturas.
IOF_INTERNACIONAL = 0.0638

# Porta do painel. Fixa para a windowrule do Hyprland casar sempre.
PORTA_PAINEL = 8777

MESES_ABREV = [
    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
]


def garantir_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
