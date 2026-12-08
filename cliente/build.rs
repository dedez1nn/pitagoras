//! Compila a interface. As fontes do design (Marcellus, Gilda Display e Jost)
//! são opcionais: se os .ttf estiverem em `fontes/`, entram embutidas no
//! binário; se não, a interface cai para fontes serifadas do sistema. Quem
//! decide é este script, que escreve `fontes.slint` no OUT_DIR.
use std::{env, fs, path::PathBuf};

fn main() {
    let raiz = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let dir_fontes = raiz.join("fontes");
    let out = PathBuf::from(env::var("OUT_DIR").unwrap());
    println!("cargo:rerun-if-changed=fontes");
    println!("cargo:rerun-if-changed=ui");

    let arquivos: Vec<PathBuf> = fs::read_dir(&dir_fontes)
        .map(|it| it.filter_map(|e| e.ok()).map(|e| e.path()).collect())
        .unwrap_or_default();
    let achar = |prefixo: &str| {
        arquivos.iter().find(|p| {
            let n = p.file_name().and_then(|n| n.to_str()).unwrap_or("");
            n.starts_with(prefixo) && (n.ends_with(".ttf") || n.ends_with(".otf"))
        })
    };

    let mut imports = String::new();
    let mut familia = |prefixo: &str, nome: &str, reserva: &str| match achar(prefixo) {
        Some(p) => {
            let caminho = p.display().to_string().replace('\\', "/");
            imports.push_str(&format!("import \"{caminho}\";\n"));
            nome.to_string()
        }
        None => reserva.to_string(),
    };
    let titulo = familia("Marcellus", "Marcellus", "Droid Serif");
    let valor = familia("GildaDisplay", "Gilda Display", "Droid Serif");
    let texto = familia("Jost", "Jost", "Adwaita Sans");

    fs::write(
        out.join("fontes.slint"),
        format!(
            "{imports}\nexport global Familias {{\n    out property <string> titulo: \"{titulo}\";\n    out property <string> valor: \"{valor}\";\n    out property <string> texto: \"{texto}\";\n}}\n"
        ),
    )
    .unwrap();

    let config = slint_build::CompilerConfiguration::new().with_include_paths(vec![out]);
    slint_build::compile_with_config("ui/app.slint", config).unwrap();
}
