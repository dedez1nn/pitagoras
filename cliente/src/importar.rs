//! Importar: prints (OCR), extrato (.csv/.pdf) e bancos (Meu Pluggy).
//!
//! As três fontes passam pela mesma caixa de revisão, como no painel web. O
//! servidor lê e decide (categoria sugerida, duplicados, reincidência); aqui
//! só se guarda o que a pessoa marcou e escolheu, e se manda de volta.

use super::*;
use std::sync::atomic::{AtomicUsize, Ordering};
use slint::Model;
use std::sync::Mutex;

#[derive(Clone, Copy, PartialEq, Default)]
enum Fonte {
    #[default]
    Prints,
    Extrato,
    Pluggy,
}

impl Fonte {
    fn nome(self) -> &'static str {
        match self {
            Fonte::Prints => "prints",
            Fonte::Extrato => "extrato",
            Fonte::Pluggy => "pluggy",
        }
    }
}

#[derive(Clone, Default)]
struct Item {
    chave: String,
    data: Option<String>,
    data_txt: String,
    nome: String,
    tipo: String,
    valor_cents: i64,
    valor_txt: String,
    iof_cents: i64,
    cat: String,
    sel: bool,
    sugerida: bool,
    reinc: Value,
    pergunta: bool,
    entrada: bool,
    ja_lancado: bool,
    inferida: bool,
}

#[derive(Default)]
struct Importando {
    fonte: Fonte,
    /// Muda a cada abertura e fechamento: resposta de uma leitura antiga
    /// (a caixa já fechou, ou abriu outra) é descartada.
    geracao: u64,
    itens: Vec<Item>,
    rel: Value,
    arquivo: Option<(String, String)>,
    so_gastos: bool,
    cats: Vec<(String, String)>,
    visiveis: Vec<usize>,
    modelo: Option<Rc<VecModel<ItemRev>>>,
}

impl Importando {
    fn oculto(&self, it: &Item) -> bool {
        self.fonte == Fonte::Prints && self.so_gastos && (it.entrada || it.tipo == "Aplicação")
    }

    fn cat_nome(&self, id: &str) -> String {
        self.cats.iter().find(|(c, _)| c == id).map(|(_, n)| n.clone()).unwrap_or_else(|| id.to_string())
    }

    fn linha(&self, i: usize) -> ItemRev {
        let it = &self.itens[i];
        let cat = self.cats.iter().position(|(id, _)| *id == it.cat).map(|p| p as i32).unwrap_or(-1);
        let mut det: Vec<String> = Vec::new();
        if self.fonte == Fonte::Prints {
            if !it.tipo.is_empty() {
                det.push(it.tipo.clone());
            }
            if it.inferida {
                det.push("data deduzida do print anterior, confira".into());
            }
            if it.ja_lancado {
                det.push("já lançado? Há um lançamento com esta data e valor".into());
            }
        }
        if it.iof_cents > 0 {
            det.push(format!("+ IOF {}", rs(it.iof_cents)));
        }
        if it.sugerida && it.reinc.is_null() && !it.cat.is_empty() {
            det.push("categoria sugerida pelo tipo do movimento".into());
        }
        let pergunta = if it.pergunta {
            let h = &it.reinc;
            let (vezes, total) = (i64_de(&h["vezes"]), i64_de(&h["total"]));
            let de = if total > vezes { format!(", de {total}") } else { String::new() };
            format!(
                "“{}” já apareceu {vezes}x em {}{de}. Usar a mesma categoria?",
                nome_limpo(&h["nome"]),
                self.cat_nome(s(&h["categoria"]))
            )
        } else {
            String::new()
        };
        let prints = self.fonte == Fonte::Prints;
        ItemRev {
            i: i as i32,
            sel: it.sel,
            data: if prints { it.data_txt.clone() } else { dia_mes(it.data.as_deref().unwrap_or("")) }.into(),
            nome: it.nome.clone().into(),
            valor: if prints { it.valor_txt.clone() } else { rs(it.valor_cents) }.into(),
            cat,
            detalhe: det.join(" · ").into(),
            alerta: it.ja_lancado,
            pergunta: pergunta.into(),
            entrada: it.entrada,
            inferida: it.inferida,
            sem_data: it.data.is_none(),
        }
    }

    fn assinaturas_criadas(&self) -> usize {
        self.rel["assinaturas"].as_array().map(|a| a.iter().filter(|x| s(&x["acao"]) == "criada").count()).unwrap_or(0)
    }
}

fn i64_de(v: &Value) -> i64 {
    i(v)
}

thread_local! {
    static IMP: RefCell<Importando> = RefCell::new(Importando::default());
}

// ----------------------------------------------------------------- arquivos

fn arquivo_pasta() -> Option<PathBuf> {
    arquivo_tema().map(|p| p.with_file_name("cliente-pasta"))
}

/// Seletor de arquivos do sistema (zenity, que fala com o portal do desktop).
/// Bloqueia: chamar fora do laço de eventos. `Ok(vazio)` é "cancelou".
fn escolher(titulo: &str, filtro: &str, varios: bool) -> Result<Vec<PathBuf>, String> {
    let inicio = arquivo_pasta()
        .and_then(|p| std::fs::read_to_string(p).ok())
        .map(|s| PathBuf::from(s.trim()))
        .filter(|p| p.is_dir())
        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join("Downloads")).filter(|p| p.is_dir()));
    let mut cmd = Command::new("zenity");
    cmd.args(["--file-selection", "--title", titulo, "--file-filter", filtro, "--file-filter", "Todos os arquivos | *"]);
    if varios {
        cmd.args(["--multiple", "--separator", "\n"]);
    }
    if let Some(p) = &inicio {
        cmd.arg("--filename").arg(format!("{}/", p.display()));
    }
    let saida = cmd
        .stderr(Stdio::null())
        .output()
        .map_err(|_| "Para escolher arquivos o cliente usa o zenity: instale o pacote zenity.".to_string())?;
    if !saida.status.success() {
        return Ok(Vec::new());
    }
    let escolhidos: Vec<PathBuf> =
        String::from_utf8_lossy(&saida.stdout).lines().filter(|l| !l.is_empty()).map(PathBuf::from).collect();
    if let (Some(pasta), Some(guardar)) = (escolhidos.first().and_then(|p| p.parent()), arquivo_pasta()) {
        let _ = std::fs::write(guardar, pasta.display().to_string());
    }
    Ok(escolhidos)
}

/// Ordem de nome "natural": print2 antes de print10.
fn chave_natural(p: &std::path::Path) -> Vec<(String, u64)> {
    let nome = p.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default();
    let mut partes = Vec::new();
    let (mut texto, mut numero) = (String::new(), String::new());
    for c in nome.chars() {
        if c.is_ascii_digit() {
            numero.push(c);
        } else {
            if !numero.is_empty() {
                partes.push((std::mem::take(&mut texto), numero.parse().unwrap_or(0)));
                numero.clear();
            }
            texto.push(c);
        }
    }
    partes.push((texto, numero.parse().unwrap_or(0)));
    partes
}

fn nome_arquivo(p: &std::path::Path) -> String {
    p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

// ------------------------------------------------------------- tela

fn global(app: &App) -> Importacao<'_> {
    app.global::<Importacao>()
}

/// Recria a lista inteira (mudou o filtro ou chegaram itens novos).
fn remontar(app: &App) {
    IMP.with(|imp| {
        let mut imp = imp.borrow_mut();
        let visiveis: Vec<usize> = (0..imp.itens.len()).filter(|&k| !imp.oculto(&imp.itens[k])).collect();
        let linhas: Vec<ItemRev> = visiveis.iter().map(|&k| imp.linha(k)).collect();
        let modelo = Rc::new(VecModel::from(linhas));
        global(app).set_itens(ModelRc::from(modelo.clone()));
        imp.visiveis = visiveis;
        imp.modelo = Some(modelo);
    });
    resumir(app);
}

/// Atualiza as linhas no lugar, sem recriar os campos que a pessoa edita.
fn refletir(app: &App, so: Option<usize>) {
    IMP.with(|imp| {
        let imp = imp.borrow();
        let Some(modelo) = &imp.modelo else { return };
        for (pos, &k) in imp.visiveis.iter().enumerate() {
            if so.is_none_or(|x| x == k) {
                modelo.set_row_data(pos, imp.linha(k));
            }
        }
    });
    resumir(app);
}

fn resumir(app: &App) {
    let g = global(app);
    IMP.with(|imp| {
        let imp = imp.borrow();
        let sel: Vec<&Item> = imp.itens.iter().filter(|it| it.sel && !imp.oculto(it)).collect();
        let n = sel.len();
        let sem_cat = sel.iter().filter(|it| it.cat.is_empty()).count();
        let prints = imp.fonte == Fonte::Prints;
        let a_conferir = if prints {
            sel.iter().filter(|it| it.data.is_none() || it.nome.trim().is_empty() || it.valor_cents <= 0).count()
        } else {
            0
        };
        let total: i64 = sel.iter().map(|it| it.valor_cents).sum();
        let criadas = imp.assinaturas_criadas();
        let fatura_nova = imp.rel["fatura"]["nova"].as_bool().unwrap_or(false);
        let plural = |k: usize, um: &str, varios: &str| if k == 1 { um.to_string() } else { varios.to_string() };

        let resumo = if n > 0 {
            let mut t = format!("{n} {} · {}", plural(n, "selecionada", "selecionadas"), rs(total));
            if sem_cat > 0 {
                t.push_str(&format!(" · {sem_cat} sem categoria"));
            }
            if a_conferir > 0 {
                t.push_str(&format!(" · {a_conferir} com data, nome ou valor a conferir"));
            }
            t
        } else if prints {
            "nenhuma linha selecionada".into()
        } else if criadas > 0 {
            "só as assinaturas serão lançadas".into()
        } else if fatura_nova {
            "só o total da fatura será guardado".into()
        } else if imp.fonte == Fonte::Pluggy {
            "nada novo · aplicar marca os já lançados com o banco".into()
        } else {
            "nada para importar".into()
        };
        let pode = if prints {
            n > 0 && sem_cat == 0 && a_conferir == 0
        } else {
            sem_cat == 0 && (n > 0 || criadas > 0 || fatura_nova || imp.fonte == Fonte::Pluggy)
        };
        g.set_resumo(resumo.into());
        g.set_pode_enviar(pode);
        g.set_tem_pergunta(sel.iter().any(|it| it.pergunta));
        g.set_botao(
            match (n, prints) {
                (0, true) => "Lançar".to_string(),
                (0, false) => "Aplicar".to_string(),
                (n, true) => format!("Lançar {n}"),
                (n, false) => format!("Importar {n}"),
            }
            .into(),
        );
        g.set_so_gastos(imp.so_gastos);
    });
}

fn abrir_caixa(app: &App, fonte: Fonte, titulo: &str, status: &str) -> u64 {
    let cats = categorias();
    let g = global(app);
    g.set_fonte(fonte.nome().into());
    g.set_titulo(titulo.into());
    g.set_status(status.into());
    g.set_erro("".into());
    g.set_lendo(true);
    g.set_enviando(false);
    g.set_categorias(modelo(cats.iter().map(|(_, n)| SharedString::from(n.as_str())).collect()));
    g.set_vazio(
        match fonte {
            Fonte::Pluggy => "Nenhum gasto novo nos bancos.",
            Fonte::Extrato => "Nenhum gasto novo neste arquivo.",
            Fonte::Prints => "Nenhuma transação encontrada nos prints.",
        }
        .into(),
    );
    let geracao = IMP.with(|imp| {
        let mut imp = imp.borrow_mut();
        let geracao = imp.geracao + 1;
        *imp = Importando { fonte, geracao, cats, so_gastos: true, ..Default::default() };
        geracao
    });
    remontar(app);
    g.set_aberta(true);
    geracao
}

fn vigente(geracao: u64) -> bool {
    IMP.with(|imp| imp.borrow().geracao == geracao)
}

fn falhou(app: &App, erro: &str) {
    let g = global(app);
    g.set_lendo(false);
    g.set_status("".into());
    g.set_erro(erro.into());
}

pub fn fechar(app: &App) {
    IMP.with(|imp| {
        let mut imp = imp.borrow_mut();
        let geracao = imp.geracao + 1;
        *imp = Importando { geracao, ..Default::default() };
    });
    let g = global(app);
    g.set_aberta(false);
    g.set_conflito_aberto(false);
    g.set_itens(modelo(Vec::new()));
    app.invoke_devolver_foco();
}

// --------------------------------------------------- extrato e bancos

fn item_do_relatorio(v: &Value, com_categoria: bool) -> Item {
    let reinc = v["reincidencia"].clone();
    let pergunta = reinc.is_object();
    Item {
        chave: s(&v["chave"]).to_string(),
        data: Some(s(&v["data"]).to_string()),
        nome: nome_limpo(&v["nome"]),
        valor_cents: i(&v["valor_cents"]),
        iof_cents: i(&v["iof_cents"]),
        cat: if com_categoria && !pergunta { s(&v["categoria"]).to_string() } else { String::new() },
        sugerida: com_categoria && v["sugerida"].as_bool().unwrap_or(false),
        reinc,
        pergunta,
        sel: true,
        ..Default::default()
    }
}

fn status_relatorio(rel: &Value) -> String {
    let mut partes: Vec<String> = Vec::new();
    let n = |v: &Value| i(v);
    if s(&rel["formato"]) == "pluggy" {
        partes.push(format!("bancos de {} a {}: {} movimentos", dia_mes(s(&rel["desde"])), dia_mes(s(&rel["ate"])), n(&rel["lidos"])));
        if let Some(av) = rel["avisos"].as_array() {
            partes.extend(av.iter().filter_map(|a| a.as_str().map(str::to_string)));
        }
        if n(&rel["reconhecidos"]) > 0 {
            partes.push(format!("{} já estavam lançados", n(&rel["reconhecidos"])));
        }
        if let Some(d) = rel["descartados"].as_object() {
            for (m, x) in d {
                partes.push(format!("{} fora ({m}): {}", n(&x["n"]), rs(n(&x["total_cents"]))));
            }
        }
    } else {
        partes.push(format!("extrato {}: {} movimentos", s(&rel["formato"]), n(&rel["lidos"])));
    }
    let assin = rel["assinaturas"].as_array().cloned().unwrap_or_default();
    if !assin.is_empty() {
        partes.push(format!("{} assinaturas conferidas com as cadastradas", assin.len()));
    }
    let criadas = assin.iter().filter(|a| s(&a["acao"]) == "criada").count();
    if criadas > 0 {
        partes.push(format!("{criadas} assinatura{} a lançar", if criadas > 1 { "s" } else { "" }));
    }
    let difere: Vec<String> = assin
        .iter()
        .filter(|a| s(&a["acao"]) == "difere")
        .map(|a| {
            format!(
                "{} (fatura {} {}, lançado {} {})",
                s(&a["nome"]),
                dia_mes(s(&a["data"])),
                rs(n(&a["valor_cents"])),
                dia_mes(s(&a["no_banco"]["data"])),
                rs(n(&a["no_banco"]["valor_cents"]))
            )
        })
        .collect();
    if !difere.is_empty() {
        partes.push(format!("diferem do lançado e não serão alteradas: {}", difere.join(", ")));
    }
    let parcelas = rel["parcelas"].as_array().map(|a| a.len()).unwrap_or(0);
    if parcelas > 0 {
        partes.push(format!("{parcelas} parcelas ignoradas (não são gasto novo)"));
    }
    for (campo, texto) in [
        ("duplicados", "já lançados"),
        ("ignorados_entrada", "entradas ignoradas"),
        ("ignorados_fatura", "pagamentos de fatura ignorados"),
    ] {
        if n(&rel[campo]) > 0 {
            partes.push(format!("{} {texto}", n(&rel[campo])));
        }
    }
    for p in rel["pagamentos_fatura"].as_array().cloned().unwrap_or_default() {
        partes.push(format!(
            "{} {} para {}: pagamento da fatura de {} ({}), não será lançado",
            dia_mes(s(&p["data"])),
            rs(n(&p["valor_cents"])),
            s(&p["nome"]),
            dia_mes(s(&p["vencimento"])),
            rs(n(&p["total_cents"]))
        ));
    }
    if rel["fatura"].is_object() {
        partes.push(format!(
            "fatura com vencimento em {}: {}",
            dia_mes(s(&rel["fatura"]["vencimento"])),
            rs(n(&rel["fatura"]["total_cents"]))
        ));
    }
    partes.join(" · ")
}

fn rota(fonte: Fonte, acao: &str) -> String {
    match fonte {
        Fonte::Pluggy => format!("/api/pluggy/{acao}"),
        _ => format!("/api/extrato/{acao}"),
    }
}

fn espera(fonte: Fonte) -> Duration {
    Duration::from_secs(if fonte == Fonte::Pluggy { 240 } else { 120 })
}

fn corpo_base(fonte: Fonte, arquivo: &Option<(String, String)>) -> Value {
    let mut c = json!({ "mes": mes_aberto() });
    if let (Fonte::Extrato, Some((nome, dados))) = (fonte, arquivo) {
        c["nome"] = json!(nome);
        c["dados"] = json!(dados);
    }
    c
}

fn ler_relatorio(app: &App, fonte: Fonte, geracao: u64) {
    let arquivo = IMP.with(|imp| imp.borrow().arquivo.clone());
    let corpo = corpo_base(fonte, &arquivo);
    let fraca = app.as_weak();
    std::thread::spawn(move || {
        let r = enviar_com("POST", &rota(fonte, "ler"), corpo, espera(fonte));
        let _ = fraca.upgrade_in_event_loop(move |app| {
            if !vigente(geracao) {
                return;
            }
            let v = match r {
                Ok(v) => v,
                Err(e) => return falhou(&app, &e),
            };
            let rel = v["relatorio"].clone();
            let mut itens: Vec<Item> = rel["novos"]
                .as_array()
                .into_iter()
                .flatten()
                .map(|x| item_do_relatorio(x, true))
                .chain(rel["sem_categoria"].as_array().into_iter().flatten().map(|x| item_do_relatorio(x, false)))
                .collect();
            itens.sort_by(|a, b| b.data.cmp(&a.data));
            let g = global(&app);
            g.set_status(status_relatorio(&rel).into());
            g.set_lendo(false);
            IMP.with(|imp| {
                let mut imp = imp.borrow_mut();
                imp.itens = itens;
                imp.rel = rel;
            });
            remontar(&app);
        });
    });
}

pub fn bancos(app: &App) {
    let geracao = abrir_caixa(app, Fonte::Pluggy, "Sincronizar com os bancos", "buscando nos bancos (Meu Pluggy)…");
    ler_relatorio(app, Fonte::Pluggy, geracao);
}

pub fn extrato(app: &App) {
    let fraca = app.as_weak();
    std::thread::spawn(move || {
        let escolha = escolher("Importar extrato", "Extratos (.csv, .pdf) | *.csv *.CSV *.pdf *.PDF", false);
        let lido = escolha.and_then(|v| match v.first() {
            None => Ok(None),
            Some(p) => std::fs::read(p)
                .map(|bytes| Some((nome_arquivo(p), base64(&bytes))))
                .map_err(|e| format!("não consegui ler {}: {e}", p.display())),
        });
        let _ = fraca.upgrade_in_event_loop(move |app| match lido {
            Ok(None) => {}
            Err(e) => avisar(&app, &e),
            Ok(Some((nome, dados))) => {
                let geracao = abrir_caixa(&app, Fonte::Extrato, &format!("Importar {nome}"), "lendo o arquivo…");
                IMP.with(|imp| imp.borrow_mut().arquivo = Some((nome, dados)));
                ler_relatorio(&app, Fonte::Extrato, geracao);
            }
        });
    });
}

fn aplicar_relatorio(app: &App) {
    let (fonte, corpo) = IMP.with(|imp| {
        let imp = imp.borrow();
        let mut categorias = serde_json::Map::new();
        let mut ignorar = Vec::new();
        for it in &imp.itens {
            if it.sel {
                if !it.cat.is_empty() {
                    categorias.insert(it.chave.clone(), json!(it.cat));
                }
            } else {
                ignorar.push(json!(it.chave));
            }
        }
        let mut c = corpo_base(imp.fonte, &imp.arquivo);
        c["categorias"] = Value::Object(categorias);
        c["ignorar"] = Value::Array(ignorar);
        (imp.fonte, c)
    });
    global(app).set_enviando(true);
    global(app).set_erro("".into());
    alterar_com(app, "POST", rota(fonte, "aplicar"), corpo, espera(fonte), |app, r| {
        global(app).set_enviando(false);
        match r {
            Err(e) => global(app).set_erro(e.into()),
            Ok(v) => {
                let rel = &v["relatorio"];
                let inseridos = i(&rel["inseridos"]);
                let criadas = rel["assinaturas"].as_array().map(|a| a.iter().filter(|x| s(&x["acao"]) == "criada").count()).unwrap_or(0);
                let mut partes = Vec::new();
                if inseridos > 0 {
                    partes.push(format!("{inseridos} gasto{0} lançado{0}", if inseridos > 1 { "s" } else { "" }));
                }
                if criadas > 0 {
                    partes.push(format!("{criadas} assinatura{0} lançada{0}", if criadas > 1 { "s" } else { "" }));
                }
                let texto = if !partes.is_empty() {
                    partes.join(" · ")
                } else if rel["fatura"]["nova"].as_bool().unwrap_or(false) {
                    "Total da fatura guardado".into()
                } else {
                    "Nada novo".into()
                };
                fechar(app);
                avisar(app, &format!("{texto}."));
            }
        }
    });
}

// ------------------------------------------------------------ prints

pub fn prints(app: &App) {
    let fraca = app.as_weak();
    std::thread::spawn(move || {
        let escolha = escolher("Importar prints do banco", "Imagens | *.png *.jpg *.jpeg *.webp *.PNG *.JPG *.JPEG", true);
        let _ = fraca.upgrade_in_event_loop(move |app| match escolha {
            Err(e) => avisar(&app, &e),
            Ok(v) if v.is_empty() => {}
            Ok(mut arquivos) => {
                arquivos.sort_by_key(|p| chave_natural(p));
                let n = arquivos.len();
                let geracao = abrir_caixa(&app, Fonte::Prints, "Importar prints", &progresso(0, n));
                ler_prints(&app, arquivos, geracao);
            }
        });
    });
}

fn progresso(feitos: usize, n: usize) -> String {
    format!("lendo os prints… {feitos}/{n} (leva uns segundos cada)")
}

fn ler_prints(app: &App, arquivos: Vec<PathBuf>, geracao: u64) {
    let fraca = app.as_weak();
    std::thread::spawn(move || {
        let n = arquivos.len();
        let listas: Mutex<Vec<Value>> = Mutex::new(vec![json!([]); n]);
        let falhas: Mutex<Vec<String>> = Mutex::new(Vec::new());
        let (proximo, feitos) = (AtomicUsize::new(0), AtomicUsize::new(0));
        // Três de cada vez, como o painel web: o OCR é o gargalo.
        std::thread::scope(|escopo| {
            let (arquivos, listas, falhas, proximo, feitos) = (&arquivos, &listas, &falhas, &proximo, &feitos);
            for _ in 0..n.min(3) {
                let fraca = fraca.clone();
                escopo.spawn(move || loop {
                    let k = proximo.fetch_add(1, Ordering::SeqCst);
                    if k >= n {
                        break;
                    }
                    let nome = nome_arquivo(&arquivos[k]);
                    let r = std::fs::read(&arquivos[k]).map_err(|e| e.to_string()).and_then(|bytes| {
                        enviar_com(
                            "POST",
                            "/api/print/ler",
                            json!({ "imagem": base64(&bytes), "nome": nome }),
                            Duration::from_secs(180),
                        )
                    });
                    match r {
                        Ok(v) => listas.lock().unwrap()[k] = v["itens"].clone(),
                        Err(e) => falhas.lock().unwrap().push(format!("{nome}: {e}")),
                    }
                    let f = feitos.fetch_add(1, Ordering::SeqCst) + 1;
                    let _ = fraca.upgrade_in_event_loop(move |app| {
                        if vigente(geracao) {
                            global(&app).set_status(progresso(f, n).into());
                        }
                    });
                });
            }
        });
        let listas = listas.into_inner().unwrap();
        let falhas = falhas.into_inner().unwrap();
        let r = enviar_com("POST", "/api/print/mesclar", json!({ "listas": listas }), Duration::from_secs(60));
        let _ = fraca.upgrade_in_event_loop(move |app| {
            if !vigente(geracao) {
                return;
            }
            let v = match r {
                Ok(v) => v,
                Err(e) => return falhou(&app, &e),
            };
            let itens: Vec<Item> = v["itens"]
                .as_array()
                .into_iter()
                .flatten()
                .map(|x| {
                    let data = x["data"].as_str().filter(|d| !d.is_empty()).map(str::to_string);
                    let reinc = x["reincidencia"].clone();
                    let valor = i(&x["valor_cents"]);
                    Item {
                        data_txt: data.as_deref().map(data_br).unwrap_or_default(),
                        data,
                        nome: s(&x["nome"]).to_string(),
                        tipo: s(&x["tipo"]).to_string(),
                        valor_cents: valor,
                        valor_txt: num(valor),
                        sel: x["marcado"].as_bool().unwrap_or(false),
                        pergunta: reinc.is_object(),
                        reinc,
                        entrada: x["entrada"].as_bool().unwrap_or(false),
                        ja_lancado: x["ja_lancado"].as_bool().unwrap_or(false),
                        inferida: x["data_inferida"].as_bool().unwrap_or(false),
                        ..Default::default()
                    }
                })
                .collect();
            let g = global(&app);
            let mut status = format!("{} transações em {n} print{}", itens.len(), if n > 1 { "s" } else { "" });
            if !falhas.is_empty() {
                status.push_str(&format!(" · {} sem leitura", falhas.len()));
                g.set_erro(falhas.join(" | ").into());
            }
            g.set_status(status.into());
            g.set_lendo(false);
            IMP.with(|imp| imp.borrow_mut().itens = itens);
            remontar(&app);
        });
    });
}

fn enviar_prints(app: &App, resolucao: Option<String>) {
    let itens: Vec<Value> = IMP.with(|imp| {
        let imp = imp.borrow();
        imp.itens
            .iter()
            .filter(|it| it.sel && !imp.oculto(it))
            .map(|it| json!({ "data": it.data, "nome": it.nome.trim(), "valor_cents": it.valor_cents, "categoria": it.cat }))
            .collect()
    });
    let mut corpo = json!({ "itens": itens, "mes": mes_aberto() });
    if let Some(r) = resolucao {
        corpo["resolucao"] = json!(r);
    }
    let g = global(app);
    g.set_enviando(true);
    g.set_erro("".into());
    let fraca = app.as_weak();
    std::thread::spawn(move || {
        let r = chamar("POST", "/api/print/confirmar", corpo, Duration::from_secs(60));
        let _ = fraca.upgrade_in_event_loop(move |app| {
            let g = global(&app);
            g.set_enviando(false);
            let (codigo, v) = match r {
                Ok(x) => x,
                Err(e) => return g.set_erro(e.into()),
            };
            if let Some(conf) = v["conflitos"].as_array() {
                // O servidor não gravou nada: a pessoa decide e o envio se repete.
                let n = conf.len();
                g.set_conflito_texto(
                    if n == 1 {
                        "Já existe um lançamento com a mesma data e valor. O que fazer?".to_string()
                    } else {
                        format!("{n} linhas têm a mesma data e valor de lançamentos que já existem. A escolha vale para todas.")
                    }
                    .into(),
                );
                g.set_conflitos(modelo(
                    conf.iter()
                        .map(|c| Conflito {
                            data: dia_mes(s(&c["data"])).into(),
                            nome: s(&c["nome"]).into(),
                            existente: s(&c["existente"]).into(),
                            valor: rs(i(&c["valor_cents"])).into(),
                        })
                        .collect(),
                ));
                g.set_conflito_aberto(true);
                return;
            }
            if codigo >= 400 || v["ok"].as_bool() != Some(true) {
                return g.set_erro(v["erro"].as_str().unwrap_or("não deu para lançar").into());
            }
            if v["estado"].is_object() {
                SESSAO.with(|ss| ss.borrow_mut().mes = v["estado"]["mes"]["rotulo"].as_str().map(str::to_string));
                aplicar(&app, v["estado"].clone());
            }
            let sub = i(&v["substituidos"]);
            let novos = i(&v["n"]) - sub;
            let mut partes = Vec::new();
            if novos > 0 {
                partes.push(format!("{novos} lançado{}", if novos > 1 { "s" } else { "" }));
            }
            if sub > 0 {
                partes.push(format!("{sub} substituído{}", if sub > 1 { "s" } else { "" }));
            }
            fechar(&app);
            avisar(&app, &format!("{}.", if partes.is_empty() { "Nada lançado".into() } else { partes.join(" · ") }));
        });
    });
}

// ------------------------------------------------------------ ligação

fn responder_historico(imp: &mut Importando, k: usize, sim: bool) {
    let nome = imp.itens[k].nome.trim().to_lowercase();
    for it in imp.itens.iter_mut().filter(|it| it.pergunta && it.nome.trim().to_lowercase() == nome) {
        it.pergunta = false;
        if sim {
            it.cat = s(&it.reinc["categoria"]).to_string();
        }
    }
}

pub fn ligar(app: &App) {
    let g = global(app);
    let fraca = app.as_weak();
    g.on_marcar({
        let fraca = fraca.clone();
        move |k| {
            IMP.with(|imp| {
                if let Some(it) = imp.borrow_mut().itens.get_mut(k as usize) {
                    it.sel = !it.sel;
                }
            });
            refletir(&fraca.unwrap(), Some(k as usize));
        }
    });
    g.on_categoria({
        let fraca = fraca.clone();
        move |k, c| {
            IMP.with(|imp| {
                let mut imp = imp.borrow_mut();
                let id = imp.cats.get(c as usize).map(|(id, _)| id.clone()).unwrap_or_default();
                if let Some(it) = imp.itens.get_mut(k as usize) {
                    it.cat = id;
                    it.pergunta = false;
                }
            });
            refletir(&fraca.unwrap(), Some(k as usize));
        }
    });
    g.on_historico({
        let fraca = fraca.clone();
        move |k, sim| {
            IMP.with(|imp| responder_historico(&mut imp.borrow_mut(), k as usize, sim));
            refletir(&fraca.unwrap(), None);
        }
    });
    g.on_sim_todos({
        let fraca = fraca.clone();
        move || {
            IMP.with(|imp| {
                let mut imp = imp.borrow_mut();
                let alvo: Vec<usize> = (0..imp.itens.len())
                    .filter(|&k| imp.itens[k].pergunta && imp.itens[k].sel && !imp.oculto(&imp.itens[k]))
                    .collect();
                for k in alvo {
                    let it = &mut imp.itens[k];
                    it.pergunta = false;
                    it.cat = s(&it.reinc["categoria"]).to_string();
                }
            });
            refletir(&fraca.unwrap(), None);
        }
    });
    g.on_cat_todos({
        let fraca = fraca.clone();
        move |c| {
            IMP.with(|imp| {
                let mut imp = imp.borrow_mut();
                let Some(id) = imp.cats.get(c as usize).map(|(id, _)| id.clone()) else { return };
                let alvo: Vec<usize> = (0..imp.itens.len())
                    .filter(|&k| imp.itens[k].sel && imp.itens[k].cat.is_empty() && !imp.oculto(&imp.itens[k]))
                    .collect();
                for k in alvo {
                    imp.itens[k].cat = id.clone();
                    imp.itens[k].pergunta = false;
                }
            });
            refletir(&fraca.unwrap(), None);
        }
    });
    g.on_editar({
        let fraca = fraca.clone();
        move |k, campo, texto| {
            IMP.with(|imp| {
                let mut imp = imp.borrow_mut();
                let Some(it) = imp.itens.get_mut(k as usize) else { return };
                match campo.as_str() {
                    "nome" => it.nome = texto.to_string(),
                    "data" => {
                        it.data_txt = texto.to_string();
                        it.data = data_iso(&texto);
                        it.inferida = false;
                    }
                    "valor" => {
                        it.valor_txt = texto.to_string();
                        it.valor_cents = ler_valor(&texto).unwrap_or(0);
                    }
                    _ => {}
                }
            });
            refletir(&fraca.unwrap(), Some(k as usize));
        }
    });
    g.on_alternar_gastos({
        let fraca = fraca.clone();
        move || {
            IMP.with(|imp| {
                let mut imp = imp.borrow_mut();
                imp.so_gastos = !imp.so_gastos;
            });
            remontar(&fraca.unwrap());
        }
    });
    g.on_confirmar({
        let fraca = fraca.clone();
        move || {
            let app = fraca.unwrap();
            if IMP.with(|imp| imp.borrow().fonte) == Fonte::Prints {
                enviar_prints(&app, None);
            } else {
                aplicar_relatorio(&app);
            }
        }
    });
    g.on_resolver({
        let fraca = fraca.clone();
        move |r| {
            let app = fraca.unwrap();
            global(&app).set_conflito_aberto(false);
            if !r.is_empty() {
                enviar_prints(&app, Some(r.to_string()));
            }
        }
    });
    g.on_fechar(move || fechar(&fraca.unwrap()));
}

/// `--captura … --caixa extrato:arquivo.csv`: só lê (não grava) e mostra a revisão.
pub fn captura_extrato(app: &App, caminho: &str) -> Result<(), String> {
    let p = PathBuf::from(caminho);
    let bytes = std::fs::read(&p).map_err(|e| e.to_string())?;
    abrir_caixa(app, Fonte::Extrato, &format!("Importar {}", nome_arquivo(&p)), "");
    IMP.with(|imp| imp.borrow_mut().arquivo = Some((nome_arquivo(&p), base64(&bytes))));
    let arquivo = IMP.with(|imp| imp.borrow().arquivo.clone());
    let v = enviar_com("POST", "/api/extrato/ler", corpo_base(Fonte::Extrato, &arquivo), Duration::from_secs(60))?;
    let rel = v["relatorio"].clone();
    let mut itens: Vec<Item> = rel["novos"].as_array().into_iter().flatten().map(|x| item_do_relatorio(x, true))
        .chain(rel["sem_categoria"].as_array().into_iter().flatten().map(|x| item_do_relatorio(x, false)))
        .collect();
    itens.sort_by(|a, b| b.data.cmp(&a.data));
    if let Some(it) = itens.first_mut() {
        it.pergunta = true;
        it.reinc = json!({ "nome": it.nome, "categoria": "lazer", "vezes": 4, "total": 5 });
    }
    global(app).set_status(status_relatorio(&rel).into());
    global(app).set_lendo(false);
    IMP.with(|imp| {
        let mut imp = imp.borrow_mut();
        imp.itens = itens;
        imp.rel = rel;
    });
    remontar(app);
    Ok(())
}

/// `--captura … --caixa prints`: linhas de exemplo, sem OCR.
pub fn captura_prints(app: &App) {
    abrir_caixa(app, Fonte::Prints, "Importar prints", "");
    let exemplo = |data: &str, nome: &str, tipo: &str, valor: i64, sel: bool, inferida: bool, ja: bool| Item {
        data: data_iso(data),
        data_txt: data.into(),
        nome: nome.into(),
        tipo: tipo.into(),
        valor_cents: valor,
        valor_txt: num(valor),
        sel,
        inferida,
        ja_lancado: ja,
        ..Default::default()
    };
    let itens = vec![
        exemplo("02/12/2026", "Padaria Aurora", "Pix enviado", 1850, true, false, false),
        exemplo("02/12/2026", "Mercado Central", "Compra no débito", 12790, true, true, false),
        exemplo("01/12/2026", "Farmácia Bem Estar", "Compra no débito", 4599, true, false, true),
        exemplo("", "Posto Ipiranga", "Compra no débito", 15000, true, false, false),
    ];
    global(app).set_status("4 transações em 2 prints".into());
    global(app).set_lendo(false);
    IMP.with(|imp| imp.borrow_mut().itens = itens);
    remontar(app);
}

#[cfg(test)]
mod testes {
    use super::*;

    #[test]
    fn ordem_natural() {
        let mut v: Vec<PathBuf> = ["print10.png", "print2.png", "print1.png"].iter().map(PathBuf::from).collect();
        v.sort_by_key(|p| chave_natural(p));
        let nomes: Vec<String> = v.iter().map(|p| nome_arquivo(p)).collect();
        assert_eq!(nomes, ["print1.png", "print2.png", "print10.png"]);
    }

    #[test]
    fn base64_confere() {
        assert_eq!(base64(b""), "");
        assert_eq!(base64(b"f"), "Zg==");
        assert_eq!(base64(b"fo"), "Zm8=");
        assert_eq!(base64(b"foo"), "Zm9v");
        assert_eq!(base64(b"foobar"), "Zm9vYmFy");
    }

    #[test]
    fn datas_e_valores() {
        assert_eq!(data_iso("19/11/2026").as_deref(), Some("2026-11-19"));
        assert_eq!(data_iso("29/02/27"), None);
        assert_eq!(data_iso("31/04/2026"), None);
        assert_eq!(data_br("2026-11-19"), "19/11/2026");
        assert_eq!(ler_valor("1.234,56"), Some(123456));
        assert_eq!(ler_valor("R$ 18,5"), Some(1850));
        assert_eq!(ler_valor("abc"), None);
        assert_eq!(num(123456), "1.234,56");
        assert_eq!(rs(-5), "−R$\u{a0}0,05");
    }
}
