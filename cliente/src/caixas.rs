//! Caixas de editar ou apagar um lançamento e de criar um mês.

use super::*;

thread_local! {
    static EDITANDO: RefCell<Option<i64>> = const { RefCell::new(None) };
}

pub fn editar(app: &App, id: i64) {
    let cats = categorias();
    let l = SESSAO.with(|ss| {
        ss.borrow()
            .estado
            .as_ref()
            .and_then(|v| v["lancamentos"].as_array().and_then(|a| a.iter().find(|l| i(&l["id"]) == id).cloned()))
    });
    let Some(l) = l else { return };
    let g = app.global::<Edicao>();
    g.set_data(data_br(s(&l["data"])).into());
    g.set_nome(s(&l["nome"]).into());
    g.set_valor(num(i(&l["valor_cents"])).into());
    g.set_cat(cats.iter().position(|(c, _)| c == s(&l["categoria_id"])).map(|p| p as i32).unwrap_or(-1));
    g.set_categorias(modelo(cats.iter().map(|(_, n)| SharedString::from(n.as_str())).collect()));
    let mut det = vec![if s(&l["meio"]) == "cartao" { "no cartão".to_string() } else { "na conta".to_string() }];
    if !s(&l["banco"]).is_empty() {
        det.push(s(&l["banco"]).to_string());
    }
    if i(&l["iof_cents"]) > 0 {
        det.push(format!("IOF {}", rs(i(&l["iof_cents"]))));
    }
    g.set_detalhe(det.join(" · ").into());
    g.set_erro("".into());
    g.set_ocupado(false);
    g.set_confirmando_apagar(false);
    EDITANDO.with(|e| *e.borrow_mut() = Some(id));
    g.set_aberta(true);
}

fn fechar_edicao(app: &App) {
    EDITANDO.with(|e| *e.borrow_mut() = None);
    app.global::<Edicao>().set_aberta(false);
    app.invoke_devolver_foco();
}

pub fn novo_mes(app: &App) {
    let g = app.global::<NovoMes>();
    g.set_rotulo(SESSAO.with(|s| s.borrow().proximo_rotulo.clone()).into());
    g.set_recebimento("".into());
    g.set_erro("".into());
    g.set_ocupado(false);
    g.set_aberta(true);
}

pub fn ligar(app: &App) {
    let ed = app.global::<Edicao>();
    let fraca = app.as_weak();
    ed.on_fechar({
        let fraca = fraca.clone();
        move || fechar_edicao(&fraca.unwrap())
    });
    ed.on_salvar({
        let fraca = fraca.clone();
        move || {
            let app = fraca.unwrap();
            let g = app.global::<Edicao>();
            let Some(id) = EDITANDO.with(|e| *e.borrow()) else { return };
            let (nome, valor) = (g.get_nome().trim().to_string(), g.get_valor().trim().to_string());
            let Some(data) = data_iso(&g.get_data()) else {
                g.set_erro("Data inválida: use dd/mm/aaaa.".into());
                return;
            };
            if nome.is_empty() || valor.is_empty() {
                g.set_erro("Preencha nome e valor.".into());
                return;
            }
            let Some((cat, _)) = categorias().get(g.get_cat().max(0) as usize).cloned().filter(|_| g.get_cat() >= 0) else {
                g.set_erro("Escolha uma categoria.".into());
                return;
            };
            g.set_erro("".into());
            g.set_ocupado(true);
            let corpo = json!({ "nome": nome, "valor": valor, "categoria": cat, "data": data });
            alterar_com(&app, "PUT", format!("/api/lancamento/{id}"), corpo, Duration::from_secs(60), |app, r| {
                let g = app.global::<Edicao>();
                g.set_ocupado(false);
                match r {
                    Err(e) => g.set_erro(e.into()),
                    Ok(v) => {
                        fechar_edicao(app);
                        // A resposta não traz o estado: recarrega o mês que estava aberto.
                        let aberto = mes_aberto();
                        let destino = s(&v["mes"]).to_string();
                        carregar(app, aberto.clone());
                        if !destino.is_empty() && Some(&destino) != aberto.as_ref() {
                            avisar(app, &format!("Lançamento movido para {destino}."));
                        } else {
                            avisar(app, "Lançamento atualizado.");
                        }
                    }
                }
            });
        }
    });
    ed.on_apagar({
        let fraca = fraca.clone();
        move || {
            let app = fraca.unwrap();
            let Some(id) = EDITANDO.with(|e| *e.borrow()) else { return };
            app.global::<Edicao>().set_ocupado(true);
            alterar_com(&app, "DELETE", format!("/api/lancamento/{id}"), Value::Null, Duration::from_secs(60), |app, r| {
                let g = app.global::<Edicao>();
                g.set_ocupado(false);
                match r {
                    Err(e) => g.set_erro(e.into()),
                    Ok(_) => {
                        fechar_edicao(app);
                        avisar(app, "Lançamento removido.");
                    }
                }
            });
        }
    });

    let nm = app.global::<NovoMes>();
    nm.on_fechar({
        let fraca = fraca.clone();
        move || {
            let app = fraca.unwrap();
            app.global::<NovoMes>().set_aberta(false);
            app.invoke_devolver_foco();
        }
    });
    nm.on_criar(move || {
        let app = fraca.unwrap();
        let g = app.global::<NovoMes>();
        let rotulo = g.get_rotulo().trim().to_string();
        if rotulo.is_empty() {
            g.set_erro("Informe o rótulo, por exemplo Jan-27.".into());
            return;
        }
        g.set_erro("".into());
        g.set_ocupado(true);
        let corpo = json!({ "rotulo": rotulo, "recebimento": g.get_recebimento().trim() });
        alterar_com(&app, "POST", "/api/mes".into(), corpo, Duration::from_secs(60), move |app, r| {
            let g = app.global::<NovoMes>();
            g.set_ocupado(false);
            match r {
                Err(e) => g.set_erro(e.into()),
                Ok(v) => {
                    g.set_aberta(false);
                    app.invoke_devolver_foco();
                    let criado = v["estado"]["mes"]["rotulo"].as_str().unwrap_or(&rotulo).to_string();
                    avisar(app, &format!("Mês {criado} criado."));
                }
            }
        });
    });
}
