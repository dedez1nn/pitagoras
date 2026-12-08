# Fontes do design

O cliente usa três famílias do Google Fonts (licença SIL OFL):

| Arquivo esperado aqui | Uso |
|---|---|
| `Marcellus-Regular.ttf` | títulos, mês, nome do app |
| `GildaDisplay-Regular.ttf` | valores em reais |
| `Jost-*.ttf` (Regular e Medium, ou a variável `Jost[wght].ttf`) | texto corrido |

Basta colocar os `.ttf` nesta pasta e recompilar (`cargo build --release`):
o `build.rs` encontra os arquivos pelo começo do nome e os embute no binário.
Sem eles, a interface cai para Droid Serif e Adwaita Sans do sistema.

Os `.ttf` não são versionados (ver `.gitignore`).
