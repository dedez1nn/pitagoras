//! Cliente nativo do Pitágoras.
//!
//! É uma superfície como o rofi e a barra: fala com o mesmo servidor local que
//! o painel web usa (`pitagoras painel`), e toda regra de domínio continua do
//! lado de lá, em `acoes.py`. Aqui só se busca o estado, se formata número e se
//! desenha. Se o servidor não estiver de pé, o cliente sobe um sem navegador,
//! do mesmo jeito que `scripts/gastos-painel.sh` faz.
//!
//! As chamadas de rede rodam numa thread à parte e devolvem o resultado para o
//! laço de eventos, para a janela nunca travar esperando o servidor.

#![cfg_attr(windows, windows_subsystem = "windows")]

use serde_json::{json, Value};
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use std::cell::RefCell;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::rc::Rc;
use std::time::Duration;

slint::include_modules!();

mod caixas;
mod importar;
mod investir;
mod relatorio;

const PORTA_PADRAO: u16 = 8777;
const MESES: [&str; 12] = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
];
const ABREV: [&str; 12] = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"];
/// Escala comum das barras de categoria: o traço vertical marca 100% do
/// orçado e fica a dois terços da trilha; acima de 150% a barra ganha uma seta.
const ESCALA_CAT: f64 = 150.0;

// ------------------------------------------------------------------- servidor

fn porta() -> u16 {
    std::env::var("GASTOS_PORTA").ok().and_then(|p| p.parse().ok()).unwrap_or(PORTA_PADRAO)
}

fn base() -> String {
    format!("http://127.0.0.1:{}", porta())
}

fn agente(espera: Duration) -> ureq::Agent {
    ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_millis(600))
        .timeout(espera)
        .build()
}

fn no_ar() -> bool {
    agente(Duration::from_secs(2)).get(&base()).call().is_ok()
}

fn binario_pitagoras() -> PathBuf {
    if let Ok(b) = std::env::var("GASTOS_BIN") {
        return PathBuf::from(b);
    }
    if let Some(casa) = std::env::var_os("HOME") {
        let local = PathBuf::from(casa).join(".local/bin/pitagoras");
        if local.is_file() {
            return local;
        }
    }
    PathBuf::from("pitagoras")
}

/// Sobe `pitagoras painel --sem-navegador` se ninguém responde na porta.
/// O servidor fica de pé depois que a janela fecha, como no script do painel:
/// a barra e o rofi também falam com ele.
fn garantir_servidor() -> Result<(), String> {
    if no_ar() {
        return Ok(());
    }
    let mut cmd = Command::new(binario_pitagoras());
    cmd.args(["painel", "--porta", &porta().to_string(), "--sem-navegador"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    cmd.spawn().map_err(|e| format!("não consegui rodar pitagoras painel: {e}"))?;
    for _ in 0..50 {
        std::thread::sleep(Duration::from_millis(150));
        if no_ar() {
            return Ok(());
        }
    }
    Err(format!("o servidor não subiu na porta {}", porta()))
}

fn resposta(r: Result<ureq::Response, ureq::Error>) -> Result<Value, String> {
    match r {
        Ok(r) => r.into_json::<Value>().map_err(|e| e.to_string()),
        Err(ureq::Error::Status(codigo, r)) => {
            let v: Value = r.into_json().unwrap_or(Value::Null);
            Err(v["erro"].as_str().map(str::to_string).unwrap_or(format!("o servidor recusou ({codigo})")))
        }
        Err(e) => Err(e.to_string()),
    }
}

fn buscar_estado(mes: Option<&str>) -> Result<Value, String> {
    garantir_servidor()?;
    let mut url = format!("{}/api/estado", base());
    if let Some(m) = mes {
        url.push_str("?mes=");
        url.push_str(m);
    }
    resposta(agente(Duration::from_secs(30)).get(&url).call())
}

/// Chamada crua: devolve o código e o corpo também quando o servidor recusa
/// (o 409 dos prints traz os conflitos no corpo).
fn chamar(metodo: &str, caminho: &str, corpo: Value, espera: Duration) -> Result<(u16, Value), String> {
    garantir_servidor()?;
    let url = format!("{}{}", base(), caminho);
    let a = agente(espera);
    let r = match metodo {
        "GET" => a.get(&url).call(),
        "DELETE" => a.delete(&url).call(),
        "PUT" => a.put(&url).send_json(corpo),
        _ => a.post(&url).send_json(corpo),
    };
    match r {
        Ok(r) => {
            let codigo = r.status();
            Ok((codigo, r.into_json::<Value>().map_err(|e| e.to_string())?))
        }
        Err(ureq::Error::Status(codigo, r)) => Ok((codigo, r.into_json().unwrap_or(Value::Null))),
        Err(ureq::Error::Transport(t)) => Err(format!("sem resposta do servidor ({t})")),
    }
}

/// Chamada que só serve se der certo: recusa vira `Err` com o texto do servidor.
fn enviar_com(metodo: &str, caminho: &str, corpo: Value, espera: Duration) -> Result<Value, String> {
    let (codigo, v) = chamar(metodo, caminho, corpo, espera)?;
    if codigo >= 400 || v["ok"].as_bool() == Some(false) {
        return Err(v["erro"].as_str().map(str::to_string).unwrap_or(format!("o servidor recusou ({codigo})")));
    }
    Ok(v)
}

// --------------------------------------------------------------- preferência

fn arquivo_tema() -> Option<PathBuf> {
    let dir = if cfg!(windows) {
        PathBuf::from(std::env::var_os("APPDATA")?).join("gastos")
    } else if let Some(x) = std::env::var_os("XDG_DATA_HOME") {
        PathBuf::from(x).join("gastos")
    } else {
        PathBuf::from(std::env::var_os("HOME")?).join(".local/share/gastos")
    };
    Some(dir.join("cliente-tema"))
}

fn ler_tema_escuro() -> bool {
    arquivo_tema()
        .and_then(|p| std::fs::read_to_string(p).ok())
        .map(|s| s.trim() == "escuro")
        .unwrap_or(false)
}

fn gravar_tema(escuro: bool) {
    if let Some(p) = arquivo_tema() {
        if let Some(dir) = p.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let _ = std::fs::write(p, if escuro { "escuro\n" } else { "claro\n" });
    }
}

// ---------------------------------------------------------------- formatação

/// "1.246,91": o número sem o símbolo, como se digita.
fn num(centavos: i64) -> String {
    let c = centavos.unsigned_abs();
    let inteiro = (c / 100).to_string();
    let mut milhar = String::new();
    for (i, ch) in inteiro.chars().enumerate() {
        if i > 0 && (inteiro.len() - i) % 3 == 0 {
            milhar.push('.');
        }
        milhar.push(ch);
    }
    format!("{}{milhar},{:02}", if centavos < 0 { "-" } else { "" }, c % 100)
}

/// "R$ 1.246,91", com espaço inquebrável: valor nunca se parte em duas linhas.
fn rs(centavos: i64) -> String {
    let sinal = if centavos < 0 { "−" } else { "" };
    format!("{sinal}R$\u{a0}{}", num(centavos.abs()))
}

/// Valor digitado ("1.234,56", "R$ 18,5") em centavos, como o painel web lê.
fn ler_valor(texto: &str) -> Option<i64> {
    let limpo: String = texto
        .replace('.', "")
        .replace(',', ".")
        .chars()
        .filter(|c| c.is_ascii_digit() || *c == '.')
        .collect();
    let v: f64 = limpo.parse().ok()?;
    Some((v * 100.0).round() as i64)
}

/// "2026-11-19" vira "19/11/2026".
fn data_br(iso: &str) -> String {
    let p: Vec<&str> = iso.split('-').collect();
    if p.len() == 3 {
        format!("{}/{}/{}", p[2], p[1], p[0])
    } else {
        iso.to_string()
    }
}

/// "19/11/2026" ou "19/11/26" vira "2026-11-19"; `None` se não for uma data.
fn data_iso(br: &str) -> Option<String> {
    let p: Vec<u32> = br.trim().split('/').map(|x| x.trim().parse().ok()).collect::<Option<_>>()?;
    let [d, m, a] = p[..] else { return None };
    let a = if a < 100 { a + 2000 } else { a };
    let dias = [31, if a % 4 == 0 && (a % 100 != 0 || a % 400 == 0) { 29 } else { 28 }, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    if !(1..=12).contains(&m) || d < 1 || d > dias[m as usize - 1] || !(2000..=2100).contains(&a) {
        return None;
    }
    Some(format!("{a:04}-{m:02}-{d:02}"))
}

fn base64(dados: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut s = String::with_capacity(dados.len().div_ceil(3) * 4);
    for c in dados.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        s.push(T[(n >> 18 & 63) as usize] as char);
        s.push(T[(n >> 12 & 63) as usize] as char);
        s.push(if c.len() > 1 { T[(n >> 6 & 63) as usize] as char } else { '=' });
        s.push(if c.len() > 2 { T[(n & 63) as usize] as char } else { '=' });
    }
    s
}

fn pct(p: f64) -> String {
    format!("{}%", p.round() as i64)
}

/// "14,90%", com as casas pedidas.
fn pct_casas(p: f64, casas: usize) -> String {
    format!("{p:.casas$}%").replace('.', ",")
}

/// "2026-11-19" vira "19/11".
fn dia_mes(iso: &str) -> String {
    let partes: Vec<&str> = iso.split('-').collect();
    if partes.len() == 3 {
        format!("{}/{}", &partes[2][..2.min(partes[2].len())], partes[1])
    } else {
        iso.to_string()
    }
}

/// "Dez-26" vira "Dezembro de 2026".
fn titulo_mes(rotulo: &str) -> String {
    let mut it = rotulo.split('-');
    let (Some(m), Some(a)) = (it.next(), it.next()) else { return rotulo.to_string() };
    match ABREV.iter().position(|x| x.eq_ignore_ascii_case(m)) {
        Some(i) => format!("{} de 20{}", MESES[i], a),
        None => rotulo.to_string(),
    }
}

fn i(v: &Value) -> i64 {
    v.as_i64().or_else(|| v.as_f64().map(|f| f.round() as i64)).unwrap_or(0)
}

fn f(v: &Value) -> f64 {
    v.as_f64().unwrap_or(0.0)
}

fn s(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}

/// Nome como o banco manda, com os espaços repetidos reduzidos a um.
fn nome_limpo(v: &Value) -> String {
    s(v).split_whitespace().collect::<Vec<_>>().join(" ")
}

fn modelo<T: Clone + 'static>(itens: Vec<T>) -> ModelRc<T> {
    ModelRc::from(Rc::new(VecModel::from(itens)))
}

/// Traço pontilhado entre dois pontos, como uma sequência de segmentos
/// (o Path do Slint não tem `stroke-dasharray`).
fn tracejado(x0: f64, y0: f64, x1: f64, y1: f64, traco: f64, vao: f64) -> String {
    let (dx, dy) = (x1 - x0, y1 - y0);
    let comp = (dx * dx + dy * dy).sqrt();
    if comp < 1.0 {
        return String::new();
    }
    let (ux, uy) = (dx / comp, dy / comp);
    let mut cmd = String::new();
    let mut t = 0.0;
    while t < comp {
        let fim = (t + traco).min(comp);
        cmd.push_str(&format!(
            "M{:.1} {:.1}L{:.1} {:.1}",
            x0 + ux * t, y0 + uy * t, x0 + ux * fim, y0 + uy * fim
        ));
        t += traco + vao;
    }
    cmd
}

// ------------------------------------------------------------------- estado

#[derive(Default)]
struct Sessao {
    /// Rótulo do mês aberto; `None` é "o mês atual", decidido pelo servidor.
    mes: Option<String>,
    meses: Vec<String>,
    proximo_rotulo: String,
    estado: Option<Value>,
    filtro: String,
    carregou: bool,
    grafico: Option<Grafico>,
    largura_grafico: f64,
}

/// O gráfico em coordenadas verticais prontas (0 a 240, base em 236). O eixo x
/// só é resolvido em `desenhar_grafico`, na largura real em pixels: o Path do
/// Slint preserva a proporção do viewbox, então ele precisa ter o tamanho do
/// elemento para a curva ocupar a largura toda.
struct Grafico {
    ys: Vec<f64>,
    ultimo_i: f64,
    y_orc: f64,
    y_proj: Option<f64>,
}

fn desenhar_grafico(app: &App) {
    SESSAO.with(|ss| {
        let ss = ss.borrow();
        let Some(g) = &ss.grafico else { return };
        let w = if ss.largura_grafico > 0.0 { ss.largura_grafico } else { 1000.0 };
        let xs = |k: usize| k as f64 / g.ultimo_i * w;
        let mut linha = String::new();
        for (k, y) in g.ys.iter().enumerate() {
            linha.push_str(&format!("{}{:.1} {:.1}", if k == 0 { "M" } else { "L" }, xs(k), y));
        }
        let (x_hoje, y_hoje) = match g.ys.last() {
            Some(y) => (xs(g.ys.len() - 1), *y),
            None => (0.0, 236.0),
        };
        let area = if g.ys.is_empty() { String::new() } else { format!("{linha}L{x_hoje:.1} 236L0 236Z") };
        app.set_serie_cmd(linha.into());
        app.set_area_cmd(area.into());
        app.set_ideal_cmd(tracejado(0.0, 236.0, w, g.y_orc, 7.0, 6.0).into());
        if let Some(yp) = g.y_proj {
            app.set_proj_cmd(tracejado(x_hoje, y_hoje, w, yp, 2.0, 5.0).into());
        }
    });
}

thread_local! {
    static SESSAO: RefCell<Sessao> = RefCell::new(Sessao::default());
}

fn avisar(app: &App, texto: &str) {
    app.set_aviso(texto.into());
    let fraca = app.as_weak();
    let marca: SharedString = texto.into();
    slint::Timer::single_shot(Duration::from_secs(4), move || {
        if let Some(app) = fraca.upgrade() {
            if app.get_aviso() == marca {
                app.set_aviso("".into());
            }
        }
    });
}

fn carregar(app: &App, mes: Option<String>) {
    let primeira = SESSAO.with(|s| !s.borrow().carregou);
    if primeira {
        app.set_situacao("carregando".into());
    }
    let fraca = app.as_weak();
    std::thread::spawn(move || {
        let r = buscar_estado(mes.as_deref());
        let _ = fraca.upgrade_in_event_loop(move |app| match r {
            Ok(v) => aplicar(&app, v),
            Err(e) => {
                if SESSAO.with(|s| s.borrow().carregou) {
                    avisar(&app, &format!("Não atualizou: {e}"));
                } else {
                    app.set_erro(e.into());
                    app.set_situacao("erro".into());
                }
            }
        });
    });
}

/// Chamada que altera dados: ao voltar com `estado`, a tela é redesenhada com
/// ele, sem segunda ida ao servidor.
fn alterar(app: &App, metodo: &'static str, caminho: String, corpo: Value, ok: &'static str, depois: fn(&App, Result<(), String>)) {
    alterar_com(app, metodo, caminho, corpo, Duration::from_secs(60), move |app, r| match r {
        Ok(_) => {
            if !ok.is_empty() {
                avisar(app, ok);
            }
            depois(app, Ok(()));
        }
        Err(e) => depois(app, Err(e)),
    });
}

/// Como `alterar`, mas entrega a resposta inteira a quem chamou.
fn alterar_com<F>(app: &App, metodo: &'static str, caminho: String, corpo: Value, espera: Duration, depois: F)
where
    F: FnOnce(&App, Result<Value, String>) + Send + 'static,
{
    let fraca = app.as_weak();
    std::thread::spawn(move || {
        let r = enviar_com(metodo, &caminho, corpo, espera);
        let _ = fraca.upgrade_in_event_loop(move |app| {
            if let Ok(v) = &r {
                if v["estado"].is_object() {
                    let rotulo = v["estado"]["mes"]["rotulo"].as_str().map(str::to_string);
                    SESSAO.with(|s| s.borrow_mut().mes = rotulo);
                    aplicar(&app, v["estado"].clone());
                }
            }
            depois(&app, r);
        });
    });
}

/// Categorias do estado atual, na ordem do servidor: (id, nome).
fn categorias() -> Vec<(String, String)> {
    SESSAO.with(|ss| {
        ss.borrow()
            .estado
            .as_ref()
            .and_then(|v| v["categorias"].as_array())
            .map(|a| a.iter().map(|c| (s(&c["id"]).to_string(), s(&c["nome"]).to_string())).collect())
            .unwrap_or_default()
    })
}

fn mes_aberto() -> Option<String> {
    SESSAO.with(|s| s.borrow().mes.clone())
}

fn aplicar(app: &App, v: Value) {
    SESSAO.with(|s| s.borrow_mut().carregou = true);
    if v["vazio"].as_bool().unwrap_or(false) {
        app.set_situacao("vazio".into());
        return;
    }
    let mes = &v["mes"];
    let tot = &v["totais"];
    let rotulo = s(&mes["rotulo"]).to_string();
    let meses: Vec<String> = v["meses"]
        .as_array()
        .map(|a| a.iter().filter_map(|m| m.as_str().map(str::to_string)).collect())
        .unwrap_or_default();
    // `meses` vem do mais novo para o mais antigo.
    let pos = meses.iter().position(|m| *m == rotulo);
    app.set_tem_anterior(pos.is_some_and(|p| p + 1 < meses.len()));
    app.set_tem_proximo(pos.is_some_and(|p| p > 0));

    let dias = i(&mes["dias"]).max(1);
    let corrido = i(&mes["dia_corrido"]);
    let restam = i(&mes["restam"]);
    let receb = i(&mes["recebimento_cents"]);
    let total = i(&tot["total_cents"]);
    let saldo = i(&tot["saldo_cents"]);

    app.set_rotulo(rotulo.clone().into());
    app.set_titulo_mes(titulo_mes(&rotulo).into());
    app.set_periodo(format!("fatura de {} a {}", dia_mes(s(&mes["inicio"])), dia_mes(s(&mes["fim"]))).into());

    // Projeção do fechamento (gastos/projecao.py): só enquanto falta dia.
    let pj = &v["projecao"];
    let tem_pj = pj.is_object() && s(&pj["base"]) != "encerrado";
    let pj_total = if tem_pj { i(&pj["total_cents"]) } else { 0 };

    // ---- herói
    app.set_gasto(rs(total).into());
    app.set_de_total(format!("de {}", rs(receb)).into());
    let fr = |c: i64| if receb > 0 { (c as f64 / receb as f64).clamp(0.0, 1.0) as f32 } else { 0.0 };
    app.set_uso(fr(total));
    app.set_proj_uso(if tem_pj { fr(pj_total) } else { 0.0 });
    if saldo < 0 {
        app.set_saldo_texto(format!("Estourou {}", rs(-saldo)).into());
        app.set_saldo_estado("crit".into());
        app.set_prazo(format!("{} do recebimento", pct(f(&tot["pct"]))).into());
    } else {
        app.set_saldo_texto(format!("Sobram {}", rs(saldo)).into());
        app.set_saldo_estado(s(&tot["estado"]).into());
        app.set_prazo(
            match restam {
                r if r > 1 => format!("fecha em {r} dias"),
                1 => "fecha amanhã".to_string(),
                0 => "fecha hoje".to_string(),
                _ => "mês encerrado".to_string(),
            }
            .into(),
        );
    }

    let lancs = v["lancamentos"].as_array().cloned().unwrap_or_default();
    let mut obs: Vec<SharedString> = Vec::new();
    if tem_pj {
        let jeito = if s(&pj["base"]) == "historico" { "No ritmo de costume" } else { "No ritmo deste mês" };
        obs.push(format!("{jeito}, fecha em {} ({} do recebimento).", rs(pj_total), pct(f(&pj["pct"]))).into());
    }
    let investido = i(&tot["investido_cents"]);
    if investido > 0 {
        obs.push(format!("Fora do gasto: {} aplicado no mês. O que voltar para a fatura é abatido.", rs(investido)).into());
    }
    let sem_cat = lancs.iter().filter(|l| l["categoria_id"].is_null()).count();
    if sem_cat > 0 {
        let plural = if sem_cat > 1 { "s" } else { "" };
        obs.push(format!("{sem_cat} gasto{plural} sem categoria esperando decisão, em Importar, Bancos.").into());
    }
    app.set_observacoes(modelo(obs));

    // ---- indicadores
    let media = if corrido > 0 { total / corrido } else { 0 };
    app.set_kpis(modelo(vec![
        Kpi { rotulo: "LANÇAMENTOS".into(), valor: i(&tot["n"]).to_string().into(), detalhe: format!("em {dias} dias").into() },
        Kpi { rotulo: "MÉDIA POR DIA".into(), valor: rs(media).into(), detalhe: format!("teto {}", rs(receb / dias)).into() },
        Kpi { rotulo: "IOF PAGO".into(), valor: rs(i(&tot["iof_cents"])).into(), detalhe: "compras em USD".into() },
    ]));

    // ---- categorias
    let largura = |p: f64| (p.min(ESCALA_CAT) / ESCALA_CAT).max(0.0) as f32;
    let cats = v["categorias"].as_array().cloned().unwrap_or_default();
    let mut estouradas = 0;
    let categorias: Vec<Categoria> = cats
        .iter()
        .map(|c| {
            let id = s(&c["id"]).to_string();
            let p = f(&c["pct_do_orcamento"]);
            let estado = s(&c["estado"]).to_string();
            if estado == "crit" && i(&c["orcado_cents"]) > 0 {
                estouradas += 1;
            }
            let pc = &pj["categorias"][&id];
            let pp = if tem_pj && pc.is_object() { f(&pc["pct_do_orcamento"]) } else { 0.0 };
            let tem_proj = pp.round() > p.round();
            Categoria {
                id: id.clone().into(),
                nome: s(&c["nome"]).into(),
                valores: format!("{} de {}", rs(i(&c["gasto_cents"])), rs(i(&c["orcado_cents"]))).into(),
                pct: pct(p).into(),
                estado: estado.into(),
                largura: largura(p),
                proj_largura: if tem_proj { largura(pp) } else { 0.0 },
                proj: format!("→\u{a0}{}", pct(pp)).into(),
                tem_proj,
                proj_crit: s(&pc["estado"]) == "crit",
                passa: p > ESCALA_CAT,
            }
        })
        .collect();
    app.set_categorias(modelo(categorias));

    // ---- abas
    let assin = v["assinaturas"].as_array().cloned().unwrap_or_default();
    let aba = |rotulo: &str, cont: String, alerta: bool| Aba { rotulo: rotulo.into(), cont: cont.into(), alerta };
    app.set_abas(modelo(vec![
        aba("Mês", if estouradas > 0 { estouradas.to_string() } else { String::new() }, true),
        aba("Lançamentos", lancs.len().to_string(), false),
        aba("Assinaturas", assin.len().to_string(), false),
        aba("Investir", String::new(), false),
        aba("Relatório", String::new(), false),
    ]));

    // ---- queima do mês (viewbox 1000 × 240; base em y = 236, topo em y = 26)
    let serie: Vec<i64> = v["serie"]
        .as_array()
        .map(|a| a.iter().map(|p| i(&p["acumulado_cents"])).collect())
        .unwrap_or_default();
    let datas_serie: Vec<String> = v["serie"]
        .as_array()
        .map(|a| a.iter().map(|p| s(&p["data"]).to_string()).collect())
        .unwrap_or_default();
    let n = if restam < 0 { serie.len() } else { (corrido as usize).clamp(1, serie.len().max(1)) }.min(serie.len());
    let ultimo = if n > 0 { serie[n - 1] } else { 0 };
    let escala = receb.max(ultimo).max(pj_total).max(1) as f64;
    let ys = |c: i64| 236.0 - c as f64 / escala * 210.0;
    let ultimo_i = (serie.len().max(2) - 1) as f64;

    let y_orc = ys(receb);
    let x_hoje = if n > 0 { (n - 1) as f64 / ultimo_i } else { 0.0 };
    app.set_orc_y((y_orc / 240.0) as f32);
    app.set_ideal_rotulo_y(((236.0 + 0.4 * (y_orc - 236.0)) / 240.0) as f32);
    app.set_hoje_x(x_hoje as f32);
    app.set_hoje_y((ys(ultimo) / 240.0) as f32);
    app.set_hoje_valor(rs(ultimo).into());
    let data_hoje = datas_serie.get(n.saturating_sub(1)).map(|d| dia_mes(d)).unwrap_or_default();
    app.set_hoje_rotulo(if restam < 0 { format!("Fechamento, {data_hoje}") } else { format!("Hoje, {data_hoje}") }.into());
    app.set_tem_proj(tem_pj && n > 0);
    if tem_pj {
        app.set_proj_valor(rs(pj_total).into());
        app.set_proj_y((ys(pj_total) / 240.0) as f32);
    }
    let grafico = Grafico {
        ys: serie.iter().take(n).map(|c| ys(*c)).collect(),
        ultimo_i,
        y_orc,
        y_proj: if tem_pj { Some(ys(pj_total)) } else { None },
    };
    app.set_orcamento(format!("Orçamento {}", rs(receb)).into());
    app.set_ritmo(format!("Ritmo ideal {} por dia", rs(receb / dias)).into());
    let marcas: Vec<Marca> = (0..5)
        .filter_map(|k| {
            let idx = ((k as f64) * ultimo_i / 4.0).round() as usize;
            datas_serie.get(idx).map(|d| Marca { texto: dia_mes(d).into() })
        })
        .collect();
    app.set_datas(modelo(marcas));

    let nl = i(&tot["n"]);
    app.set_zona_texto(
        format!(
            "Apagar {rotulo} remove o mês inteiro: os {nl} lançamento{} e o orçamento dele. Não há como desfazer.",
            if nl == 1 { "" } else { "s" }
        )
        .into(),
    );
    app.set_confirmando_apagar(false);

    // ---- assinaturas
    let mut soma = 0;
    let linhas_assin: Vec<Assinatura> = assin
        .iter()
        .filter(|a| a["ativa"].as_i64().unwrap_or(1) != 0)
        .map(|a| {
            let (valor, iof) = (i(&a["valor_cents"]), i(&a["iof_cents"]));
            soma += valor + iof;
            Assinatura {
                nome: s(&a["nome"]).into(),
                valor: rs(valor).into(),
                iof: if iof > 0 { format!("+ {} de IOF", rs(iof)).into() } else { SharedString::new() },
            }
        })
        .collect();
    app.set_assinaturas(modelo(linhas_assin));
    app.set_assinaturas_total(rs(soma).into());

    let proximo = s(&mes["proximo_rotulo"]).to_string();
    investir::preencher(app, &v);
    SESSAO.with(|ss| {
        let mut ss = ss.borrow_mut();
        ss.mes = Some(rotulo);
        ss.meses = meses;
        ss.proximo_rotulo = proximo;
        ss.estado = Some(v);
        ss.grafico = Some(grafico);
    });
    desenhar_grafico(app);
    mostrar_lancamentos(app);
    app.set_situacao("ok".into());
}

fn mostrar_lancamentos(app: &App) {
    SESSAO.with(|ss| {
        let ss = ss.borrow();
        let Some(v) = &ss.estado else { return };
        let filtro = ss.filtro.as_str();
        let mut nome_filtro = String::new();
        let linhas: Vec<Linha> = v["lancamentos"]
            .as_array()
            .map(|a| a.as_slice())
            .unwrap_or_default()
            .iter()
            .filter(|l| filtro.is_empty() || s(&l["categoria_id"]) == filtro)
            .map(|l| {
                if !filtro.is_empty() {
                    nome_filtro = s(&l["categoria_nome"]).to_string();
                }
                Linha {
                    id: i(&l["id"]) as i32,
                    data: dia_mes(s(&l["data"])).into(),
                    nome: nome_limpo(&l["nome"]).into(),
                    categoria: l["categoria_nome"].as_str().unwrap_or("sem categoria").into(),
                    meio: if s(&l["meio"]) == "cartao" { "cartão" } else { "conta" }.into(),
                    valor: rs(i(&l["valor_cents"])).into(),
                }
            })
            .collect();
        if !filtro.is_empty() && nome_filtro.is_empty() {
            nome_filtro = v["categorias"]
                .as_array()
                .and_then(|cs| cs.iter().find(|c| s(&c["id"]) == filtro))
                .map(|c| s(&c["nome"]).to_string())
                .unwrap_or_else(|| filtro.to_string());
        }
        app.set_filtro(nome_filtro.into());
        app.set_lancamentos(modelo(linhas));
    });
}

fn vizinho(passo: isize) -> Option<String> {
    SESSAO.with(|ss| {
        let ss = ss.borrow();
        let atual = ss.mes.as_ref()?;
        let p = ss.meses.iter().position(|m| m == atual)? as isize;
        // `meses` vem do mais novo para o mais antigo: "anterior" é +1.
        ss.meses.get((p + passo) as usize).cloned()
    })
}

/// `--captura saida.ppm [--escuro] [--largura N] [--altura N]`: desenha a
/// tela num buffer, sem abrir janela, e grava a imagem. Serve para conferir o
/// visual e para a documentação; usa o mesmo renderizador por software.
mod captura {
    use super::*;
    use slint::platform::software_renderer::{MinimalSoftwareWindow, RepaintBufferType};
    use slint::platform::{Platform, WindowAdapter};
    use std::io::Write;

    struct Plataforma {
        janela: Rc<MinimalSoftwareWindow>,
    }

    impl Platform for Plataforma {
        fn create_window_adapter(&self) -> Result<Rc<dyn WindowAdapter>, slint::PlatformError> {
            Ok(self.janela.clone())
        }
    }

    pub fn rodar(args: &[String]) -> Result<(), String> {
        let valor = |nome: &str| args.iter().position(|a| a == nome).and_then(|p| args.get(p + 1)).cloned();
        let saida = valor("--captura").ok_or("falta o arquivo de saída")?;
        let largura: u32 = valor("--largura").and_then(|v| v.parse().ok()).unwrap_or(1200);
        let altura: u32 = valor("--altura").and_then(|v| v.parse().ok()).unwrap_or(1900);
        let escuro = args.iter().any(|a| a == "--escuro");
        let aba: i32 = valor("--aba").and_then(|v| v.parse().ok()).unwrap_or(0);

        let janela = MinimalSoftwareWindow::new(RepaintBufferType::NewBuffer);
        slint::platform::set_platform(Box::new(Plataforma { janela: janela.clone() })).map_err(|e| e.to_string())?;
        let app = App::new().map_err(|e| e.to_string())?;
        app.global::<Tema>().set_escuro(escuro);
        janela.set_size(slint::PhysicalSize::new(largura, altura));
        SESSAO.with(|s| s.borrow_mut().largura_grafico = (largura.min(1184) as f64 - 64.0).max(100.0));
        match buscar_estado(valor("--mes").as_deref()) {
            Ok(v) => aplicar(&app, v),
            Err(e) => {
                app.set_erro(e.into());
                app.set_situacao("erro".into());
            }
        }
        app.set_aba(aba);
        if aba == 4 {
            let v = enviar_com("GET", "/api/relatorio", Value::Null, Duration::from_secs(60))?;
            relatorio::preencher_de(&app, &v);
        }
        match valor("--caixa").as_deref() {
            Some("edicao") => {
                let id = SESSAO.with(|ss| ss.borrow().estado.as_ref().map(|v| i(&v["lancamentos"][0]["id"])));
                caixas::editar(&app, id.unwrap_or(0));
            }
            Some("novomes") => caixas::novo_mes(&app),
            Some(c) if c.starts_with("extrato:") => importar::captura_extrato(&app, &c[8..])?,
            Some("prints") => importar::captura_prints(&app),
            _ => {}
        }
        app.show().map_err(|e| e.to_string())?;
        let mut buf = vec![slint::Rgb8Pixel::default(); (largura * altura) as usize];
        janela.draw_if_needed(|r| {
            r.render(&mut buf, largura as usize);
        });
        let mut arq = std::fs::File::create(&saida).map_err(|e| e.to_string())?;
        write!(arq, "P6\n{largura} {altura}\n255\n").map_err(|e| e.to_string())?;
        let bytes: Vec<u8> = buf.iter().flat_map(|p| [p.r, p.g, p.b]).collect();
        arq.write_all(&bytes).map_err(|e| e.to_string())
    }
}

fn main() -> Result<(), slint::PlatformError> {
    let args: Vec<String> = std::env::args().collect();
    if args.iter().any(|a| a == "--captura") {
        if let Err(e) = captura::rodar(&args) {
            eprintln!("captura: {e}");
            std::process::exit(1);
        }
        return Ok(());
    }
    // O renderizador por software dispensa o contexto OpenGL, que sozinho
    // custa dezenas de MB. Quem quiser o acelerado: SLINT_BACKEND=winit-femtovg.
    if std::env::var_os("SLINT_BACKEND").is_none() {
        std::env::set_var("SLINT_BACKEND", "winit-software");
    }

    // Mesmo app_id da janela web antiga: as regras de janela que já casam com
    // "gastos-painel" (flutuar, tamanho) continuam valendo para o cliente.
    // Precisa da plataforma já escolhida (App::new) e da janela ainda não
    // mostrada (app.run).
    let app = App::new()?;
    if let Err(e) = slint::set_xdg_app_id("gastos-painel") {
        eprintln!("app_id: {e}");
    }
    app.global::<Tema>().set_escuro(ler_tema_escuro());

    app.on_atualizar({
        let fraca = app.as_weak();
        move || {
            let app = fraca.unwrap();
            let mes = SESSAO.with(|s| s.borrow().mes.clone());
            carregar(&app, mes);
        }
    });
    app.on_anterior({
        let fraca = app.as_weak();
        move || {
            if let Some(m) = vizinho(1) {
                carregar(&fraca.unwrap(), Some(m));
            }
        }
    });
    app.on_proximo({
        let fraca = app.as_weak();
        move || {
            if let Some(m) = vizinho(-1) {
                carregar(&fraca.unwrap(), Some(m));
            }
        }
    });
    app.on_alternar_tema({
        let fraca = app.as_weak();
        move || {
            let app = fraca.unwrap();
            let tema = app.global::<Tema>();
            let escuro = !tema.get_escuro();
            tema.set_escuro(escuro);
            gravar_tema(escuro);
        }
    });
    app.on_importar({
        let fraca = app.as_weak();
        move |fonte| {
            let app = fraca.unwrap();
            match fonte.as_str() {
                "prints" => importar::prints(&app),
                "extrato" => importar::extrato(&app),
                _ => importar::bancos(&app),
            }
        }
    });
    app.on_editar_lancamento({
        let fraca = app.as_weak();
        move |id| caixas::editar(&fraca.unwrap(), id as i64)
    });
    app.on_abrir_relatorio({
        let fraca = app.as_weak();
        move || relatorio::abrir(&fraca.unwrap())
    });
    importar::ligar(&app);
    investir::ligar(&app);
    caixas::ligar(&app);
    app.on_redesenhar({
        let fraca = app.as_weak();
        move |largura| {
            SESSAO.with(|s| s.borrow_mut().largura_grafico = largura as f64);
            desenhar_grafico(&fraca.unwrap());
        }
    });
    app.on_filtrar({
        let fraca = app.as_weak();
        move |cat| {
            SESSAO.with(|s| s.borrow_mut().filtro = cat.to_string());
            mostrar_lancamentos(&fraca.unwrap());
        }
    });
    app.on_lancar({
        let fraca = app.as_weak();
        move |linha| {
            let app = fraca.unwrap();
            let linha = linha.trim().to_string();
            if linha.is_empty() {
                app.set_lancar_erro("Escreva o gasto: nome, valor e categoria.".into());
                return;
            }
            app.set_lancando(true);
            app.set_lancar_erro("".into());
            let mes = SESSAO.with(|s| s.borrow().mes.clone());
            alterar(&app, "POST", "/api/lancamento".into(), json!({ "linha": linha, "mes": mes }), "Lançado.", |app, r| {
                app.set_lancando(false);
                match r {
                    Ok(()) => app.invoke_fechar_lancar(),
                    Err(e) => app.set_lancar_erro(e.into()),
                }
            });
        }
    });
    app.on_novo_mes({
        let fraca = app.as_weak();
        move || caixas::novo_mes(&fraca.unwrap())
    });
    app.on_apagar_mes({
        let fraca = app.as_weak();
        move || {
            let app = fraca.unwrap();
            let Some(rotulo) = SESSAO.with(|s| s.borrow().mes.clone()) else { return };
            alterar(&app, "DELETE", format!("/api/mes/{rotulo}"), Value::Null, "Mês apagado.", |app, r| {
                if let Err(e) = r {
                    avisar(app, &e);
                }
            });
        }
    });

    carregar(&app, None);
    app.run()
}
