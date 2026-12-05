"""Mesin konversi. Lintas platform: Windows, macOS, Linux.

Office -> PDF:
- Windows: Microsoft Office via COM (pywin32), fallback ke LibreOffice.
- macOS/Linux: LibreOffice (soffice) dalam mode headless.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

import pymupdf
from PIL import Image, ImageOps, ImageSequence

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

IMAGE_EXTS = ("png", "jpg", "jpeg", "bmp", "gif", "tif", "tiff", "webp")
OFFICE_EXTS = ("docx", "doc", "xlsx", "xls", "pptx", "ppt", "odt", "ods", "odp", "rtf")

SUPPORTED_INPUT = {"pdf": "pdf"}
SUPPORTED_INPUT.update({e: "image" for e in IMAGE_EXTS})
SUPPORTED_INPUT.update({e: "office" for e in OFFICE_EXTS})

OUTPUT_FORMATS = ["png", "jpg", "pdf", "docx", "xlsx", "pptx"]

# Gambar tanpa info DPI dianggap 96 DPI (standar layar).
DEFAULT_IMAGE_DPI = 96.0


class ConversionError(Exception):
    pass


# --------------------------------------------------------------------------- util

def _unique_path(directory: Path, filename: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    i = 1
    while True:
        new_candidate = directory / f"{stem}_{i}{suffix}"
        if not new_candidate.exists():
            return new_candidate
        i += 1


def _page_name(stem: str, index: int, total: int, ext: str) -> str:
    width = max(2, len(str(total)))
    return f"{stem}_page_{index:0{width}d}.{ext}"


def _flatten_alpha(img: Image.Image, background=(255, 255, 255)) -> Image.Image:
    """Ubah ke RGB. Area transparan jadi putih, bukan hitam."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, background)
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    if img.mode == "CMYK":
        return img.convert("RGB")
    if img.mode not in ("RGB", "L"):
        return img.convert("RGB")
    return img


def _open_pdf(path: Path) -> pymupdf.Document:
    try:
        doc = pymupdf.open(path)
    except Exception as e:
        raise ConversionError(f"PDF tidak bisa dibuka: {e}") from e
    if doc.needs_pass:
        doc.close()
        raise ConversionError("PDF terkunci password")
    return doc


# --------------------------------------------------------------------------- PDF -> X

def _pdf_to_images(pdf_path: Path, output_dir: Path, image_format: str, dpi: int, quality: int) -> List[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: List[Path] = []
    zoom = dpi / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)
    ext = "png" if image_format == "png" else "jpg"
    doc = _open_pdf(pdf_path)
    try:
        total = len(doc)
        for i, page in enumerate(doc, start=1):
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            pix.set_dpi(dpi, dpi)
            out = output_dir / _page_name(pdf_path.stem, i, total, ext)
            if ext == "png":
                pix.save(str(out))
            else:
                # Encode JPG langsung dari pixmap, tanpa file PNG sementara.
                pix.save(str(out), jpg_quality=quality)
            outputs.append(out)
            pix = None
    finally:
        doc.close()
    return outputs


def _pdf_to_docx(pdf_path: Path, output_path: Path) -> Path:
    from pdf2docx import Converter

    doc = _open_pdf(pdf_path)
    doc.close()
    cv = Converter(str(pdf_path))
    try:
        cv.convert(str(output_path))
    finally:
        cv.close()
    return output_path


def _to_number(value):
    """Teks seperti '1.234,56' / '1,234.56' / '(12)' jadi angka bila tidak ambigu."""
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    s = value.strip()
    if not s:
        return None
    raw = s.replace(" ", "").replace(" ", "")
    if raw.endswith("%"):
        return s
    neg = raw.startswith("(") and raw.endswith(")")
    if neg:
        raw = raw[1:-1]
    if not raw or not any(c.isdigit() for c in raw):
        return s
    if any(c not in "0123456789.,-+" for c in raw):
        return s
    # Angka dengan nol di depan (kode, NIK, no. telp) tetap teks.
    digits = raw.lstrip("+-")
    if len(digits) > 1 and digits[0] == "0" and digits[1].isdigit():
        return s
    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif (raw.count(",") == 1 and "." not in raw) or (raw.count(".") == 1 and "," not in raw):
        sep = "," if "," in raw else "."
        if len(raw.split(sep)[1]) == 3:
            return s  # '1.234' bisa ribuan atau desimal: biarkan teks agar tidak salah
        raw = raw.replace(",", ".")
    elif raw.count(".") > 1:
        raw = raw.replace(".", "")
    elif raw.count(",") >= 1:
        raw = raw.replace(",", "")
    try:
        num = float(raw)
    except ValueError:
        return s
    if neg:
        num = -num
    if num.is_integer() and abs(num) < 1e15:
        return int(num)
    return num


def _pdf_to_xlsx(pdf_path: Path, output_path: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    bold = Font(bold=True)
    widths: dict = {}
    row_idx = 1

    def write_row(values, header=False):
        nonlocal row_idx
        for col_idx, cell in enumerate(values, start=1):
            text = "" if cell is None else str(cell).replace("\n", " ").strip()
            c = ws.cell(row=row_idx, column=col_idx, value=_to_number(text))
            if header and isinstance(c.value, str):
                c.font = bold  # baris pertama tabel biasanya header
            widths[col_idx] = max(widths.get(col_idx, 0), min(len(text), 60))
        row_idx += 1

    import pdfplumber

    doc = _open_pdf(pdf_path)  # untuk teks (cepat) dan cek password
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page_no, page in enumerate(pdf.pages):
                found = False
                try:
                    tables = page.extract_tables()
                except Exception:
                    tables = []
                for table in tables:
                    if not table or not any(any(c for c in r) for r in table):
                        continue
                    found = True
                    for i, r in enumerate(table):
                        write_row(r, header=(i == 0))
                    row_idx += 1
                page.flush_cache()
                if not found:
                    text = doc[page_no].get_text("text", sort=True)
                    for line in text.splitlines():
                        if line.strip():
                            ws.cell(row=row_idx, column=1, value=line.rstrip())
                            widths[1] = max(widths.get(1, 0), min(len(line), 100))
                            row_idx += 1
    finally:
        doc.close()

    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = max(8, w + 2)
    wb.save(output_path)
    return output_path


def _pdf_to_pptx(pdf_path: Path, output_path: Path, dpi: int = 150) -> Path:
    from pptx import Presentation
    from pptx.util import Emu

    EMU_PER_PT = 12700
    MAX_EMU = 51206400  # batas PowerPoint: 56 inci
    MIN_EMU = 914400    # 1 inci

    doc = _open_pdf(pdf_path)
    prs = Presentation()
    try:
        if len(doc) == 0:
            raise ConversionError("PDF kosong")
        # Ukuran slide mengikuti halaman pertama agar rasio tidak gepeng.
        first = doc[0].rect
        sw, sh = first.width * EMU_PER_PT, first.height * EMU_PER_PT
        scale = min(1.0, MAX_EMU / max(sw, sh))
        sw, sh = sw * scale, sh * scale
        if min(sw, sh) < MIN_EMU:
            up = MIN_EMU / min(sw, sh)
            sw, sh = min(sw * up, MAX_EMU), min(sh * up, MAX_EMU)
        prs.slide_width, prs.slide_height = Emu(int(sw)), Emu(int(sh))
        blank_layout = prs.slide_layouts[6]
        matrix = pymupdf.Matrix(dpi / 72.0, dpi / 72.0)
        for page in doc:
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            stream = io.BytesIO(pix.tobytes("png"))
            pix = None
            # Pertahankan rasio: muat di tengah slide.
            pw, ph = page.rect.width, page.rect.height
            fit = min(sw / pw, sh / ph)
            w, h = pw * fit, ph * fit
            left, top = (sw - w) / 2, (sh - h) / 2
            slide = prs.slides.add_slide(blank_layout)
            slide.shapes.add_picture(stream, Emu(int(left)), Emu(int(top)), Emu(int(w)), Emu(int(h)))
    finally:
        doc.close()
    prs.save(output_path)
    return output_path


# --------------------------------------------------------------------------- gambar

def _image_frames(image_path: Path):
    """Semua frame/halaman (TIFF multi-halaman, GIF), sudah diputar sesuai EXIF."""
    img = Image.open(image_path)
    try:
        n = getattr(img, "n_frames", 1)
        if n > 1 and image_path.suffix.lower() in (".tif", ".tiff"):
            for frame in ImageSequence.Iterator(img):
                yield frame.copy(), img.info.get("dpi")
        else:
            yield ImageOps.exif_transpose(img), img.info.get("dpi")
    finally:
        img.close()


def _image_page_size(size, dpi_info) -> tuple:
    dx = dy = DEFAULT_IMAGE_DPI
    if dpi_info:
        try:
            dx, dy = float(dpi_info[0]), float(dpi_info[1])
        except (TypeError, ValueError, IndexError):
            pass
        if dx < 20 or dx > 2400:
            dx = DEFAULT_IMAGE_DPI
        if dy < 20 or dy > 2400:
            dy = dx
    return size[0] * 72.0 / dx, size[1] * 72.0 / dy


def _image_to_pdf_doc(image_path: Path) -> pymupdf.Document:
    """Gambar -> dokumen PDF di memori.

    JPEG tanpa rotasi EXIF disisipkan apa adanya (tanpa kompres ulang),
    format lain disimpan lossless (PNG) di dalam PDF.
    """
    out = pymupdf.open()
    raw_jpeg: Optional[bytes] = None
    with Image.open(image_path) as probe:
        is_jpeg = probe.format == "JPEG"
        orientation = probe.getexif().get(0x0112, 1) if is_jpeg else 1
        if is_jpeg and orientation in (1, None) and probe.mode in ("RGB", "L"):
            raw_jpeg = image_path.read_bytes()
            w, h = _image_page_size(probe.size, probe.info.get("dpi"))
            page = out.new_page(width=w, height=h)
            page.insert_image(page.rect, stream=raw_jpeg)
            return out
    for frame, dpi_info in _image_frames(image_path):
        frame = _flatten_alpha(frame)
        buf = io.BytesIO()
        frame.save(buf, "PNG", optimize=False, compress_level=6)
        w, h = _image_page_size(frame.size, dpi_info)
        page = out.new_page(width=w, height=h)
        page.insert_image(page.rect, stream=buf.getvalue())
    if len(out) == 0:
        out.close()
        raise ConversionError("Gambar kosong")
    return out


def _image_to_pdf(image_path: Path, output_path: Path) -> Path:
    doc = _image_to_pdf_doc(image_path)
    try:
        doc.save(output_path, garbage=3, deflate=True)
    finally:
        doc.close()
    return output_path


def _image_convert(image_path: Path, output_path: Path, image_format: str, quality: int = 95) -> Path:
    with Image.open(image_path) as src:
        dpi = src.info.get("dpi")
        icc = src.info.get("icc_profile")
        img = ImageOps.exif_transpose(src)
        kwargs = {}
        if dpi:
            kwargs["dpi"] = dpi
        if icc:
            kwargs["icc_profile"] = icc
        if image_format == "jpg":
            img = _flatten_alpha(img)
            img.save(output_path, "JPEG", quality=quality, optimize=True, subsampling=0 if quality >= 90 else 2, **kwargs)
        else:
            if img.mode == "CMYK":
                img = img.convert("RGB")
                kwargs.pop("icc_profile", None)
            img.save(output_path, "PNG", optimize=False, compress_level=6, **kwargs)
    return output_path


# --------------------------------------------------------------------------- Office -> PDF

def find_soffice() -> Optional[str]:
    env = os.environ.get("SOFFICE_PATH")
    if env and Path(env).exists():
        return env
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    candidates = []
    if IS_MAC:
        candidates += [
            "/Applications/LibreOffice.app/Contents/MacOS/soffice",
            str(Path.home() / "Applications/LibreOffice.app/Contents/MacOS/soffice"),
        ]
    elif IS_WINDOWS:
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                candidates.append(str(Path(base) / "LibreOffice" / "program" / "soffice.exe"))
    else:
        candidates += ["/usr/bin/soffice", "/usr/local/bin/soffice", "/opt/libreoffice/program/soffice"]
    for c in candidates:
        if Path(c).exists():
            return c
    return None


def _office_to_pdf_libreoffice(input_path: Path, output_path: Path, soffice: str) -> Path:
    # Profil terpisah per proses agar beberapa konversi bisa jalan paralel.
    with tempfile.TemporaryDirectory(prefix="pdftool_lo_") as tmp:
        tmp_path = Path(tmp)
        profile = (tmp_path / "profile").as_uri()
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        cmd = [
            soffice, f"-env:UserInstallation={profile}",
            "--headless", "--norestore", "--nolockcheck", "--nodefault",
            "--convert-to", "pdf", "--outdir", str(out_dir), str(input_path),
        ]
        kwargs = {}
        if IS_WINDOWS:
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, **kwargs)
        except subprocess.TimeoutExpired as e:
            raise ConversionError("LibreOffice timeout (>10 menit)") from e
        produced = out_dir / f"{input_path.stem}.pdf"
        if not produced.exists():
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise ConversionError("LibreOffice gagal: " + (detail[-1] if detail else f"kode {proc.returncode}"))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(produced), str(output_path))
    return output_path


def _office_to_pdf_msoffice(input_path: Path, output_path: Path) -> Path:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        ext = input_path.suffix.lower()
        if ext in (".docx", ".doc", ".rtf", ".odt"):
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0
            try:
                doc = app.Documents.Open(str(input_path), ReadOnly=True, AddToRecentFiles=False)
                try:
                    # 17 = wdExportFormatPDF; OptimizeFor 0 = print quality
                    doc.ExportAsFixedFormat(str(output_path), 17, OptimizeFor=0,
                                            CreateBookmarks=1, DocStructureTags=True)
                finally:
                    doc.Close(False)
            finally:
                app.Quit()
        elif ext in (".xlsx", ".xls", ".ods"):
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            try:
                wb = app.Workbooks.Open(str(input_path), ReadOnly=True, AddToMru=False)
                try:
                    wb.ExportAsFixedFormat(0, str(output_path), Quality=0)
                finally:
                    wb.Close(False)
            finally:
                app.Quit()
        elif ext in (".pptx", ".ppt", ".odp"):
            app = win32com.client.DispatchEx("PowerPoint.Application")
            try:
                pres = app.Presentations.Open(str(input_path), ReadOnly=True, WithWindow=False)
                try:
                    pres.SaveAs(str(output_path), 32)
                finally:
                    pres.Close()
            finally:
                app.Quit()
        else:
            raise ConversionError(f"Format Office tidak didukung: {ext}")
    finally:
        pythoncom.CoUninitialize()
    return output_path


def _office_to_pdf(input_path: Path, output_path: Path) -> Path:
    input_path = input_path.resolve()
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    errors = []
    if IS_WINDOWS:
        try:
            return _office_to_pdf_msoffice(input_path, output_path)
        except ImportError:
            errors.append("pywin32 tidak tersedia")
        except Exception as e:
            errors.append(f"MS Office: {e}")
    soffice = find_soffice()
    if soffice:
        return _office_to_pdf_libreoffice(input_path, output_path, soffice)
    hint = "Install Microsoft Office atau LibreOffice." if IS_WINDOWS else \
        "Install LibreOffice (https://www.libreoffice.org) untuk konversi Office ke PDF."
    raise ConversionError("; ".join(errors + [hint]))


def office_backend_available() -> bool:
    if find_soffice():
        return True
    if IS_WINDOWS:
        try:
            import win32com.client  # noqa: F401
            return True
        except ImportError:
            return False
    return False


# --------------------------------------------------------------------------- operasi PDF

def _ensure_pdf(input_path: Path, temp_dir: Path) -> Path:
    kind = get_input_kind(input_path)
    if kind == "pdf":
        return input_path
    if kind == "image":
        return _image_to_pdf(input_path, _unique_path(temp_dir, f"{input_path.stem}.pdf"))
    if kind == "office":
        return _office_to_pdf(input_path, _unique_path(temp_dir, f"{input_path.stem}.pdf"))
    raise ConversionError(f"Tidak bisa diubah ke PDF: {input_path.name}")


def merge_to_pdf(input_paths: List[Path], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    merged = pymupdf.open()
    try:
        with tempfile.TemporaryDirectory(prefix="pdftool_merge_") as tmp:
            temp_dir = Path(tmp)
            for path in input_paths:
                if get_input_kind(path) == "image":
                    src = _image_to_pdf_doc(path)
                else:
                    src = _open_pdf(_ensure_pdf(path, temp_dir))
                try:
                    start = len(merged)
                    merged.insert_pdf(src)
                    # Bookmark per file agar mudah navigasi.
                    toc = merged.get_toc(simple=True)
                    toc.append([1, path.stem, start + 1])
                    merged.set_toc(toc)
                finally:
                    src.close()
        merged.save(output_path, garbage=3, deflate=True, use_objstms=1)
    finally:
        merged.close()
    return output_path


def split_pdf(pdf_path: Path, output_dir: Path) -> List[Path]:
    output_dir = output_dir / pdf_path.stem
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: List[Path] = []
    doc = _open_pdf(pdf_path)
    try:
        total = len(doc)
        for i in range(total):
            new_doc = pymupdf.open()
            try:
                new_doc.insert_pdf(doc, from_page=i, to_page=i)
                out = output_dir / _page_name(pdf_path.stem, i + 1, total, "pdf")
                new_doc.save(out, garbage=3, deflate=True)
            finally:
                new_doc.close()
            outputs.append(out)
    finally:
        doc.close()
    return outputs


COMPRESS_LEVELS = {
    # nama: (dpi_threshold, dpi_target, jpeg_quality) ; None = tanpa resampling gambar
    "lossless": None,
    "medium": (200, 150, 80),
    "high": (120, 96, 65),
}


def compress_pdf(pdf_path: Path, output_path: Path, level: str = "medium") -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    original_size = pdf_path.stat().st_size
    doc = _open_pdf(pdf_path)
    try:
        params = COMPRESS_LEVELS.get(level)
        if params:
            threshold, target, q = params
            try:
                doc.rewrite_images(dpi_threshold=threshold, dpi_target=target, quality=q)
            except Exception:
                pass  # versi PyMuPDF lama: lanjut tanpa resampling gambar
        try:
            doc.subset_fonts()
        except Exception:
            pass
        tmp_out = output_path.with_name(output_path.name + ".tmp")
        doc.save(tmp_out, garbage=4, deflate=True, deflate_images=True,
                 deflate_fonts=True, use_objstms=1, clean=True)
    finally:
        doc.close()
    # Kalau hasilnya justru lebih besar, pakai file asli.
    if tmp_out.stat().st_size >= original_size:
        tmp_out.unlink(missing_ok=True)
        shutil.copy2(pdf_path, output_path)
    else:
        os.replace(tmp_out, output_path)
    return output_path


# --------------------------------------------------------------------------- API

def get_input_kind(path: Path) -> str:
    return SUPPORTED_INPUT.get(path.suffix.lower().lstrip("."), "unknown")


def compatible_outputs(input_path: Path) -> List[str]:
    kind = get_input_kind(input_path)
    if kind == "pdf":
        return ["png", "jpg", "docx", "xlsx", "pptx"]
    if kind == "image":
        return ["pdf", "png", "jpg"]
    if kind == "office":
        return ["pdf"]
    return []


def convert_file(input_path: Path, output_dir: Path, output_format: str,
                 dpi: int = 300, quality: int = 95) -> List[Path]:
    kind = get_input_kind(input_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = input_path.stem

    if kind == "pdf":
        if output_format in ("png", "jpg"):
            return _pdf_to_images(input_path, output_dir, output_format, dpi, quality)
        if output_format == "docx":
            return [_pdf_to_docx(input_path, _unique_path(output_dir, f"{stem}.docx"))]
        if output_format == "xlsx":
            return [_pdf_to_xlsx(input_path, _unique_path(output_dir, f"{stem}.xlsx"))]
        if output_format == "pptx":
            return [_pdf_to_pptx(input_path, _unique_path(output_dir, f"{stem}.pptx"), dpi=min(dpi, 200))]
    elif kind == "image":
        if output_format == "pdf":
            return [_image_to_pdf(input_path, _unique_path(output_dir, f"{stem}.pdf"))]
        if output_format in ("png", "jpg"):
            return [_image_convert(input_path, _unique_path(output_dir, f"{stem}.{output_format}"),
                                   output_format, quality)]
    elif kind == "office" and output_format == "pdf":
        return [_office_to_pdf(input_path, _unique_path(output_dir, f"{stem}.pdf"))]

    raise ConversionError(f"{input_path.name}: konversi ke {output_format.upper()} tidak didukung")


def run_job(job: dict) -> str:
    """Dijalankan di proses worker. Mengembalikan pesan sukses."""
    t = job["type"]
    if t == "convert":
        outs = convert_file(job["input"], job["output_dir"], job["format"], job["dpi"], job["quality"])
        return f"{job['input'].name} -> {job['format'].upper()} ({len(outs)} file)"
    if t == "merge":
        merge_to_pdf(job["inputs"], job["output_path"])
        return f"Gabung {len(job['inputs'])} file -> {job['output_path'].name}"
    if t == "split":
        outs = split_pdf(job["input"], job["output_dir"])
        return f"Pisah {job['input'].name} -> {len(outs)} halaman"
    if t == "compress":
        before = job["input"].stat().st_size
        out = compress_pdf(job["input"], job["output_path"], job.get("level", "medium"))
        after = out.stat().st_size
        pct = (1 - after / before) * 100 if before else 0
        return f"Kompres {job['input'].name}: {_fmt_size(before)} -> {_fmt_size(after)} (-{pct:.0f}%)"
    raise ConversionError(f"Job tidak dikenal: {t}")


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"
