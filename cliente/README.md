# Cliente nativo

A janela do Pitágoras sem navegador: Rust + [Slint](https://slint.dev),
renderizador por software, de 28 a 36 MB de RAM aberta. O porquê está em
[docs/decisoes.md](../docs/decisoes.md) (#15).

```sh
cargo build --release          # binário em target/release/pitagoras-cliente
./target/release/pitagoras-cliente
```

`scripts/instalar.sh` compila e copia o binário para `~/.local/bin` se houver
`cargo`, e daí em diante o menu e o clique na barra abrem o cliente.

| Variável | Efeito |
|---|---|
| `GASTOS_PORTA` | porta do servidor (padrão 8777); se ninguém responde, o cliente sobe `pitagoras painel --sem-navegador` |
| `GASTOS_BIN` | caminho do comando `pitagoras`, se não estiver em `~/.local/bin` |
| `SLINT_BACKEND=winit-femtovg` | renderizador acelerado por OpenGL, em vez do por software |

Atalhos: `A` lança um gasto, `Alt+←`/`Alt+→` trocam de mês, `F5` atualiza,
`Esc` fecha a caixa de lançar.

## Estrutura

- `ui/app.slint`: a tela inteira (tema claro e escuro, abas, gráfico).
- `src/main.rs`: rede, formatação de valores e o traçado do gráfico. Nenhuma
  regra de domínio: o que é gasto, estouro ou projeção vem pronto do servidor.
- `build.rs`: embute as fontes de `fontes/` quando existem (ver
  [fontes/LEIA.md](fontes/LEIA.md)).

## Conferir o visual sem abrir janela

```sh
pitagoras-cliente --captura tela.ppm [--escuro] [--aba 1] [--largura 1200] [--altura 1900]
```

Desenha num buffer com o mesmo renderizador e grava a imagem (PPM; `magick
tela.ppm tela.png` converte).
