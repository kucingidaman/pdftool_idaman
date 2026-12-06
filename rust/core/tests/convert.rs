//! Uji integrasi: perilaku harus sama dengan versi Python (src/selftest.py).

use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;

use mupdf::pdf::{Encryption, PdfDocument, PdfWriteOptions};
use mupdf::Document;
use pdftool_core::{run_job, CompressLevel, Ctx, Job, Lang};

static NO_CANCEL: AtomicBool = AtomicBool::new(false);

fn ctx() -> Ctx<'static> {
    Ctx { lang: Lang::En, cancel: &NO_CANCEL }
}

/// PDF kosong dengan ukuran halaman tertentu (pt); ukuran dipakai sebagai penanda urutan.
fn make_pdf(path: &Path, sizes: &[(f32, f32)]) {
    let mut doc = PdfDocument::new();
    for &s in sizes {
        doc.new_page(s).unwrap();
    }
    doc.save(path.to_str().unwrap()).unwrap();
}

fn page_sizes(path: &Path) -> Vec<(f32, f32)> {
    let doc = Document::open(path.to_str().unwrap()).unwrap();
    (0..doc.page_count().unwrap())
        .map(|i| {
            let b = doc.load_page(i).unwrap().bounds().unwrap();
            (((b.x1 - b.x0) * 10.0).round() / 10.0, ((b.y1 - b.y0) * 10.0).round() / 10.0)
        })
        .collect()
}

/// Gambar bertekstur (gradasi + derau) supaya kompresi punya sesuatu untuk dikerjakan.
fn photo(w: u32, h: u32) -> image::RgbImage {
    let mut seed = 12345u32;
    image::RgbImage::from_fn(w, h, |x, y| {
        seed = seed.wrapping_mul(1_103_515_245).wrapping_add(12345);
        let n = (seed >> 24) as u8 / 4;
        image::Rgb([(x * 255 / w) as u8 ^ n, (y * 255 / h) as u8, ((x + y) % 256) as u8 ^ n])
    })
}

fn write_jpeg_dpi(path: &Path, img: &image::RgbImage, dpi: u16) {
    let mut enc = jpeg_encoder::Encoder::new_file(path, 90).unwrap();
    enc.set_density(jpeg_encoder::Density::Inch { x: dpi, y: dpi });
    enc.encode(img.as_raw(), img.width() as u16, img.height() as u16, jpeg_encoder::ColorType::Rgb).unwrap();
}

struct Fx {
    _dir: tempfile::TempDir,
    root: PathBuf,
    out: PathBuf,
}

fn fixtures() -> Fx {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().join("in");
    let out = dir.path().join("out");
    std::fs::create_dir_all(&root).unwrap();
    make_pdf(&root.join("a.pdf"), &[(200.0, 300.0), (300.0, 200.0), (100.0, 100.0)]);
    make_pdf(&root.join("b.pdf"), &[(400.0, 400.0)]);
    // PNG transparan, tanpa info DPI -> 96 DPI.
    let rgba = image::RgbaImage::from_fn(192, 96, |x, _| if x < 96 { image::Rgba([0, 0, 0, 0]) } else { image::Rgba([255, 0, 0, 255]) });
    rgba.save(root.join("t.png")).unwrap();
    // JPEG 300 DPI: 600x300 px -> 144x72 pt.
    write_jpeg_dpi(&root.join("p.jpg"), &photo(600, 300), 300);
    Fx { _dir: dir, root, out }
}

fn convert(input: &Path, out: &Path, format: &str) -> pdftool_core::Result<String> {
    run_job(
        &Job::Convert { input: input.into(), output_dir: out.into(), format: format.into(), dpi: 72, quality: 90 },
        &ctx(),
    )
}

#[test]
fn pdf_to_png_and_jpg() {
    let fx = fixtures();
    convert(&fx.root.join("a.pdf"), &fx.out, "png").unwrap();
    convert(&fx.root.join("a.pdf"), &fx.out, "jpg").unwrap();
    for (i, (w, h)) in [(200, 300), (300, 200), (100, 100)].iter().enumerate() {
        let png = image::open(fx.out.join(format!("a_page_0{}.png", i + 1))).unwrap();
        assert_eq!((png.width(), png.height()), (*w, *h));
        let jpg = image::open(fx.out.join(format!("a_page_0{}.jpg", i + 1))).unwrap();
        assert_eq!((jpg.width(), jpg.height()), (*w, *h));
        // Halaman kosong dirender putih.
        let px = jpg.to_rgb8().get_pixel(5, 5).0;
        assert!(px.iter().all(|&c| c > 245), "{px:?}");
    }
}

#[test]
fn dpi_scales_render() {
    let fx = fixtures();
    run_job(
        &Job::Convert { input: fx.root.join("b.pdf"), output_dir: fx.out.clone(), format: "png".into(), dpi: 144, quality: 90 },
        &ctx(),
    )
    .unwrap();
    let img = image::open(fx.out.join("b_page_01.png")).unwrap();
    assert_eq!((img.width(), img.height()), (800, 800));
}

#[test]
fn image_to_pdf_uses_dpi() {
    let fx = fixtures();
    convert(&fx.root.join("t.png"), &fx.out, "pdf").unwrap();
    convert(&fx.root.join("p.jpg"), &fx.out, "pdf").unwrap();
    assert_eq!(page_sizes(&fx.out.join("t.pdf")), vec![(144.0, 72.0)]);
    assert_eq!(page_sizes(&fx.out.join("p.pdf")), vec![(144.0, 72.0)]);
}

#[test]
fn transparent_png_to_jpg_is_white() {
    let fx = fixtures();
    convert(&fx.root.join("t.png"), &fx.out, "jpg").unwrap();
    let img = image::open(fx.out.join("t.jpg")).unwrap().to_rgb8();
    let left = img.get_pixel(10, 48).0;
    let right = img.get_pixel(150, 48).0;
    assert!(left.iter().all(|&c| c > 240), "transparan harus putih: {left:?}");
    assert!(right[0] > 200 && right[1] < 60, "merah tetap merah: {right:?}");
}

#[test]
fn jpg_to_png_keeps_size() {
    let fx = fixtures();
    convert(&fx.root.join("p.jpg"), &fx.out, "png").unwrap();
    let img = image::open(fx.out.join("p.png")).unwrap();
    assert_eq!((img.width(), img.height()), (600, 300));
}

#[test]
fn never_overwrites_source() {
    let fx = fixtures();
    let src = fx.root.join("p.jpg");
    let before = std::fs::read(&src).unwrap();
    // Output ke folder yang sama dengan format yang sama.
    convert(&src, &fx.root, "jpg").unwrap();
    assert_eq!(std::fs::read(&src).unwrap(), before);
    assert!(fx.root.join("p_1.jpg").exists());
}

#[test]
fn merge_keeps_order_and_bookmarks() {
    let fx = fixtures();
    let out = fx.out.join("merged.pdf");
    let inputs = vec![fx.root.join("b.pdf"), fx.root.join("p.jpg"), fx.root.join("a.pdf"), fx.root.join("t.png")];
    run_job(&Job::Merge { inputs, output_path: out.clone() }, &ctx()).unwrap();
    assert_eq!(
        page_sizes(&out),
        vec![(400.0, 400.0), (144.0, 72.0), (200.0, 300.0), (300.0, 200.0), (100.0, 100.0), (144.0, 72.0)]
    );
    let doc = Document::open(out.to_str().unwrap()).unwrap();
    let toc = doc.outlines().unwrap();
    let titles: Vec<_> = toc.iter().map(|o| o.title.as_str()).collect();
    assert_eq!(titles, ["b", "p", "a", "t"]);
    let pages: Vec<_> = toc.iter().map(|o| o.dest.as_ref().unwrap().loc.page_number).collect();
    assert_eq!(pages, [0, 1, 2, 5]);
}

#[test]
fn split_one_file_per_page() {
    let fx = fixtures();
    run_job(&Job::Split { input: fx.root.join("a.pdf"), output_dir: fx.out.clone() }, &ctx()).unwrap();
    for (i, size) in [(200.0, 300.0), (300.0, 200.0), (100.0, 100.0)].iter().enumerate() {
        let p = fx.out.join("a").join(format!("a_page_0{}.pdf", i + 1));
        assert_eq!(page_sizes(&p), vec![*size]);
    }
}

#[test]
fn compress_shrinks_images_and_never_grows() {
    let fx = fixtures();
    // PDF dengan gambar besar lossless (PNG di dalam PDF).
    let big = fx.root.join("big.png");
    photo(2400, 1600).save(&big).unwrap();
    convert(&big, &fx.root, "pdf").unwrap();
    let src = fx.root.join("big.pdf");
    let before = std::fs::metadata(&src).unwrap().len();
    for (level, name) in [(CompressLevel::Lossless, "l.pdf"), (CompressLevel::Medium, "m.pdf"), (CompressLevel::High, "h.pdf")] {
        let out = fx.out.join(name);
        run_job(&Job::Compress { input: src.clone(), output_path: out.clone(), level }, &ctx()).unwrap();
        let after = std::fs::metadata(&out).unwrap().len();
        assert!(after <= before, "{name}: {after} > {before}");
        assert_eq!(page_sizes(&out), page_sizes(&src));
    }
    let m = std::fs::metadata(fx.out.join("m.pdf")).unwrap().len();
    let h = std::fs::metadata(fx.out.join("h.pdf")).unwrap().len();
    assert!(m < before / 2, "medium harus jauh lebih kecil: {m} vs {before}");
    assert!(h <= m, "high <= medium: {h} vs {m}");

    // PDF kecil tanpa gambar: hasil tidak boleh lebih besar.
    let out = fx.out.join("small.pdf");
    run_job(&Job::Compress { input: fx.root.join("b.pdf"), output_path: out.clone(), level: CompressLevel::High }, &ctx()).unwrap();
    assert!(std::fs::metadata(&out).unwrap().len() <= std::fs::metadata(fx.root.join("b.pdf")).unwrap().len());
}

#[test]
fn pdf_to_pptx_has_one_slide_per_page() {
    let fx = fixtures();
    convert(&fx.root.join("a.pdf"), &fx.out, "pptx").unwrap();
    let f = std::fs::File::open(fx.out.join("a.pptx")).unwrap();
    let mut zip = zip::ZipArchive::new(f).unwrap();
    assert_eq!(zip.by_index(0).unwrap().name(), "[Content_Types].xml");
    for i in 1..=3 {
        zip.by_name(&format!("ppt/slides/slide{i}.xml")).unwrap();
        zip.by_name(&format!("ppt/media/image{i}.png")).unwrap();
    }
    assert!(zip.by_name("ppt/slides/slide4.xml").is_err());
    let mut pres = String::new();
    std::io::Read::read_to_string(&mut zip.by_name("ppt/presentation.xml").unwrap(), &mut pres).unwrap();
    // 200x300 pt -> 2540000x3810000 EMU.
    assert!(pres.contains(r#"<p:sldSz cx="2540000" cy="3810000"/>"#), "{pres}");
    assert_eq!(pres.matches("<p:sldId ").count(), 3);
}

#[test]
fn password_pdf_is_rejected_clearly() {
    let fx = fixtures();
    let locked = fx.root.join("locked.pdf");
    let mut doc = PdfDocument::new();
    doc.new_page((100.0, 100.0)).unwrap();
    let mut opts = PdfWriteOptions::default();
    opts.set_encryption(Encryption::Aes256).set_user_password("secret").set_owner_password("owner");
    doc.save_with_options(locked.to_str().unwrap(), opts).unwrap();
    let err = convert(&locked, &fx.out, "png").unwrap_err().to_string();
    assert!(err.to_lowercase().contains("password"), "{err}");
    let err = run_job(&Job::Split { input: locked.clone(), output_dir: fx.out.clone() }, &ctx()).unwrap_err().to_string();
    assert!(err.to_lowercase().contains("password"), "{err}");
}

#[test]
fn cancel_stops_job() {
    let fx = fixtures();
    let cancel = AtomicBool::new(true);
    let c = Ctx { lang: Lang::En, cancel: &cancel };
    let job = Job::Split { input: fx.root.join("a.pdf"), output_dir: fx.out.clone() };
    assert!(run_job(&job, &c).is_err());
}

#[test]
fn indonesian_messages() {
    let fx = fixtures();
    let c = Ctx { lang: Lang::Id, cancel: &NO_CANCEL };
    let msg = run_job(&Job::Split { input: fx.root.join("a.pdf"), output_dir: fx.out.clone() }, &c).unwrap();
    assert!(msg.contains("halaman"), "{msg}");
}

#[test]
fn job_json_roundtrip() {
    let j: Job = serde_json::from_str(r#"{"type":"compress","input":"a.pdf","output_path":"b.pdf"}"#).unwrap();
    assert!(matches!(j, Job::Compress { level: CompressLevel::Medium, .. }));
}
