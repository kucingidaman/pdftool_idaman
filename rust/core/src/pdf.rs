//! PDF ke gambar, gabung, pisah, kompres.

use std::ffi::{c_char, c_int, CString};
use std::fs::File;
use std::io::BufWriter;
use std::path::{Path, PathBuf};

use mupdf::document::Location;
use mupdf::link::LinkDestination;
use mupdf::pdf::{PdfDocument, PdfWriteOptions};
use mupdf::{Colorspace, DestinationKind, Document, ImageFormat, InsertPdfOptions, Matrix, Outline, PageSelection, Pixmap};
use rayon::prelude::*;

use crate::{file_name, image_conv, input_kind, office, paths, CompressLevel, Ctx, Error, Kind, Result};

/// Buka PDF; tolak dengan pesan jelas kalau rusak atau terkunci password.
pub fn open(path: &Path, ctx: &Ctx) -> Result<Document> {
    let doc = Document::open(paths::path_str(path, ctx)?).map_err(|e| ctx.err("err_open_pdf", &[("err", e.to_string())]))?;
    if doc.needs_password().unwrap_or(false) {
        return Err(ctx.err("err_password", &[]));
    }
    Ok(doc)
}

pub fn open_pdf(path: &Path, ctx: &Ctx) -> Result<PdfDocument> {
    let doc = PdfDocument::open(paths::path_str(path, ctx)?).map_err(|e| ctx.err("err_open_pdf", &[("err", e.to_string())]))?;
    if doc.needs_password().unwrap_or(false) {
        return Err(ctx.err("err_password", &[]));
    }
    Ok(doc)
}

pub fn page_count(doc: &Document) -> Result<usize> {
    Ok(doc.page_count()?.max(0) as usize)
}

/// Opsi simpan standar: buang objek tak terpakai + kompres stream.
pub fn write_options(garbage: i32) -> PdfWriteOptions {
    let mut o = PdfWriteOptions::default();
    o.set_garbage_level(garbage).set_compress(true).set_compress_images(true).set_compress_fonts(true);
    o
}

/// Simpan ke file sementara lalu rename, supaya tidak ada file setengah jadi.
pub fn save_pdf(doc: &PdfDocument, out: &Path, garbage: i32, ctx: &Ctx) -> Result<()> {
    let tmp = paths::tmp_sibling(out);
    doc.save_with_options(paths::path_str(&tmp, ctx)?, write_options(garbage))
        .map_err(|e| ctx.err("err_write", &[("err", e.to_string())]))?;
    std::fs::rename(&tmp, out).map_err(|e| ctx.err("err_write", &[("err", e.to_string())]))
}

/// Bagi 0..n jadi beberapa potongan untuk dikerjakan paralel (satu dokumen per potongan).
fn chunks(n: usize) -> Vec<std::ops::Range<usize>> {
    let threads = rayon::current_num_threads().max(1);
    let parts = threads.min(n).max(1);
    let size = n.div_ceil(parts);
    (0..parts).map(|i| (i * size)..((i + 1) * size).min(n)).filter(|r| !r.is_empty()).collect()
}

/// Render satu halaman ke pixmap RGB pada DPI tertentu.
pub fn render(doc: &Document, index: usize, dpi: u32, ctx: &Ctx) -> Result<Pixmap> {
    let page = doc.load_page(index as i32)?;
    let zoom = dpi as f32 / 72.0;
    let mut pix = page
        .to_pixmap(&Matrix::new_scale(zoom, zoom), &Colorspace::device_rgb(), false, true)
        .map_err(|e| ctx.err("err_render", &[("page", (index + 1).to_string()), ("err", e.to_string())]))?;
    pix.set_resolution(dpi as i32, dpi as i32);
    Ok(pix)
}

/// Piksel RGB rapat (tanpa padding stride) untuk encoder JPEG.
pub fn rgb_bytes(pix: &Pixmap) -> Vec<u8> {
    let (w, h, n) = (pix.width() as usize, pix.height() as usize, pix.n() as usize);
    let stride = pix.stride() as usize;
    let samples = pix.samples();
    let mut out = Vec::with_capacity(w * h * 3);
    for y in 0..h {
        let row = &samples[y * stride..y * stride + w * n];
        if n == 3 {
            out.extend_from_slice(row);
        } else {
            for px in row.chunks_exact(n) {
                out.extend_from_slice(&px[..3]);
            }
        }
    }
    out
}

pub fn write_jpeg(path: &Path, rgb: &[u8], w: u32, h: u32, dpi: u32, quality: u8, ctx: &Ctx) -> Result<()> {
    let werr = |e: String| ctx.err("err_write", &[("err", e)]);
    if w > u16::MAX as u32 || h > u16::MAX as u32 {
        return Err(werr(format!("image too large for JPEG ({w}x{h}), lower the DPI")));
    }
    let file = BufWriter::new(File::create(path).map_err(|e| werr(e.to_string()))?);
    let mut enc = jpeg_encoder::Encoder::new(file, quality.clamp(1, 100));
    enc.set_density(jpeg_encoder::Density::Inch { x: dpi as u16, y: dpi as u16 });
    if quality >= 90 {
        enc.set_sampling_factor(jpeg_encoder::SamplingFactor::R_4_4_4);
    }
    enc.set_optimized_huffman_tables(true);
    enc.encode(rgb, w as u16, h as u16, jpeg_encoder::ColorType::Rgb).map_err(|e| werr(e.to_string()))
}

/// PDF -> PNG/JPG per halaman. Halaman dirender paralel.
pub fn to_images(input: &Path, out_dir: &Path, format: &str, dpi: u32, quality: u8, ctx: &Ctx) -> Result<Vec<PathBuf>> {
    let total = page_count(&open(input, ctx)?)?;
    let stem = paths::stem(input);
    let ext = if format == "png" { "png" } else { "jpg" };
    let results: Vec<Result<Vec<PathBuf>>> = chunks(total)
        .into_par_iter()
        .map(|range| {
            let doc = open(input, ctx)?;
            let mut outs = Vec::with_capacity(range.len());
            for i in range {
                ctx.check_cancel()?;
                let pix = render(&doc, i, dpi, ctx)?;
                let out = out_dir.join(paths::page_name(&stem, i + 1, total, ext));
                if ext == "png" {
                    pix.save_as(paths::path_str(&out, ctx)?, ImageFormat::PNG)
                        .map_err(|e| ctx.err("err_write", &[("err", e.to_string())]))?;
                } else {
                    write_jpeg(&out, &rgb_bytes(&pix), pix.width(), pix.height(), dpi, quality, ctx)?;
                }
                outs.push(out);
            }
            Ok(outs)
        })
        .collect();
    let mut all = Vec::with_capacity(total);
    for r in results {
        all.extend(r?);
    }
    Ok(all)
}

/// Gabung PDF/gambar/Office jadi satu PDF, urut sesuai daftar, dengan bookmark per file.
pub fn merge(inputs: &[PathBuf], output: &Path, ctx: &Ctx) -> Result<()> {
    if let Some(parent) = output.parent() {
        paths::ensure_dir(parent, ctx)?;
    }
    let tmp_dir = tempfile::Builder::new().prefix("pdftool_merge_").tempdir().map_err(|e| Error(e.to_string()))?;
    let mut merged = PdfDocument::new();
    let mut toc = Vec::with_capacity(inputs.len());
    for path in inputs {
        ctx.check_cancel()?;
        let src = match input_kind(path) {
            Kind::Image => image_conv::image_to_pdf_doc(path, ctx)?,
            Kind::Office => {
                let pdf = paths::unique_path(tmp_dir.path(), &format!("{}.pdf", paths::stem(path)));
                office::office_to_pdf(path, &pdf, ctx)?;
                open_pdf(&pdf, ctx)?
            }
            Kind::Pdf => open_pdf(path, ctx)?,
            Kind::Unknown => return Err(ctx.err("err_to_pdf", &[("name", file_name(path))])),
        };
        let start = merged.page_count()?.max(0) as u32;
        merged.insert_pdf(&src, InsertPdfOptions::default())?;
        toc.push(Outline {
            title: paths::stem(path),
            uri: None,
            dest: Some(LinkDestination {
                loc: Location { chapter: 0, page_in_chapter: start, page_number: start },
                kind: DestinationKind::Fit,
            }),
            down: vec![],
        });
    }
    if !toc.is_empty() {
        merged.set_outlines(&toc)?;
    }
    save_pdf(&merged, output, 3, ctx)
}

/// Satu file per halaman di `out_dir/<nama>/`. Halaman ditulis paralel.
pub fn split(input: &Path, out_dir: &Path, ctx: &Ctx) -> Result<Vec<PathBuf>> {
    let stem = paths::stem(input);
    let dir = out_dir.join(&stem);
    paths::ensure_dir(&dir, ctx)?;
    let total = page_count(&open(input, ctx)?)?;
    let results: Vec<Result<Vec<PathBuf>>> = chunks(total)
        .into_par_iter()
        .map(|range| {
            let src = open_pdf(input, ctx)?;
            let mut outs = Vec::with_capacity(range.len());
            for i in range {
                ctx.check_cancel()?;
                let mut one = PdfDocument::new();
                let opts = InsertPdfOptions { source_pages: PageSelection::from(i..i + 1), ..Default::default() };
                one.insert_pdf(&src, opts)?;
                let out = dir.join(paths::page_name(&stem, i + 1, total, "pdf"));
                save_pdf(&one, &out, 3, ctx)?;
                outs.push(out);
            }
            Ok(outs)
        })
        .collect();
    let mut all = Vec::with_capacity(total);
    for r in results {
        all.extend(r?);
    }
    Ok(all)
}

extern "C" {
    fn pdftool_compress_pdf(
        infile: *const c_char,
        outfile: *const c_char,
        dpi_threshold: c_int,
        dpi_target: c_int,
        jpeg_quality: c_int,
        err: *mut c_char,
        err_len: usize,
    ) -> c_int;
}

/// Kompres PDF. Kalau hasilnya tidak lebih kecil, file asli yang disalin.
pub fn compress(input: &Path, output: &Path, level: CompressLevel, ctx: &Ctx) -> Result<()> {
    open(input, ctx)?; // validasi + cek password dengan pesan yang jelas
    if let Some(parent) = output.parent() {
        paths::ensure_dir(parent, ctx)?;
    }
    let tmp = paths::tmp_sibling(output);
    let (thr, target, q) = level.params().unwrap_or((0, 0, 0));
    let cin = CString::new(paths::path_str(input, ctx)?).map_err(|e| Error(e.to_string()))?;
    let cout = CString::new(paths::path_str(&tmp, ctx)?).map_err(|e| Error(e.to_string()))?;
    let mut err = vec![0u8; 512];
    let rc = unsafe { pdftool_compress_pdf(cin.as_ptr(), cout.as_ptr(), thr, target, q, err.as_mut_ptr().cast(), err.len()) };
    if rc != 0 {
        let _ = std::fs::remove_file(&tmp);
        let msg = String::from_utf8_lossy(&err).trim_end_matches('\0').to_string();
        return Err(ctx.err("err_compress", &[("err", msg)]));
    }
    let original = std::fs::metadata(input).map(|m| m.len()).unwrap_or(u64::MAX);
    let new = std::fs::metadata(&tmp).map(|m| m.len()).unwrap_or(u64::MAX);
    let werr = |e: std::io::Error| ctx.err("err_write", &[("err", e.to_string())]);
    if new >= original {
        let _ = std::fs::remove_file(&tmp);
        std::fs::copy(input, output).map_err(werr)?;
    } else {
        std::fs::rename(&tmp, output).map_err(werr)?;
    }
    Ok(())
}
