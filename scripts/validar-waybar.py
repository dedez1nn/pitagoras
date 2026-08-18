#!/usr/bin/env python3
"""Confere que os arquivos de config da waybar continuam parseáveis.

A waybar aceita JSONC (comentários e vírgula final), que o json da stdlib
recusa. Este validador remove os dois antes de parsear — serve de rede de
segurança depois de o instalador editar os arquivos.
"""
import json
import re
import sys
from pathlib import Path


def limpar(texto: str) -> str:
    texto = re.sub(r'"(?:[^"\\]|\\.)*"|//[^\n]*|/\*.*?\*/',
                   lambda m: m.group(0) if m.group(0).startswith('"') else "",
                   texto, flags=re.S)
    return re.sub(r",(\s*[}\]])", r"\1", texto)


def main() -> int:
    base = Path.home() / ".config/waybar"
    falhas = 0
    # Só os arquivos que o instalador altera. Os outros fragmentos do tema
    # (ModulesWorkspaces, por exemplo) trazem vários objetos concatenados como
    # catálogo de estilos e não são JSON válido nem antes de mexermos neles —
    # incluí-los aqui só geraria alarme falso.
    alvos = ["config", "UserModules"]
    if "--todos" in sys.argv:
        alvos += ["Modules", "ModulesCustom", "ModulesWorkspaces", "ModulesGroups"]
    for nome in alvos:
        alvo = base / nome
        if not alvo.exists():
            continue
        texto = limpar(alvo.read_text(encoding="utf-8"))
        # Alguns arquivos são objetos completos e outros são fragmentos de
        # pares chave-valor que a waybar embrulha no include. Aceita os dois.
        for tentativa in (texto, "{" + texto + "}"):
            try:
                json.loads(tentativa)
                print(f"  ok    {nome}")
                break
            except json.JSONDecodeError as e:
                erro = e
        else:
            print(f"  FALHA {nome}: {erro}")
            falhas += 1
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
