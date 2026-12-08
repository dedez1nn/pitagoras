#!/usr/bin/env bash
# Integração opcional: sincronização diária com o Meu Pluggy por timer
# systemd --user. Precisa das credenciais no .env da raiz do repositório (ou em
# ~/.config/gastos/.env) e dos itens em ~/.config/gastos/pluggy.json.
# O timer não faz nada antes da primeira sincronização feita à mão
# (`pitagoras sincronizar`), em que as categorias dos nomes novos são decididas.
# Idempotente. Para desfazer:
#   systemctl --user disable --now pitagoras-sincronizar.timer
#   rm ~/.config/systemd/user/pitagoras-sincronizar.{service,timer}
set -euo pipefail
AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNITS="$HOME/.config/systemd/user"

mkdir -p "$UNITS"
install -m 644 "$AQUI/pitagoras-sincronizar.service" "$UNITS/pitagoras-sincronizar.service"
install -m 644 "$AQUI/pitagoras-sincronizar.timer" "$UNITS/pitagoras-sincronizar.timer"
systemctl --user daemon-reload
systemctl --user enable --now pitagoras-sincronizar.timer
echo "timer instalado: pitagoras-sincronizar (todo dia às 9h; log: journalctl --user -u pitagoras-sincronizar)"
