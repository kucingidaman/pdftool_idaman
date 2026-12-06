//! Uji cepat tanpa jendela (`--selftest`) dan bahan uji untuk `--guitest`.
//!
//! Dipakai CI pada exe/app hasil build: semua konversi dijalankan paralel
//! seperti di aplikasi. Lolos = semua job berhasil dan hasilnya masuk akal.

use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;

use mupdf::pdf::PdfDocument;
use mupdf::{Document, TextPageFlags};
use rayon::prelude::*;

use crate::{office, paths, run_job, CompressLevel, Ctx, Job, Lang, Result};

/// PDF sederhana dengan teks (font Helvetica bawaan); MuPDF memperbaiki xref-nya lalu menyimpan ulang dengan rapi.
pub fn text_pdf(path: &Path, pages: &[&str]) -> Result<()> {
    let n = pages.len();
    let mut objs: Vec<String> = Vec::new();
    let kids: Vec<String> = (0..n).map(|i| format!("{} 0 R", 4 + i * 2)).collect();
    objs.push("<< /Type /Catalog /Pages 2 0 R >>".into());
    objs.push(format!("<< /Type /Pages /Count {n} /Kids [{}] >>", kids.join(" ")));
    objs.push("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>".into());
    for text in pages {
        let id = objs.len() + 1;
        objs.push(format!(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {} 0 R >>",
            id + 1
        ));
        let esc = text.replace('\\', "\\\\").replace('(', "\\(").replace(')', "\\)");
        let stream = format!("BT /F1 24 Tf 72 760 Td ({esc}) Tj ET 0.6 0.1 0.2 RG 4 w 72 600 450 120 re S");
        objs.push(format!("<< /Length {} >>\nstream\n{stream}\nendstream", stream.len()));
    }
    let mut pdf = String::from("%PDF-1.4\n");
    for (i, o) in objs.iter().enumerate() {
        pdf.push_str(&format!("{} 0 obj\n{o}\nendobj\n", i + 1));
    }
    pdf.push_str("trailer\n<< /Root 1 0 R >>\n%%EOF\n");
    let doc = PdfDocument::from_bytes(pdf.as_bytes())?;
    doc.save(paths::path_str(path, &dummy_ctx())?)?;
    Ok(())
}

fn dummy_ctx() -> Ctx<'static> {
    static NO: AtomicBool = AtomicBool::new(false);
    Ctx { lang: Lang::En, cancel: &NO }
}

/// Teks tiap halaman (dipangkas).
pub fn page_texts(path: &Path) -> Result<Vec<String>> {
    let doc = Document::open(paths::path_str(path, &dummy_ctx())?)?;
    (0..doc.page_count()?)
        .map(|i| Ok(doc.load_page(i)?.to_text_page(TextPageFlags::empty())?.to_text()?.trim().to_string()))
        .collect()
}

fn photo(w: u32, h: u32) -> image::RgbImage {
    let mut seed = 7u32;
    image::RgbImage::from_fn(w, h, |x, y| {
        seed = seed.wrapping_mul(1_103_515_245).wrapping_add(12345);
        let n = (seed >> 25) as u8 / 2;
        image::Rgb([(x * 255 / w) as u8 ^ n, (y * 255 / h) as u8, 128 ^ n])
    })
}

/// Jalankan semua konversi di `dir`. Mengembalikan (lolos, baris log).
pub fn run(dir: &Path) -> (bool, Vec<String>) {
    let mut log = Vec::new();
    let res = run_inner(dir, &mut log);
    if let Err(e) = &res {
        log.push(format!("FAIL setup: {e}"));
    }
    (res.unwrap_or(false), log)
}

fn run_inner(dir: &Path, log: &mut Vec<String>) -> Result<bool> {
    let ctx = dummy_ctx();
    paths::ensure_dir(dir, &ctx)?;
    let pdf = dir.join("sample.pdf");
    text_pdf(&pdf, &["Self test page 1", "Self test page 2"])?;
    let png = dir.join("sample.png");
    image::RgbaImage::from_pixel(120, 80, image::Rgba([0, 0, 255, 128]))
        .save(&png)
        .map_err(|e| crate::Error(e.to_string()))?;
    let jpg = dir.join("photo.jpg");
    // 1600x1000 px pada 600 DPI: halaman kecil, gambar tajam -> pasti diperkecil saat kompres.
    let ph = photo(1600, 1000);
    let mut enc = jpeg_encoder::Encoder::new_file(&jpg, 95).map_err(|e| crate::Error(e.to_string()))?;
    enc.set_density(jpeg_encoder::Density::Inch { x: 600, y: 600 });
    enc.encode(ph.as_raw(), 1600, 1000, jpeg_encoder::ColorType::Rgb).map_err(|e| crate::Error(e.to_string()))?;
    let out = dir.join("out");

    let conv = |input: &PathBuf, format: &str| Job::Convert {
        input: input.clone(),
        output_dir: out.clone(),
        format: format.into(),
        dpi: 72,
        quality: 85,
    };
    let mut jobs = vec![
        conv(&pdf, "png"),
        conv(&pdf, "jpg"),
        conv(&pdf, "pptx"),
        conv(&png, "pdf"),
        conv(&png, "jpg"),
        conv(&jpg, "png"),
        Job::Merge { inputs: vec![pdf.clone(), png.clone(), jpg.clone()], output_path: out.join("merged.pdf") },
        Job::Split { input: pdf.clone(), output_dir: out.clone() },
        Job::Compress { input: pdf.clone(), output_path: out.join("small.pdf"), level: CompressLevel::High },
    ];
    // Bahan uji kompres yang benar-benar berisi gambar besar.
    crate::image_conv::image_to_pdf(&jpg, &dir.join("photo.pdf"), &ctx)?;
    jobs.push(Job::Compress { input: dir.join("photo.pdf"), output_path: out.join("photo_small.pdf"), level: CompressLevel::Medium });

    let results: Vec<Result<String>> = jobs
        .par_iter()
        .map(|j| run_job(j, &ctx).map_err(|e| crate::Error(format!("{}: {e}", j.display_name()))))
        .collect();
    let mut ok = true;
    for r in &results {
        match r {
            Ok(m) => log.push(format!("OK   {m}")),
            Err(e) => {
                ok = false;
                log.push(format!("FAIL {e}"));
            }
        }
    }

    let mut check = |cond: bool, msg: String| {
        log.push(format!("{} {msg}", if cond { "OK  " } else { "FAIL" }));
        ok &= cond;
    };
    let texts = page_texts(&out.join("merged.pdf")).unwrap_or_default();
    check(
        texts.len() == 4 && texts[0] == "Self test page 1" && texts[1] == "Self test page 2",
        format!("merged.pdf: {} pages, text {:?}", texts.len(), texts.iter().take(2).collect::<Vec<_>>()),
    );
    let img = image::open(out.join("sample_page_01.png"));
    check(img.as_ref().map(|i| (i.width(), i.height())).ok() == Some((595, 842)), "PNG 72 DPI = 595x842".into());
    let big = std::fs::metadata(dir.join("photo.pdf")).map(|m| m.len()).unwrap_or(0);
    let small = std::fs::metadata(out.join("photo_small.pdf")).map(|m| m.len()).unwrap_or(u64::MAX);
    check(small < big / 2, format!("compress: {} -> {}", crate::fmt_size(big), crate::fmt_size(small)));
    log.push(format!(
        "info Office -> PDF: {}",
        if office::backend_available() { "available" } else { "not installed (optional)" }
    ));
    let passed = log.iter().filter(|l| l.starts_with("OK")).count();
    let total = log.iter().filter(|l| l.starts_with("OK") || l.starts_with("FAIL")).count();
    log.push(format!("selftest: {passed}/{total} passed"));
    Ok(ok)
}

#[cfg(test)]
mod tests {
    #[test]
    fn selftest_passes() {
        let d = tempfile::tempdir().unwrap();
        let (ok, log) = super::run(d.path());
        println!("{}", log.join("\n"));
        assert!(ok);
    }
}
