// Kompilasi shim/compress.c dengan header MuPDF dari source crate mupdf-sys.
use std::env;
use std::path::PathBuf;

const MUPDF_SYS_VERSION: &str = "0.8.0";

fn find_mupdf_include() -> PathBuf {
    if let Ok(p) = env::var("MUPDF_INCLUDE") {
        return PathBuf::from(p);
    }
    let cargo_home = env::var("CARGO_HOME").map(PathBuf::from).unwrap_or_else(|_| {
        let home = env::var("HOME").or_else(|_| env::var("USERPROFILE")).expect("HOME");
        PathBuf::from(home).join(".cargo")
    });
    let src = cargo_home.join("registry").join("src");
    let dir = format!("mupdf-sys-{MUPDF_SYS_VERSION}");
    if let Ok(entries) = std::fs::read_dir(&src) {
        for e in entries.flatten() {
            let cand = e.path().join(&dir).join("mupdf").join("include");
            if cand.join("mupdf").join("fitz.h").exists() {
                return cand;
            }
        }
    }
    panic!("MuPDF headers ({dir}) not found under {src:?}; set MUPDF_INCLUDE");
}

fn main() {
    println!("cargo:rerun-if-changed=shim/compress.c");
    println!("cargo:rerun-if-env-changed=MUPDF_INCLUDE");
    cc::Build::new()
        .file("shim/compress.c")
        .include(find_mupdf_include())
        .warnings(false)
        .compile("pdftool_shim");
}
