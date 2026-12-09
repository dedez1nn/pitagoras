# Cliente nativo

A janela do Pitágoras sem navegador: Rust + [Slint](https://slint.dev),
renderizador por software, de 28 a 36 MB de RAM aberta. O porquê está em
[docs/decisoes.md](../docs/decisoes.md) (#15).

```sh
cargo build --release          # binário em target/release/pitagoras-cliente
./target/release/pitagoras-cliente
```

`scripts/instalar.sh` compila e copia o binário para `~/.local/bin` se houver
`cargo`, e daí em diante o menu, o clique na barra e `pitagoras painel` abrem
o cliente. O painel web continua servido pelo servidor (`GASTOS_WEB=1` no
`gastos-painel.sh` abre ele), mas não é mais preciso para nada.

Tudo o que o painel web fazia está aqui: as abas Mês, Lançamentos (clique numa
linha para editar ou apagar), Assinaturas, Investir (indicadores, parcelar ou
pagar à vista, aporte, resgate) e Relatório; Importar prints, extrato e bancos,
com a mesma caixa de revisão; Novo mês com rótulo e recebimento. Ficou de fora
só o papel de parede, que era o fundo da página web e não tem papel na tela
Ágora.

Para escolher arquivos (prints e extrato) o cliente usa o `zenity`, que abre o
seletor do desktop. A última pasta usada fica em
`~/.local/share/gastos/cliente-pasta`.

| Variável | Efeito |
|---|---|
| `GASTOS_PORTA` | porta do servidor (padrão 8777); se ninguém responde, o cliente sobe `pitagoras painel --sem-navegador` |
| `GASTOS_BIN` | caminho do comando `pitagoras`, se não estiver em `~/.local/bin` |
| `SLINT_BACKEND=winit-femtovg` | renderizador acelerado por OpenGL, em vez do por software |

Atalhos: `A` lança um gasto, `Alt+←`/`Alt+→` trocam de mês, `F5` atualiza,
`Esc` fecha a caixa aberta.

## Estrutura

- `ui/comum.slint`: tema (claro e escuro), ícones e os componentes
  compartilhados (campo, seletor, marcador, botões, cartão, caixa).
- `ui/app.slint`: a janela, o topo, as abas Mês, Lançamentos e Assinaturas.
- `ui/investir.slint`, `ui/relatorio.slint`: as abas de mesmo nome.
- `ui/importar.slint`: a caixa de revisão de prints, extrato e bancos.
- `ui/caixas.slint`: editar lançamento e novo mês.
- `src/main.rs`: rede, formatação de valores e o traçado do gráfico;
  `src/importar.rs`, `src/investir.rs`, `src/relatorio.rs`, `src/caixas.rs`
  ligam cada tela ao servidor. Nenhuma regra de domínio: o que é gasto,
  estouro, projeção, categoria sugerida ou duplicado vem pronto do servidor.
- `build.rs`: embute as fontes de `fontes/` quando existem (ver
  [fontes/LEIA.md](fontes/LEIA.md)).

## Conferir o visual sem abrir janela

```sh
pitagoras-cliente --captura tela.ppm [--escuro] [--aba 1] [--largura 1200] [--altura 1900]
pitagoras-cliente --captura tela.ppm --caixa edicao|novomes|prints|extrato:arquivo.csv
```

`--caixa extrato:` só lê o arquivo (a mesma rota da revisão), não grava nada;
`--caixa prints` usa linhas de exemplo, sem OCR.

Desenha num buffer com o mesmo renderizador e grava a imagem (PPM; `magick
tela.ppm tela.png` converte).
