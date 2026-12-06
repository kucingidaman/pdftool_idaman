//! Jendela aplikasi (Tauri). Logika konversi ada di crate `pdftool-core`.
//!
//! Argumen:
//! - `--selftest [folder]`: uji semua konversi tanpa jendela (dipakai CI).
//! - `--guitest <folder>`: buka jendela dan jalankan skrip uji di tampilan (ui/guitest.js).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::Arc;
use std::time::Instant;

use pdftool_core::plan::{self, Entry, Request};
use pdftool_core::{i18n, office, run_job, Ctx, Job, Lang};
use serde::Serialize;
use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager, State, WindowEvent};
use tauri_plugin_dialog::DialogExt;

struct App {
    lang: Lang,
    settings_path: PathBuf,
    cancel: Arc<AtomicBool>,
    running: Arc<AtomicBool>,
    guitest: Option<PathBuf>,
    /// Konfirmasi keluar saat proses berjalan sudah dijawab "ya".
    quitting: AtomicBool,
    /// Fase uji GUI (naik setiap kali tampilan dimuat ulang).
    phase: AtomicU32,
}

fn read_settings(path: &Path) -> Value {
    std::fs::read_to_string(path).ok().and_then(|s| serde_json::from_str(&s).ok()).filter(Value::is_object).unwrap_or_else(|| json!({}))
}

fn write_settings(path: &Path, v: &Value) -> Result<(), String> {
    if let Some(p) = path.parent() {
        std::fs::create_dir_all(p).map_err(|e| e.to_string())?;
    }
    let tmp = path.with_extension("json.tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(v).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, path).map_err(|e| e.to_string())
}

#[derive(Serialize)]
struct Init {
    lang: &'static str,
    strings: std::collections::HashMap<String, String>,
    settings: Value,
    office_available: bool,
    is_windows: bool,
    is_mac: bool,
    version: &'static str,
    cpus: usize,
    guitest: Option<PathBuf>,
}

#[tauri::command]
fn init(app: State<'_, App>) -> Init {
    Init {
        lang: app.lang.code(),
        strings: i18n::strings(app.lang),
        settings: read_settings(&app.settings_path),
        office_available: office::backend_available(),
        is_windows: cfg!(windows),
        is_mac: cfg!(target_os = "macos"),
        version: env!("CARGO_PKG_VERSION"),
        cpus: std::thread::available_parallelism().map(|n| n.get()).unwrap_or(2),
        guitest: app.guitest.clone(),
    }
}

/// Ukuran jendela (logis) untuk disimpan di pengaturan.
fn window_size(win: &tauri::Window) -> Option<Value> {
    let size = win.inner_size().ok()?.to_logical::<f64>(win.scale_factor().ok()?);
    Some(json!({ "w": size.width.round(), "h": size.height.round() }))
}

/// Simpan pengaturan dari tampilan. Ukuran jendela yang tersimpan dipertahankan.
#[tauri::command]
fn save_settings(app: State<'_, App>, settings: Value) -> Result<(), String> {
    let mut v = settings;
    if let (Some(obj), Some(win)) = (v.as_object_mut(), read_settings(&app.settings_path).get("window").cloned()) {
        obj.insert("window".into(), win);
    }
    write_settings(&app.settings_path, &v)
}

#[tauri::command]
fn scan(paths: Vec<PathBuf>) -> Vec<Entry> {
    plan::scan(&paths)
}

fn supported_exts() -> Vec<&'static str> {
    let mut v = vec!["pdf"];
    v.extend_from_slice(pdftool_core::IMAGE_EXTS);
    v.extend_from_slice(pdftool_core::OFFICE_EXTS);
    v
}

#[tauri::command]
async fn pick_files(handle: AppHandle, start: Option<PathBuf>) -> Vec<Entry> {
    let lang = handle.state::<App>().lang;
    let exts = supported_exts();
    let mut d = handle
        .dialog()
        .file()
        .set_title(i18n::tr(lang, "dlg_pick_files", &[]))
        .add_filter(i18n::tr(lang, "filter_supported", &[]), &exts)
        .add_filter(i18n::tr(lang, "filter_all", &[]), &["*"]);
    if let Some(s) = start.filter(|s| s.is_dir()) {
        d = d.set_directory(s);
    }
    let picked = d.blocking_pick_files().unwrap_or_default();
    let paths: Vec<PathBuf> = picked.into_iter().filter_map(|p| p.into_path().ok()).collect();
    plan::scan(&paths)
}

/// `purpose`: "input" (folder untuk dipindai) atau "output".
#[tauri::command]
async fn pick_folder(handle: AppHandle, purpose: String, start: Option<PathBuf>) -> Option<PathBuf> {
    let lang = handle.state::<App>().lang;
    let title = if purpose == "output" { "dlg_pick_output" } else { "dlg_pick_folder" };
    let mut d = handle.dialog().file().set_title(i18n::tr(lang, title, &[]));
    if let Some(s) = start.filter(|s| s.is_dir()) {
        d = d.set_directory(s);
    }
    d.blocking_pick_folder().and_then(|p| p.into_path().ok())
}

#[derive(Serialize)]
struct Prepared {
    jobs: usize,
    base_output: Option<PathBuf>,
}

#[derive(Serialize, Clone)]
struct JobEvent {
    ok: bool,
    text: String,
}

#[derive(Serialize, Clone)]
struct DoneEvent {
    ok: usize,
    fail: usize,
    secs: f64,
    cancelled: bool,
}

/// Susun dan jalankan job di latar belakang. Progres dikirim lewat event `job` dan `done`.
#[tauri::command]
fn start(handle: AppHandle, app: State<'_, App>, req: Request, workers: usize) -> Result<Prepared, String> {
    if app.running.swap(true, Ordering::SeqCst) {
        return Err("busy".into());
    }
    let jobs: Vec<Job> = plan::build_jobs(&req, office::backend_available());
    let base = plan::base_output(&req);
    if jobs.is_empty() {
        app.running.store(false, Ordering::SeqCst);
        return Ok(Prepared { jobs: 0, base_output: base });
    }
    if let Some(b) = &base {
        if let Err(e) = std::fs::create_dir_all(b) {
            app.running.store(false, Ordering::SeqCst);
            return Err(i18n::tr(app.lang, "out_err", &[("err", e.to_string())]));
        }
    }
    let n = jobs.len();
    let lang = app.lang;
    let cancel = app.cancel.clone();
    let running = app.running.clone();
    cancel.store(false, Ordering::SeqCst);
    let workers = workers.clamp(1, n.max(1));
    std::thread::spawn(move || {
        let t0 = Instant::now();
        let ok = std::sync::atomic::AtomicUsize::new(0);
        let fail = std::sync::atomic::AtomicUsize::new(0);
        let pool = rayon::ThreadPoolBuilder::new().num_threads(workers).build();
        let work = || {
            use rayon::prelude::*;
            jobs.par_iter().with_max_len(1).for_each(|job| {
                if cancel.load(Ordering::Relaxed) {
                    return;
                }
                let ctx = Ctx { lang, cancel: &cancel };
                let ev = match run_job(job, &ctx) {
                    Ok(msg) => {
                        ok.fetch_add(1, Ordering::Relaxed);
                        JobEvent { ok: true, text: i18n::tr(lang, "log_ok", &[("msg", msg)]) }
                    }
                    Err(e) => {
                        if cancel.load(Ordering::Relaxed) {
                            return;
                        }
                        fail.fetch_add(1, Ordering::Relaxed);
                        JobEvent { ok: false, text: i18n::tr(lang, "log_fail", &[("name", job.display_name()), ("err", e.to_string())]) }
                    }
                };
                let _ = handle.emit("job", ev);
            });
        };
        match pool {
            Ok(p) => p.install(work),
            Err(_) => work(),
        }
        running.store(false, Ordering::SeqCst);
        let _ = handle.emit(
            "done",
            DoneEvent {
                ok: ok.load(Ordering::Relaxed),
                fail: fail.load(Ordering::Relaxed),
                secs: t0.elapsed().as_secs_f64(),
                cancelled: cancel.load(Ordering::Relaxed),
            },
        );
    });
    Ok(Prepared { jobs: n, base_output: base })
}

#[tauri::command]
fn cancel(app: State<'_, App>) {
    app.cancel.store(true, Ordering::SeqCst);
}

/// Batalkan proses lalu tutup (setelah pengguna menjawab "ya").
#[tauri::command]
fn quit(handle: AppHandle, app: State<'_, App>) {
    app.quitting.store(true, Ordering::SeqCst);
    app.cancel.store(true, Ordering::SeqCst);
    if let Some(w) = handle.get_webview_window("main") {
        let _ = w.close();
    }
}

#[tauri::command]
fn open_folder(path: PathBuf) -> Result<(), String> {
    if !path.is_dir() {
        return Err(format!("{} not found", path.display()));
    }
    let program = if cfg!(windows) {
        "explorer"
    } else if cfg!(target_os = "macos") {
        "open"
    } else {
        "xdg-open"
    };
    std::process::Command::new(program).arg(&path).spawn().map(|_| ()).map_err(|e| e.to_string())
}

// ---------------------------------------------------------------- uji GUI

#[derive(Serialize)]
struct GuiFixtures {
    files: Vec<PathBuf>,
    output_parent: PathBuf,
}

/// Buat 4 PDF berlabel (A–D) untuk skrip uji.
#[tauri::command]
fn guitest_fixtures(app: State<'_, App>) -> Result<GuiFixtures, String> {
    let dir = app.guitest.clone().ok_or("not in guitest mode")?;
    let src = dir.join("input");
    std::fs::create_dir_all(&src).map_err(|e| e.to_string())?;
    let mut files = Vec::new();
    for name in ["A", "B", "C", "D"] {
        let p = src.join(format!("{name}.pdf"));
        pdftool_core::selftest::text_pdf(&p, &[&format!("Halaman {name}")]).map_err(|e| e.to_string())?;
        files.push(p);
    }
    Ok(GuiFixtures { files, output_parent: dir.join("output") })
}

#[tauri::command]
fn guitest_page_texts(path: PathBuf) -> Result<Vec<String>, String> {
    pdftool_core::selftest::page_texts(&path).map_err(|e| e.to_string())
}

#[tauri::command]
fn guitest_log(app: State<'_, App>, line: String) {
    println!("{line}");
    if let Some(dir) = &app.guitest {
        use std::io::Write;
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(dir.join("guitest-log.txt")) {
            let _ = writeln!(f, "{line}");
        }
    }
}

/// Screenshot layar (jendela harus di depan). Gagal = hanya dicatat, bukan kegagalan uji.
#[tauri::command]
fn guitest_screenshot(app: State<'_, App>, name: String) -> Result<String, String> {
    let dir = app.guitest.clone().ok_or("not in guitest mode")?;
    let out = dir.join(format!("{name}.png"));
    let status = if cfg!(target_os = "macos") {
        std::process::Command::new("screencapture").arg("-x").arg(&out).status()
    } else if cfg!(windows) {
        let script = format!(
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; \
             $b=[System.Windows.Forms.SystemInformation]::VirtualScreen; \
             $bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; \
             $g=[System.Drawing.Graphics]::FromImage($bmp); \
             $g.CopyFromScreen($b.Left,$b.Top,0,0,$bmp.Size); \
             $bmp.Save('{}',[System.Drawing.Imaging.ImageFormat]::Png)",
            out.display().to_string().replace('\'', "''")
        );
        std::process::Command::new("powershell.exe").args(["-NoProfile", "-NonInteractive", "-Command", &script]).status()
    } else {
        return Err("screenshot not supported on this OS".into());
    };
    match status {
        Ok(s) if s.success() && out.exists() => Ok(out.display().to_string()),
        Ok(s) => Err(format!("screenshot exit {s}")),
        Err(e) => Err(e.to_string()),
    }
}

#[tauri::command]
fn guitest_phase(app: State<'_, App>) -> u32 {
    app.phase.fetch_add(1, Ordering::SeqCst)
}

#[tauri::command]
fn guitest_finish(handle: AppHandle, passed: bool) {
    handle.exit(if passed { 0 } else { 1 });
}

// ---------------------------------------------------------------- main

fn selftest(dir: Option<PathBuf>) -> i32 {
    let tmp = tempfile::Builder::new().prefix("pdftool_selftest_").tempdir();
    let dir = match (&dir, &tmp) {
        (Some(d), _) => d.clone(),
        (None, Ok(t)) => t.path().to_path_buf(),
        (None, Err(e)) => {
            eprintln!("selftest: {e}");
            return 1;
        }
    };
    let (ok, log) = pdftool_core::selftest::run(&dir.join("work"));
    let text = log.join("\n");
    println!("{text}");
    let _ = std::fs::write(dir.join("selftest-log.txt"), format!("{text}\n"));
    if ok {
        0
    } else {
        1
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let arg_after = |flag: &str| args.iter().position(|a| a == flag).and_then(|i| args.get(i + 1)).filter(|a| !a.starts_with("--")).map(PathBuf::from);
    if args.iter().any(|a| a == "--selftest") {
        std::process::exit(selftest(arg_after("--selftest")));
    }
    let guitest = if args.iter().any(|a| a == "--guitest") {
        let dir = arg_after("--guitest").unwrap_or_else(|| PathBuf::from("guitest-output"));
        let _ = std::fs::remove_dir_all(&dir);
        let _ = std::fs::create_dir_all(&dir);
        Some(std::path::absolute(&dir).unwrap_or(dir))
    } else {
        None
    };

    let lang = if guitest.is_some() { Lang::Id } else { Lang::detect(sys_locale::get_locale().as_deref()) };

    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            init,
            save_settings,
            scan,
            pick_files,
            pick_folder,
            start,
            cancel,
            quit,
            open_folder,
            guitest_fixtures,
            guitest_page_texts,
            guitest_log,
            guitest_screenshot,
            guitest_phase,
            guitest_finish
        ])
        .setup(move |app| {
            // Pengaturan uji disimpan terpisah agar tidak mengganggu pengaturan pengguna.
            let settings_path = match (&guitest, std::env::var_os("PDFTOOL_SETTINGS")) {
                (Some(dir), _) => dir.join("settings.json"),
                (None, Some(p)) => PathBuf::from(p),
                (None, None) => app.path().app_config_dir()?.join("settings.json"),
            };
            let settings = read_settings(&settings_path);
            if let Some(win) = app.get_webview_window("main") {
                win.set_title(&i18n::tr(lang, "app_name", &[]))?;
                let w = settings.pointer("/window/w").and_then(Value::as_f64);
                let h = settings.pointer("/window/h").and_then(Value::as_f64);
                if let (Some(w), Some(h)) = (w, h) {
                    if (760.0..=6000.0).contains(&w) && (640.0..=6000.0).contains(&h) {
                        let _ = win.set_size(tauri::LogicalSize::new(w, h));
                    }
                }
                let _ = win.center();
                win.show()?;
                let _ = win.set_focus();
            }
            app.manage(App {
                lang,
                settings_path,
                cancel: Arc::new(AtomicBool::new(false)),
                running: Arc::new(AtomicBool::new(false)),
                guitest: guitest.clone(),
                quitting: AtomicBool::new(false),
                phase: AtomicU32::new(0),
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                let app = window.state::<App>();
                if app.running.load(Ordering::SeqCst) && !app.quitting.load(Ordering::SeqCst) {
                    // Tampilan menanyakan konfirmasi lalu memanggil `quit`.
                    api.prevent_close();
                    let _ = window.emit("confirm-quit", ());
                    return;
                }
                let mut v = read_settings(&app.settings_path);
                if let (Some(obj), Some(size)) = (v.as_object_mut(), window_size(window)) {
                    obj.insert("window".into(), size);
                    let _ = write_settings(&app.settings_path, &v);
                }
            }
        })
        .run(tauri::generate_context!())
        .unwrap_or_else(|e| {
            eprintln!("error: {e}");
            std::process::exit(1);
        });
}
