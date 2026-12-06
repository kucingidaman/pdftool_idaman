//! Mesin konversi PDF & Office Converter (tanpa GUI).
//!
//! Pengganti `src/converters.py`. Semua fungsi aman dipanggil dari banyak thread:
//! setiap job membuka dokumen MuPDF-nya sendiri.

pub mod i18n;
pub mod image_conv;
pub mod office;
pub mod paths;
pub mod pdf;
pub mod plan;
pub mod pptx;
pub mod selftest;

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};

use serde::{Deserialize, Serialize};

pub use i18n::Lang;

/// Ekstensi input yang didukung, beserta jenisnya.
pub const IMAGE_EXTS: &[&str] = &["png", "jpg", "jpeg", "bmp", "gif", "tif", "tiff", "webp"];
pub const OFFICE_EXTS: &[&str] = &["docx", "doc", "xlsx", "xls", "pptx", "ppt", "odt", "ods", "odp", "rtf"];
pub const OUTPUT_FORMATS: &[&str] = &["png", "jpg", "pdf", "pptx"];

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Pdf,
    Image,
    Office,
    Unknown,
}

pub fn input_kind(path: &Path) -> Kind {
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .unwrap_or_default();
    if ext == "pdf" {
        Kind::Pdf
    } else if IMAGE_EXTS.contains(&ext.as_str()) {
        Kind::Image
    } else if OFFICE_EXTS.contains(&ext.as_str()) {
        Kind::Office
    } else {
        Kind::Unknown
    }
}

/// Format output yang bisa dibuat dari file ini.
pub fn compatible_outputs(path: &Path) -> &'static [&'static str] {
    match input_kind(path) {
        Kind::Pdf => &["png", "jpg", "pptx"],
        Kind::Image => &["pdf", "png", "jpg"],
        Kind::Office => &["pdf"],
        Kind::Unknown => &[],
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum CompressLevel {
    Lossless,
    #[default]
    Medium,
    High,
}

impl CompressLevel {
    /// (dpi ambang, dpi target, kualitas JPEG); None = tanpa resampling gambar.
    pub fn params(self) -> Option<(i32, i32, i32)> {
        match self {
            CompressLevel::Lossless => None,
            CompressLevel::Medium => Some((200, 150, 80)),
            CompressLevel::High => Some((120, 96, 65)),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "lowercase")]
pub enum Job {
    Convert {
        input: PathBuf,
        output_dir: PathBuf,
        format: String,
        dpi: u32,
        quality: u8,
    },
    Merge {
        inputs: Vec<PathBuf>,
        output_path: PathBuf,
    },
    Split {
        input: PathBuf,
        output_dir: PathBuf,
    },
    Compress {
        input: PathBuf,
        output_path: PathBuf,
        #[serde(default)]
        level: CompressLevel,
    },
}

impl Job {
    /// Nama yang ditampilkan di log kalau job gagal.
    pub fn display_name(&self) -> String {
        let p = match self {
            Job::Convert { input, .. } | Job::Split { input, .. } | Job::Compress { input, .. } => input,
            Job::Merge { output_path, .. } => output_path,
        };
        p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
    }

    /// Bobot kasar untuk urutan eksekusi: job berat (Office) duluan.
    pub fn weight(&self) -> u8 {
        match self {
            Job::Convert { format, input, .. } if input_kind(input) == Kind::Office || format == "pdf" => 0,
            Job::Merge { .. } => 1,
            Job::Convert { format, .. } if format == "pptx" => 2,
            _ => 3,
        }
    }
}

#[derive(Debug, thiserror::Error)]
#[error("{0}")]
pub struct Error(pub String);

pub type Result<T> = std::result::Result<T, Error>;

impl From<mupdf::Error> for Error {
    fn from(e: mupdf::Error) -> Self {
        Error(e.to_string())
    }
}

/// Konteks satu job: bahasa pesan dan tanda batal.
pub struct Ctx<'a> {
    pub lang: Lang,
    pub cancel: &'a AtomicBool,
}

impl Ctx<'_> {
    pub fn tr(&self, key: &str, args: &[(&str, String)]) -> String {
        i18n::tr(self.lang, key, args)
    }

    pub fn err(&self, key: &str, args: &[(&str, String)]) -> Error {
        Error(self.tr(key, args))
    }

    pub fn check_cancel(&self) -> Result<()> {
        if self.cancel.load(Ordering::Relaxed) {
            Err(self.err("err_cancelled", &[]))
        } else {
            Ok(())
        }
    }
}

/// Jalankan satu job. Mengembalikan pesan sukses untuk log.
pub fn run_job(job: &Job, ctx: &Ctx) -> Result<String> {
    ctx.check_cancel()?;
    match job {
        Job::Convert { input, output_dir, format, dpi, quality } => {
            let n = convert_file(input, output_dir, format, *dpi, *quality, ctx)?.len();
            Ok(ctx.tr("res_convert", &[("name", file_name(input)), ("fmt", format.to_uppercase()), ("n", n.to_string())]))
        }
        Job::Merge { inputs, output_path } => {
            pdf::merge(inputs, output_path, ctx)?;
            Ok(ctx.tr("res_merge", &[("n", inputs.len().to_string()), ("out", file_name(output_path))]))
        }
        Job::Split { input, output_dir } => {
            let n = pdf::split(input, output_dir, ctx)?.len();
            Ok(ctx.tr("res_split", &[("name", file_name(input)), ("n", n.to_string())]))
        }
        Job::Compress { input, output_path, level } => {
            let before = std::fs::metadata(input).map(|m| m.len()).unwrap_or(0);
            pdf::compress(input, output_path, *level, ctx)?;
            let after = std::fs::metadata(output_path).map(|m| m.len()).unwrap_or(0);
            let pct = if before > 0 { (1.0 - after as f64 / before as f64) * 100.0 } else { 0.0 };
            Ok(ctx.tr(
                "res_compress",
                &[
                    ("name", file_name(input)),
                    ("before", fmt_size(before)),
                    ("after", fmt_size(after)),
                    ("pct", format!("{:.0}", pct.max(0.0))),
                ],
            ))
        }
    }
}

pub fn convert_file(input: &Path, output_dir: &Path, format: &str, dpi: u32, quality: u8, ctx: &Ctx) -> Result<Vec<PathBuf>> {
    paths::ensure_dir(output_dir, ctx)?;
    let stem = paths::stem(input);
    match (input_kind(input), format) {
        (Kind::Pdf, "png" | "jpg") => pdf::to_images(input, output_dir, format, dpi, quality, ctx),
        (Kind::Pdf, "pptx") => {
            let out = paths::unique_path(output_dir, &format!("{stem}.pptx"));
            pptx::pdf_to_pptx(input, &out, dpi.min(200), ctx)?;
            Ok(vec![out])
        }
        (Kind::Image, "pdf") => {
            let out = paths::unique_path(output_dir, &format!("{stem}.pdf"));
            image_conv::image_to_pdf(input, &out, ctx)?;
            Ok(vec![out])
        }
        (Kind::Image, "png" | "jpg") => {
            let out = paths::unique_path(output_dir, &format!("{stem}.{format}"));
            image_conv::convert_image(input, &out, format, quality, ctx)?;
            Ok(vec![out])
        }
        (Kind::Office, "pdf") => {
            let out = paths::unique_path(output_dir, &format!("{stem}.pdf"));
            office::office_to_pdf(input, &out, ctx)?;
            Ok(vec![out])
        }
        _ => Err(ctx.err("err_unsupported", &[("name", file_name(input)), ("fmt", format.to_uppercase())])),
    }
}

pub fn file_name(p: &Path) -> String {
    p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

pub fn fmt_size(n: u64) -> String {
    let mut v = n as f64;
    for unit in ["B", "KB", "MB", "GB"] {
        if v < 1024.0 || unit == "GB" {
            return if unit == "B" { format!("{v:.0} {unit}") } else { format!("{v:.1} {unit}") };
        }
        v /= 1024.0;
    }
    format!("{n} B")
}
