//! Aba Investir: indicadores, simulador de parcelamento, aporte e resgate.
//! O cálculo é do servidor (`/api/parcela`, `/api/resgate`); aqui só se
//! formata e se manda o que foi digitado.

use super::*;

thread_local! {
    /// Ids dos lançamentos oferecidos para associar ao resgate; a opção 0 da
    /// lista é "sem associar".
    static LANC_IDS: RefCell<Vec<i64>> = const { RefCell::new(Vec::new()) };
}

fn global(app: &App) -> Investimento<'_> {
    app.global::<Investimento>()
}

/// Preenche a aba com o estado que acabou de chegar.
pub fn preencher(app: &App, v: &Value) {
    let g = global(app);
    let ind = &v["indicadores"];
    let mut origens: Vec<String> = Vec::new();
    let indicadores: Vec<Indicador> = ["cdi", "selic", "ipca"]
        .iter()
        .map(|k| {
            let x = &ind[*k];
            let origem = s(&x["origem"]);
            if !origem.is_empty() && !origens.iter().any(|o| o == origem) {
                origens.push(origem.to_string());
            }
            Indicador {
                nome: k.to_uppercase().into(),
                valor: x["valor"].as_f64().map(|p| pct_casas(p, 2)).unwrap_or("—".into()).into(),
                detalhe: if *k == "ipca" { "ao mês" } else { "ao ano" }.into(),
            }
        })
        .collect();
    g.set_indicadores(modelo(indicadores));
    let mut fonte = "Séries SGS 4389, 432 e 433, em cache local por 12h.".to_string();
    if !origens.is_empty() {
        fonte.push_str(&format!(" Origem: {}.", origens.join(", ")));
    }
    g.set_fonte_indicadores(fonte.into());

    let inv = &v["investimento"];
    let saldo = i(&inv["saldo_cents"]);
    g.set_saldo(rs(saldo).into());
    g.set_tem_saldo(saldo > 0);
    let reais = |x: &Value| x.as_f64().map(|r| rs((r * 100.0).round() as i64)).unwrap_or("—".into());
    g.set_projecao(modelo(
        inv["projecao"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|p| Projecao {
                meses: format!("{} meses", i(&p["meses"])).into(),
                nominal: reais(&p["nominal"]).into(),
                real: reais(&p["real"]).into(),
            })
            .collect(),
    ));
    g.set_resgates(modelo(
        inv["resgates"]
            .as_array()
            .into_iter()
            .flatten()
            .take(6)
            .map(|r| Resgate {
                nome: r["nome"].as_str().filter(|n| !n.is_empty()).unwrap_or("resgate").into(),
                destino: s(&r["lancamento_nome"]).into(),
                valor: rs(i(&r["valor_cents"])).into(),
            })
            .collect(),
    ));

    let lancs = v["lancamentos"].as_array().cloned().unwrap_or_default();
    let mut opcoes: Vec<SharedString> = vec!["sem associar a um lançamento".into()];
    let mut ids = Vec::new();
    for l in lancs.iter().take(40) {
        opcoes.push(format!("{} · {} · {}", dia_mes(s(&l["data"])), nome_limpo(&l["nome"]), rs(i(&l["valor_cents"]))).into());
        ids.push(i(&l["id"]));
    }
    // A lista mudou: a escolha anterior apontaria para outro lançamento.
    let anterior = LANC_IDS.with(|x| x.replace(ids.clone()));
    if anterior != ids {
        g.set_resgate_lanc(0);
    }
    g.set_lancamentos(modelo(opcoes));
}

pub fn ligar(app: &App) {
    let g = global(app);
    let fraca = app.as_weak();
    g.on_calcular({
        let fraca = fraca.clone();
        move || {
            let app = fraca.unwrap();
            let g = global(&app);
            let (valor, n, pmt) = (g.get_pc_valor().trim().to_string(), g.get_pc_n().trim().to_string(), g.get_pc_pmt().trim().to_string());
            g.set_pc_linha1("".into());
            g.set_pc_linha2("".into());
            if valor.is_empty() || n.is_empty() || pmt.is_empty() {
                g.set_pc_erro("Preencha valor à vista, número de parcelas e valor da parcela.".into());
                return;
            }
            g.set_pc_erro("".into());
            g.set_ocupado(true);
            let corpo = json!({ "valor": valor, "opcoes": [{ "n": n, "pmt": pmt }] });
            alterar_com(&app, "POST", "/api/parcela".into(), corpo, Duration::from_secs(60), |app, r| {
                let g = global(app);
                g.set_ocupado(false);
                let v = match r {
                    Ok(v) => v,
                    Err(e) => return g.set_pc_erro(e.into()),
                };
                let taxa = v["cenarios"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .find(|c| !c["taxa_implicita"].is_null() && s(&c["nome"]) != "À vista")
                    .map(|c| pct_casas(f(&c["taxa_implicita"]) * 100.0, 2))
                    .unwrap_or("0,00%".into());
                g.set_pc_linha1(format!("CDI {} ao ano · juros embutidos de {taxa} ao mês", pct_casas(f(&v["cdi"]) * 100.0, 2)).into());
                let m = &v["melhor"];
                if s(&m["nome"]) == "À vista" {
                    g.set_pc_vale(false);
                    g.set_pc_linha2("Pagar à vista é melhor.".into());
                } else {
                    g.set_pc_vale(true);
                    let ganho = (f(&m["saldo_final"]) * 100.0).round() as i64;
                    g.set_pc_linha2(format!("Vale parcelar: ganho de {} comprando no {}.", rs(ganho), s(&m["timing"])).into());
                }
            });
        }
    });
    g.on_aportar({
        let fraca = fraca.clone();
        move || {
            let app = fraca.unwrap();
            let g = global(&app);
            let valor = g.get_ap_valor().trim().to_string();
            if valor.is_empty() {
                g.set_ap_erro("Informe o valor.".into());
                return;
            }
            let nome = g.get_ap_nome().trim().to_string();
            let nome = if nome.is_empty() { "Aporte".to_string() } else { nome };
            g.set_ap_erro("".into());
            g.set_ocupado(true);
            let corpo = json!({ "nome": nome, "valor": valor, "categoria": "investimento" });
            alterar_com(&app, "POST", "/api/lancamento".into(), corpo, Duration::from_secs(60), |app, r| {
                let g = global(app);
                g.set_ocupado(false);
                match r {
                    Ok(_) => {
                        g.set_ap_valor("".into());
                        g.set_ap_nome("".into());
                        avisar(app, "Investido.");
                    }
                    Err(e) => g.set_ap_erro(e.into()),
                }
            });
        }
    });
    g.on_resgatar(move || {
        let app = fraca.unwrap();
        let g = global(&app);
        let valor = g.get_rs_valor().trim().to_string();
        if valor.is_empty() {
            g.set_rs_erro("Informe o valor.".into());
            return;
        }
        let k = g.get_resgate_lanc();
        let lanc = if k > 0 { LANC_IDS.with(|x| x.borrow().get(k as usize - 1).copied()) } else { None };
        g.set_rs_erro("".into());
        g.set_ocupado(true);
        let corpo = json!({ "valor": valor, "nome": g.get_rs_nome().trim(), "lancamento_id": lanc });
        alterar_com(&app, "POST", "/api/resgate".into(), corpo, Duration::from_secs(60), |app, r| {
            let g = global(app);
            g.set_ocupado(false);
            match r {
                Ok(_) => {
                    g.set_rs_valor("".into());
                    g.set_rs_nome("".into());
                    g.set_resgate_lanc(0);
                    avisar(app, "Resgatado.");
                }
                Err(e) => g.set_rs_erro(e.into()),
            }
        });
    });
}
