# Fontes do design

Três famílias do Google Fonts, sob a licença SIL Open Font License 1.1 (cada
uma com o seu `*-OFL.txt` aqui ao lado), baixadas do repositório oficial
`github.com/google/fonts`:

| Arquivo | Uso |
|---|---|
| `Marcellus-Regular.ttf` | títulos, mês, nome do app |
| `GildaDisplay-Regular.ttf` | valores em reais |
| `Jost[wght].ttf` (variável) | texto corrido |

O `build.rs` encontra os arquivos pelo começo do nome e os embute no binário.
Sem eles, a interface cai para Droid Serif e Adwaita Sans do sistema.
