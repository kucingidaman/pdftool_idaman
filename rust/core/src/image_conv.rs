//! Gambar -> PDF dan PNG <-> JPG.

use std::io::{BufWriter, Cursor};
use std::path::Path;

use image::codecs::png::{CompressionType, FilterType, PngEncoder};
use image::metadata::Orientation;
use image::{DynamicImage, ImageDecoder, ImageEncoder, ImageFormat, ImageReader, RgbImage};
use mupdf::pdf::PdfDocument;
use mupdf::{Document, Image, InsertImageOptions, PageImageSource, Rect};

use crate::{paths, pdf, Ctx, Result};

/// Gambar tanpa info DPI dianggap 96 DPI (standar layar).
pub const DEFAULT_DPI: f32 = 96.0;

fn sane_dpi(v: i32) -> f32 {
    if (20..=2400).contains(&v) {
        v as f32
    } else {
        DEFAULT_DPI
    }
}

/// Ukuran halaman (pt) dari ukuran piksel dan DPI.
fn page_size(w: u32, h: u32, dpi: (i32, i32)) -> (f32, f32) {
    let dx = sane_dpi(dpi.0);
    let dy = if (20..=2400).contains(&dpi.1) { dpi.1 as f32 } else { dx };
    (w as f32 * 72.0 / dx, h as f32 * 72.0 / dy)
}

/// DPI yang tersimpan di file gambar (dibaca MuPDF), atau (0, 0).
fn file_dpi(bytes: &[u8]) -> (i32, i32) {
    Image::from_bytes(bytes).map(|i| i.resolution()).unwrap_or((0, 0))
}

fn exif_orientation(bytes: &[u8]) -> u32 {
    exif::Reader::new()
        .read_from_container(&mut Cursor::new(bytes))
        .ok()
        .and_then(|e| e.get_field(exif::Tag::Orientation, exif::In::PRIMARY).and_then(|f| f.value.get_uint(0)))
        .unwrap_or(1)
}

/// Decode gambar, putar sesuai EXIF; ikut kembalikan profil warna ICC.
fn decode(bytes: &[u8], ctx: &Ctx) -> Result<(DynamicImage, Option<Vec<u8>>)> {
    let ierr = |e: String| ctx.err("err_image", &[("err", e)]);
    let reader = ImageReader::new(Cursor::new(bytes)).with_guessed_format().map_err(|e| ierr(e.to_string()))?;
    let mut decoder = reader.into_decoder().map_err(|e| ierr(e.to_string()))?;
    let orientation = decoder.orientation().unwrap_or(Orientation::NoTransforms);
    let icc = decoder.icc_profile().ok().flatten();
    let mut img = DynamicImage::from_decoder(decoder).map_err(|e| ierr(e.to_string()))?;
    img.apply_orientation(orientation);
    Ok((img, icc))
}

/// Ubah ke RGB/L; area transparan jadi putih (bukan hitam).
pub fn flatten(img: DynamicImage) -> DynamicImage {
    if !img.color().has_alpha() {
        return match img {
            DynamicImage::ImageRgb8(_) | DynamicImage::ImageLuma8(_) => img,
            other => DynamicImage::ImageRgb8(other.to_rgb8()),
        };
    }
    let rgba = img.to_rgba8();
    let mut out = RgbImage::new(rgba.width(), rgba.height());
    for (o, p) in out.pixels_mut().zip(rgba.pixels()) {
        let a = p[3] as u32;
        for c in 0..3 {
            o[c] = ((p[c] as u32 * a + 255 * (255 - a) + 127) / 255) as u8;
        }
    }
    DynamicImage::ImageRgb8(out)
}

fn png_bytes(img: &DynamicImage, icc: Option<Vec<u8>>, ctx: &Ctx) -> Result<Vec<u8>> {
    let mut buf = Vec::new();
    let mut enc = PngEncoder::new_with_quality(&mut buf, CompressionType::Default, FilterType::Adaptive);
    if let Some(icc) = icc {
        let _ = enc.set_icc_profile(icc);
    }
    enc.write_image(img.as_bytes(), img.width(), img.height(), img.color().into())
        .map_err(|e| ctx.err("err_write", &[("err", e.to_string())]))?;
    Ok(buf)
}

fn add_image_page(doc: &mut PdfDocument, data: &[u8], w: u32, h: u32, dpi: (i32, i32)) -> Result<()> {
    let (pw, ph) = page_size(w, h, dpi);
    let mut page = doc.new_page((pw, ph))?;
    page.insert_image(
        doc,
        Rect::new(0.0, 0.0, pw, ph),
        PageImageSource::Bytes { data, format_hint: None },
        InsertImageOptions::default(),
    )?;
    Ok(())
}

/// Gambar -> dokumen PDF di memori.
///
/// - JPEG tanpa rotasi EXIF: disisipkan apa adanya (tanpa kompres ulang).
/// - TIFF: semua halaman ikut.
/// - Lainnya: disimpan lossless (PNG) di dalam PDF, transparansi jadi putih.
pub fn image_to_pdf_doc(path: &Path, ctx: &Ctx) -> Result<PdfDocument> {
    let bytes = std::fs::read(path).map_err(|e| ctx.err("err_image", &[("err", e.to_string())]))?;
    let format = image::guess_format(&bytes).ok();

    if format == Some(ImageFormat::Tiff) {
        // MuPDF membuka TIFF sebagai dokumen multi-halaman dan mengubahnya ke PDF.
        let doc = Document::open(paths::path_str(path, ctx)?).map_err(|e| ctx.err("err_image", &[("err", e.to_string())]))?;
        let n = doc.page_count()?;
        if n > 0 {
            let pdf_doc = doc.convert_to_pdf(0, n - 1, 0)?;
            return Ok(pdf_doc);
        }
    }

    let mut doc = PdfDocument::new();
    if format == Some(ImageFormat::Jpeg) && exif_orientation(&bytes) == 1 {
        if let Ok(img) = Image::from_bytes(&bytes) {
            add_image_page(&mut doc, &bytes, img.width(), img.height(), img.resolution())?;
            return Ok(doc);
        }
    }
    let dpi = file_dpi(&bytes);
    let (img, icc) = decode(&bytes, ctx)?;
    let img = flatten(img);
    let png = png_bytes(&img, icc, ctx)?;
    add_image_page(&mut doc, &png, img.width(), img.height(), dpi)?;
    if doc.page_count()? == 0 {
        return Err(ctx.err("err_empty_image", &[]));
    }
    Ok(doc)
}

pub fn image_to_pdf(path: &Path, out: &Path, ctx: &Ctx) -> Result<()> {
    let doc = image_to_pdf_doc(path, ctx)?;
    pdf::save_pdf(&doc, out, 3, ctx)
}

/// PNG <-> JPG (juga BMP/GIF/TIFF/WEBP -> PNG/JPG).
pub fn convert_image(path: &Path, out: &Path, format: &str, quality: u8, ctx: &Ctx) -> Result<()> {
    let bytes = std::fs::read(path).map_err(|e| ctx.err("err_image", &[("err", e.to_string())]))?;
    let dpi = file_dpi(&bytes);
    let (img, icc) = decode(&bytes, ctx)?;
    let werr = |e: String| ctx.err("err_write", &[("err", e)]);
    let tmp = paths::tmp_sibling(out);
    if format == "jpg" {
        let rgb = flatten(img).to_rgb8();
        let file = BufWriter::new(std::fs::File::create(&tmp).map_err(|e| werr(e.to_string()))?);
        let (w, h) = rgb.dimensions();
        if w > u16::MAX as u32 || h > u16::MAX as u32 {
            return Err(werr(format!("image too large for JPEG ({w}x{h})")));
        }
        let mut enc = jpeg_encoder::Encoder::new(file, quality.clamp(1, 100));
        if dpi.0 > 0 {
            enc.set_density(jpeg_encoder::Density::Inch { x: dpi.0 as u16, y: dpi.1.max(1) as u16 });
        }
        if quality >= 90 {
            enc.set_sampling_factor(jpeg_encoder::SamplingFactor::R_4_4_4);
        }
        enc.set_optimized_huffman_tables(true);
        if let Some(icc) = icc {
            let _ = enc.add_icc_profile(&icc);
        }
        enc.encode(rgb.as_raw(), w as u16, h as u16, jpeg_encoder::ColorType::Rgb).map_err(|e| werr(e.to_string()))?;
    } else {
        let img = match img {
            DynamicImage::ImageRgb8(_) | DynamicImage::ImageRgba8(_) | DynamicImage::ImageLuma8(_) | DynamicImage::ImageLumaA8(_) => img,
            DynamicImage::ImageRgb16(_) | DynamicImage::ImageRgba16(_) | DynamicImage::ImageLuma16(_) | DynamicImage::ImageLumaA16(_) => img,
            other => DynamicImage::ImageRgba8(other.to_rgba8()),
        };
        std::fs::write(&tmp, png_bytes(&img, icc, ctx)?).map_err(|e| werr(e.to_string()))?;
    }
    std::fs::rename(&tmp, out).map_err(|e| werr(e.to_string()))
}
