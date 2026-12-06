//! Word/Excel/PowerPoint -> PDF.
//!
//! - Windows: Microsoft Office lewat COM (skrip PowerShell), kalau gagal LibreOffice.
//! - macOS/Linux: LibreOffice (soffice) headless, profil terpisah per job agar bisa paralel.

use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use crate::{paths, Ctx, Error, Result};

const TIMEOUT: Duration = Duration::from_secs(600);

pub fn find_soffice() -> Option<PathBuf> {
    if let Ok(p) = std::env::var("SOFFICE_PATH") {
        let p = PathBuf::from(p);
        if p.exists() {
            return Some(p);
        }
    }
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Some(path) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&path) {
            for name in ["soffice", "libreoffice", "soffice.exe"] {
                candidates.push(dir.join(name));
            }
        }
    }
    if cfg!(target_os = "macos") {
        candidates.push("/Applications/LibreOffice.app/Contents/MacOS/soffice".into());
        if let Some(home) = std::env::var_os("HOME") {
            candidates.push(PathBuf::from(home).join("Applications/LibreOffice.app/Contents/MacOS/soffice"));
        }
    } else if cfg!(windows) {
        for var in ["ProgramFiles", "ProgramFiles(x86)"] {
            if let Some(base) = std::env::var_os(var) {
                candidates.push(PathBuf::from(base).join("LibreOffice").join("program").join("soffice.exe"));
            }
        }
    } else {
        candidates.extend(["/usr/bin/soffice", "/usr/local/bin/soffice", "/opt/libreoffice/program/soffice"].map(PathBuf::from));
    }
    candidates.into_iter().find(|p| p.is_file())
}

/// Apakah ada aplikasi untuk Office -> PDF (dipakai tampilan untuk memberi peringatan).
pub fn backend_available() -> bool {
    find_soffice().is_some() || (cfg!(windows) && ms_office_installed())
}

#[cfg(windows)]
fn ms_office_installed() -> bool {
    // Word/Excel/PowerPoint terdaftar di registry sebagai ProgID COM.
    ["Word.Application", "Excel.Application", "PowerPoint.Application"].iter().any(|prog| {
        Command::new("reg")
            .args(["query", &format!("HKCR\\{prog}\\CLSID")])
            .creation_flags(0x0800_0000)
            .output()
            .map(|o| o.status.success())
            .unwrap_or(false)
    })
}

#[cfg(not(windows))]
fn ms_office_installed() -> bool {
    false
}

#[cfg(windows)]
use std::os::windows::process::CommandExt;

/// Jalankan perintah dengan batas waktu.
fn run_with_timeout(mut cmd: Command, ctx: &Ctx) -> Result<std::process::Output> {
    #[cfg(windows)]
    cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    cmd.stdin(std::process::Stdio::null());
    cmd.stdout(std::process::Stdio::piped());
    cmd.stderr(std::process::Stdio::piped());
    let mut child = cmd.spawn().map_err(|e| Error(e.to_string()))?;
    let start = std::time::Instant::now();
    loop {
        if let Some(_status) = child.try_wait().map_err(|e| Error(e.to_string()))? {
            return child.wait_with_output().map_err(|e| Error(e.to_string()));
        }
        if start.elapsed() > TIMEOUT {
            let _ = child.kill();
            return Err(ctx.err("err_lo_timeout", &[]));
        }
        if ctx.check_cancel().is_err() {
            let _ = child.kill();
            return Err(ctx.err("err_cancelled", &[]));
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

fn libreoffice(input: &Path, out: &Path, soffice: &Path, ctx: &Ctx) -> Result<()> {
    let tmp = tempfile::Builder::new().prefix("pdftool_lo_").tempdir().map_err(|e| Error(e.to_string()))?;
    let profile = tmp.path().join("profile");
    let out_dir = tmp.path().join("out");
    std::fs::create_dir_all(&out_dir).map_err(|e| Error(e.to_string()))?;
    let profile_url = file_url(&profile);
    let mut cmd = Command::new(soffice);
    cmd.arg(format!("-env:UserInstallation={profile_url}"))
        .args(["--headless", "--norestore", "--nolockcheck", "--nodefault", "--convert-to", "pdf", "--outdir"])
        .arg(&out_dir)
        .arg(input);
    let output = run_with_timeout(cmd, ctx)?;
    let produced = out_dir.join(format!("{}.pdf", paths::stem(input)));
    if !produced.exists() {
        let text = String::from_utf8_lossy(if output.stderr.is_empty() { &output.stdout } else { &output.stderr }).into_owned();
        let detail = text.lines().last().map(str::to_string).unwrap_or_else(|| format!("exit {:?}", output.status.code()));
        return Err(ctx.err("err_lo_failed", &[("detail", detail)]));
    }
    move_file(&produced, out).map_err(|e| ctx.err("err_write", &[("err", e.to_string())]))
}

fn move_file(from: &Path, to: &Path) -> std::io::Result<()> {
    if std::fs::rename(from, to).is_err() {
        std::fs::copy(from, to)?;
        std::fs::remove_file(from)?;
    }
    Ok(())
}

fn file_url(p: &Path) -> String {
    let s = p.to_string_lossy().replace('\\', "/");
    let encoded: String = s
        .chars()
        .map(|c| match c {
            ' ' => "%20".to_string(),
            '#' => "%23".to_string(),
            '%' => "%25".to_string(),
            c => c.to_string(),
        })
        .collect();
    if encoded.starts_with('/') {
        format!("file://{encoded}")
    } else {
        format!("file:///{encoded}")
    }
}

/// Skrip COM. Konstanta: Word 17 = PDF, Excel 0 = PDF, PowerPoint 32 = PDF.
#[cfg_attr(not(windows), allow(dead_code))]
const PS_SCRIPT: &str = r#"
param([string]$In, [string]$Out)
$ErrorActionPreference = 'Stop'
$ext = [IO.Path]::GetExtension($In).ToLower()
if ('.docx','.doc','.rtf','.odt' -contains $ext) {
  $app = New-Object -ComObject Word.Application
  $app.Visible = $false; $app.DisplayAlerts = 0
  try {
    $doc = $app.Documents.Open($In, $false, $true, $false)
    try { $doc.ExportAsFixedFormat($Out, 17, $false, 0, 0, 1, 1, 0, $true, $true, 1, $true) }
    finally { $doc.Close($false) }
  } finally { $app.Quit() }
} elseif ('.xlsx','.xls','.ods' -contains $ext) {
  $app = New-Object -ComObject Excel.Application
  $app.Visible = $false; $app.DisplayAlerts = $false
  try {
    $wb = $app.Workbooks.Open($In, 0, $true)
    try { $wb.ExportAsFixedFormat(0, $Out, 0) }
    finally { $wb.Close($false) }
  } finally { $app.Quit() }
} elseif ('.pptx','.ppt','.odp' -contains $ext) {
  $app = New-Object -ComObject PowerPoint.Application
  try {
    $pres = $app.Presentations.Open($In, -1, 0, 0)
    try { $pres.SaveAs($Out, 32) }
    finally { $pres.Close() }
  } finally { $app.Quit() }
} else { throw "Unsupported Office format: $ext" }
"#;

#[cfg(windows)]
fn ms_office(input: &Path, out: &Path, ctx: &Ctx) -> Result<()> {
    let dir = tempfile::Builder::new().prefix("pdftool_com_").tempdir().map_err(|e| Error(e.to_string()))?;
    let script = dir.path().join("convert.ps1");
    // BOM UTF-8 agar PowerShell 5 membaca skrip dengan benar.
    let mut bytes = vec![0xEF, 0xBB, 0xBF];
    bytes.extend_from_slice(PS_SCRIPT.as_bytes());
    std::fs::write(&script, bytes).map_err(|e| Error(e.to_string()))?;
    let mut cmd = Command::new("powershell.exe");
    cmd.args(["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"])
        .arg(&script)
        .arg("-In")
        .arg(input)
        .arg("-Out")
        .arg(out);
    let output = run_with_timeout(cmd, ctx)?;
    if output.status.success() && out.exists() {
        Ok(())
    } else {
        let err = String::from_utf8_lossy(&output.stderr);
        Err(Error(err.lines().find(|l| !l.trim().is_empty()).unwrap_or("COM error").trim().to_string()))
    }
}

pub fn office_to_pdf(input: &Path, out: &Path, ctx: &Ctx) -> Result<()> {
    let input = std::fs::canonicalize(input).map_err(|e| ctx.err("err_to_pdf", &[("name", e.to_string())]))?;
    if let Some(parent) = out.parent() {
        paths::ensure_dir(parent, ctx)?;
    }
    let out_abs = out.parent().and_then(|p| std::fs::canonicalize(p).ok()).map(|p| p.join(out.file_name().unwrap())).unwrap_or(out.to_path_buf());
    let input = plain(&input);
    let out_abs = plain(&out_abs);
    #[allow(unused_mut)]
    let mut errors: Vec<String> = Vec::new();
    #[cfg(windows)]
    match ms_office(&input, &out_abs, ctx) {
        Ok(()) => return Ok(()),
        Err(e) => errors.push(format!("MS Office: {e}")),
    }
    if let Some(soffice) = find_soffice() {
        return libreoffice(&input, &out_abs, &soffice, ctx);
    }
    errors.push(ctx.tr(if cfg!(windows) { "err_no_office" } else { "err_no_lo" }, &[]));
    Err(Error(errors.join("; ")))
}

/// canonicalize di Windows memberi `\\?\C:\...`; Office/LibreOffice tidak suka awalan itu.
fn plain(p: &Path) -> PathBuf {
    let s = p.to_string_lossy();
    PathBuf::from(s.strip_prefix(r"\\?\").unwrap_or(&s).to_string())
}
