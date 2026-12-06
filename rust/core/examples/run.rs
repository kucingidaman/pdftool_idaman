//! Jalankan satu job dari JSON: `cargo run -p pdftool-core --example run -- '<json>'`.
use std::sync::atomic::AtomicBool;

fn main() {
    let json = std::env::args().nth(1).expect("job JSON");
    let job: pdftool_core::Job = serde_json::from_str(&json).expect("valid job");
    let cancel = AtomicBool::new(false);
    let ctx = pdftool_core::Ctx { lang: pdftool_core::Lang::detect(None), cancel: &cancel };
    let t = std::time::Instant::now();
    match pdftool_core::run_job(&job, &ctx) {
        Ok(msg) => println!("{msg} ({:.2}s)", t.elapsed().as_secs_f64()),
        Err(e) => {
            eprintln!("error: {e}");
            std::process::exit(1);
        }
    }
}
