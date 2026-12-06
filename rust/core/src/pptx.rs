//! PDF -> PPTX: satu gambar halaman per slide.
//!
//! Memakai template bawaan python-pptx (MIT) yang sudah valid di PowerPoint,
//! lalu menambahkan slide, gambar, dan relasinya.

use std::io::{Cursor, Read, Write};
use std::path::Path;

use rayon::prelude::*;
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipArchive, ZipWriter};

use crate::{paths, pdf, Ctx, Error, Result};

const TEMPLATE: &[u8] = include_bytes!("../assets/pptx-template.pptx");
const EMU_PER_PT: f64 = 12700.0;
const MAX_EMU: f64 = 51_206_400.0; // batas PowerPoint: 56 inci
const MIN_EMU: f64 = 914_400.0; // 1 inci
const BLANK_LAYOUT: &str = "../slideLayouts/slideLayout7.xml";

struct SlidePage {
    png: Vec<u8>,
    w_pt: f64,
    h_pt: f64,
}

fn render_pages(input: &Path, dpi: u32, ctx: &Ctx) -> Result<Vec<SlidePage>> {
    let doc = pdf::open(input, ctx)?;
    let total = pdf::page_count(&doc)?;
    if total == 0 {
        return Err(ctx.err("err_empty_pdf", &[]));
    }
    drop(doc);
    let threads = rayon::current_num_threads().max(1).min(total);
    let size = total.div_ceil(threads);
    let parts: Vec<Result<Vec<SlidePage>>> = (0..threads)
        .into_par_iter()
        .map(|t| {
            let doc = pdf::open(input, ctx)?;
            let mut out = Vec::new();
            for i in (t * size)..((t + 1) * size).min(total) {
                ctx.check_cancel()?;
                let page = doc.load_page(i as i32)?;
                let b = page.bounds()?;
                let pix = pdf::render(&doc, i, dpi, ctx)?;
                let mut png = Vec::new();
                pix.write_to(&mut png, mupdf::ImageFormat::PNG)?;
                out.push(SlidePage { png, w_pt: (b.x1 - b.x0) as f64, h_pt: (b.y1 - b.y0) as f64 });
            }
            Ok(out)
        })
        .collect();
    let mut pages = Vec::with_capacity(total);
    for p in parts {
        pages.extend(p?);
    }
    Ok(pages)
}

/// Ukuran slide mengikuti halaman pertama, dibatasi 1–56 inci.
fn slide_size(first: &SlidePage) -> (f64, f64) {
    let (mut sw, mut sh) = (first.w_pt * EMU_PER_PT, first.h_pt * EMU_PER_PT);
    let scale = (MAX_EMU / sw.max(sh)).min(1.0);
    sw *= scale;
    sh *= scale;
    if sw.min(sh) < MIN_EMU {
        let up = MIN_EMU / sw.min(sh);
        sw = (sw * up).min(MAX_EMU);
        sh = (sh * up).min(MAX_EMU);
    }
    (sw.round(), sh.round())
}

fn slide_xml(left: i64, top: i64, w: i64, h: i64) -> String {
    format!(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr><p:pic><p:nvPicPr><p:cNvPr id="2" name="Picture 1"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="rId2"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="{left}" y="{top}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"#
    )
}

fn slide_rels(n: usize) -> String {
    format!(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="{BLANK_LAYOUT}"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image{n}.png"/></Relationships>"#
    )
}

fn read_entry(zip: &mut ZipArchive<Cursor<&[u8]>>, name: &str) -> Result<String> {
    let mut s = String::new();
    zip.by_name(name).map_err(|e| Error(e.to_string()))?.read_to_string(&mut s).map_err(|e| Error(e.to_string()))?;
    Ok(s)
}

/// Sisipkan `insert` tepat sebelum `marker` (harus ada).
fn insert_before(xml: &str, marker: &str, insert: &str) -> Result<String> {
    let i = xml.find(marker).ok_or_else(|| Error(format!("pptx template: {marker} not found")))?;
    Ok(format!("{}{}{}", &xml[..i], insert, &xml[i..]))
}

fn set_slide_size(xml: &str, cx: i64, cy: i64) -> Result<String> {
    let start = xml.find("<p:sldSz").ok_or_else(|| Error("pptx template: sldSz".into()))?;
    let end = start + xml[start..].find("/>").ok_or_else(|| Error("pptx template: sldSz end".into()))? + 2;
    Ok(format!("{}<p:sldSz cx=\"{cx}\" cy=\"{cy}\"/>{}", &xml[..start], &xml[end..]))
}

pub fn pdf_to_pptx(input: &Path, out: &Path, dpi: u32, ctx: &Ctx) -> Result<()> {
    let pages = render_pages(input, dpi, ctx)?;
    let (sw, sh) = slide_size(&pages[0]);
    let werr = |e: String| ctx.err("err_write", &[("err", e)]);

    let mut tpl = ZipArchive::new(Cursor::new(TEMPLATE)).map_err(|e| Error(e.to_string()))?;
    let n = pages.len();

    let mut presentation = read_entry(&mut tpl, "ppt/presentation.xml")?;
    presentation = set_slide_size(&presentation, sw as i64, sh as i64)?;
    let ids: String = (1..=n).map(|i| format!("<p:sldId id=\"{}\" r:id=\"rIdS{i}\"/>", 255 + i)).collect();
    presentation = insert_before(&presentation, "<p:sldSz", &format!("<p:sldIdLst>{ids}</p:sldIdLst>"))?;

    let mut rels = read_entry(&mut tpl, "ppt/_rels/presentation.xml.rels")?;
    let slide_rels_xml: String = (1..=n)
        .map(|i| format!("<Relationship Id=\"rIdS{i}\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide\" Target=\"slides/slide{i}.xml\"/>"))
        .collect();
    rels = insert_before(&rels, "</Relationships>", &slide_rels_xml)?;

    let mut types = read_entry(&mut tpl, "[Content_Types].xml")?;
    let mut extra = String::from("<Default Extension=\"png\" ContentType=\"image/png\"/>");
    for i in 1..=n {
        extra.push_str(&format!(
            "<Override PartName=\"/ppt/slides/slide{i}.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.presentationml.slide+xml\"/>"
        ));
    }
    types = insert_before(&types, "</Types>", &extra)?;

    let tmp = paths::tmp_sibling(out);
    let file = std::fs::File::create(&tmp).map_err(|e| werr(e.to_string()))?;
    let mut zw = ZipWriter::new(std::io::BufWriter::new(file));
    let deflate = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
    let stored = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);
    let put = |zw: &mut ZipWriter<_>, name: &str, data: &[u8], opts: SimpleFileOptions| -> Result<()> {
        zw.start_file(name, opts).map_err(|e| werr(e.to_string()))?;
        zw.write_all(data).map_err(|e| werr(e.to_string()))
    };

    // [Content_Types].xml harus entri pertama.
    put(&mut zw, "[Content_Types].xml", types.as_bytes(), deflate)?;
    for i in 0..tpl.len() {
        let mut entry = tpl.by_index(i).map_err(|e| Error(e.to_string()))?;
        let name = entry.name().to_string();
        if matches!(name.as_str(), "[Content_Types].xml" | "ppt/presentation.xml" | "ppt/_rels/presentation.xml.rels") {
            continue;
        }
        let mut data = Vec::new();
        entry.read_to_end(&mut data).map_err(|e| Error(e.to_string()))?;
        put(&mut zw, &name, &data, deflate)?;
    }
    put(&mut zw, "ppt/presentation.xml", presentation.as_bytes(), deflate)?;
    put(&mut zw, "ppt/_rels/presentation.xml.rels", rels.as_bytes(), deflate)?;

    for (idx, p) in pages.iter().enumerate() {
        let i = idx + 1;
        // Muat di tengah slide, rasio dipertahankan.
        let fit = (sw / (p.w_pt * EMU_PER_PT)).min(sh / (p.h_pt * EMU_PER_PT));
        let (w, h) = (p.w_pt * EMU_PER_PT * fit, p.h_pt * EMU_PER_PT * fit);
        let (left, top) = ((sw - w) / 2.0, (sh - h) / 2.0);
        put(&mut zw, &format!("ppt/slides/slide{i}.xml"), slide_xml(left as i64, top as i64, w as i64, h as i64).as_bytes(), deflate)?;
        put(&mut zw, &format!("ppt/slides/_rels/slide{i}.xml.rels"), slide_rels(i).as_bytes(), deflate)?;
        put(&mut zw, &format!("ppt/media/image{i}.png"), &p.png, stored)?;
    }
    zw.finish().map_err(|e| werr(e.to_string()))?.flush().map_err(|e| werr(e.to_string()))?;
    std::fs::rename(&tmp, out).map_err(|e| werr(e.to_string()))
}
