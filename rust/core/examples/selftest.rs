fn main() {
    let dir = std::path::PathBuf::from(std::env::args().nth(1).expect("dir"));
    let (ok, log) = pdftool_core::selftest::run(&dir);
    println!("{}", log.join("\n"));
    std::process::exit(if ok { 0 } else { 1 });
}
