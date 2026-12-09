//! Aba Relatório: `/api/relatorio` (gastos/relatorio.py) desenhado.
//! O último relatório fica na tela enquanto o novo é gerado.

use super::*;

thread_local! {
    static CARREGOU: RefCell<bool> = const { RefCell::new(false) };
}

fn seta(direcao: &str) -> &'static str {
    match direcao {
        "melhorou" => "▲ melhorou",
        "piorou" => "▼ piorou",
        "estavel" => "= estável",
        "novo" => "+ novo",
        "mais" => "↑ mais",
        "menos" => "↓ menos",
        _ => "",
    }
}

/// Linha de tendência em 150 × 30.
fn spark(serie: &[f64]) -> String {
    let n = serie.len();
    if n < 2 {
        return String::new();
    }
    let max = serie.iter().cloned().fold(1.0, f64::max);
    let min = serie.iter().cloned().fold(0.0, f64::min);
    let faixa = (max - min).max(1.0);
    serie
        .iter()
        .enumerate()
        .map(|(k, x)| {
            let px = k as f64 / (n - 1) as f64 * 150.0;
            let py = 28.0 - (x - min) / faixa * 26.0;
            format!("{}{px:.1} {py:.1}", if k == 0 { "M" } else { "L" })
        })
        .collect()
}

fn lugares(v: &Value, campo: &str) -> ModelRc<Lugar> {
    modelo(
        v.as_array()
            .into_iter()
            .flatten()
            .map(|x| Lugar { nome: s(&x["nome"]).into(), valor: rs(i(&x[campo])).into() })
            .collect(),
    )
}

fn preencher(app: &App, r: &Value) {
    let g = app.global::<Relatorio>();
    let rotulos = |v: &Value| -> Vec<String> {
        v.as_array().into_iter().flatten().filter_map(|x| x.as_str().map(str::to_string)).collect()
    };
    let (recente, anterior) = (rotulos(&r["recente"]), rotulos(&r["anterior"]));
    if anterior.is_empty() {
        g.set_situacao("pouco".into());
        return;
    }
    g.set_evolucao(recente.join(", ").into());
    g.set_contra(anterior.join(", ").into());

    let valor = |formato: &str, x: &Value| if formato == "pct" { pct(f(x)) } else { rs(i(x)) };
    g.set_indicadores(modelo(
        r["indicadores"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|k| {
                let formato = s(&k["formato"]);
                let direcao = s(&k["direcao"]);
                let mut texto = seta(direcao).to_string();
                if let (Some(var), false) = (k["variacao_pct"].as_f64(), direcao == "estavel") {
                    texto.push_str(&format!(" {}", pct(var.abs())));
                }
                let serie: Vec<f64> = k["serie"].as_array().into_iter().flatten().map(|x| x.as_f64().unwrap_or(0.0)).collect();
                IndRel {
                    nome: s(&k["nome"]).to_uppercase().into(),
                    valor: valor(formato, &k["recente"]).into(),
                    antes: valor(formato, &k["anterior"]).into(),
                    direcao: texto.into(),
                    tipo: match direcao {
                        "melhorou" => "bom",
                        "piorou" => "ruim",
                        _ => "neutro",
                    }
                    .into(),
                    spark: spark(&serie).into(),
                }
            })
            .collect(),
    ));

    let serie = r["serie"].as_array().cloned().unwrap_or_default();
    let max = serie
        .iter()
        .map(|m| (i(&m["consumo_cents"]) + i(&m["investido_cents"])).max(i(&m["recebimento_cents"])))
        .max()
        .unwrap_or(1)
        .max(1) as f32;
    g.set_meses(modelo(
        serie
            .iter()
            .map(|m| {
                let rotulo = s(&m["rotulo"]).to_string();
                BarraMes {
                    consumo: i(&m["consumo_cents"]).max(0) as f32 / max,
                    investido: i(&m["investido_cents"]).max(0) as f32 / max,
                    receb: i(&m["recebimento_cents"]).max(0) as f32 / max,
                    parcial: m["parcial"].as_bool().unwrap_or(false),
                    grupo: if recente.contains(&rotulo) { 0 } else if anterior.contains(&rotulo) { 1 } else { 2 },
                    rotulo: rotulo.into(),
                }
            })
            .collect(),
    ));
    g.set_extremos(format!("melhor {} · pior {}", s(&r["melhor_mes"]), s(&r["pior_mes"])).into());

    g.set_destaques(modelo(
        r["destaques"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|d| Destaque { tipo: s(&d["tipo"]).into(), texto: s(&d["texto"]).into() })
            .collect(),
    ));
    let grupos = r["grupos"].as_array().cloned().unwrap_or_default();
    let max_d = grupos.iter().map(|x| i(&x["delta_cents"]).abs()).max().unwrap_or(1).max(1) as f32;
    g.set_grupos(modelo(
        grupos
            .iter()
            .map(|x| {
                let delta = i(&x["delta_cents"]);
                let neutro = x["essencial"].as_bool().unwrap_or(false) || s(&x["direcao"]) == "estavel";
                GrupoRel {
                    nome: s(&x["grupo"]).into(),
                    antes: rs(i(&x["anterior_cents"])).into(),
                    agora: rs(i(&x["recente_cents"])).into(),
                    delta: delta.abs() as f32 / max_d,
                    tipo: if neutro { "neutro" } else if delta < 0 { "bom" } else { "ruim" }.into(),
                }
            })
            .collect(),
    ));
    let lug = &r["lugares"];
    g.set_novos(lugares(&lug["novos"], "recente_cents"));
    g.set_subiram(lugares(&lug["subiram"], "recente_cents"));
    g.set_sumiram(lugares(&lug["sumiram"], "anterior_cents"));
    g.set_cairam(lugares(&lug["cairam"], "recente_cents"));
    g.set_situacao("ok".into());
}

/// Ao abrir a aba: mostra o último e busca um novo.
pub fn abrir(app: &App) {
    if !CARREGOU.with(|c| *c.borrow()) {
        app.global::<Relatorio>().set_situacao("carregando".into());
    }
    let fraca = app.as_weak();
    std::thread::spawn(move || {
        let r = enviar_com("GET", "/api/relatorio", Value::Null, Duration::from_secs(60));
        let _ = fraca.upgrade_in_event_loop(move |app| match r {
            Ok(v) => {
                CARREGOU.with(|c| *c.borrow_mut() = true);
                preencher(&app, &v);
            }
            Err(e) => {
                if CARREGOU.with(|c| *c.borrow()) {
                    avisar(&app, &format!("Relatório não atualizou: {e}"));
                } else {
                    app.global::<Relatorio>().set_situacao("erro".into());
                }
            }
        });
    });
}

/// Para conferir a tela sem rede (`--captura`).
pub fn preencher_de(app: &App, v: &Value) {
    preencher(app, v);
}
