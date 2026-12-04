import os
from pathlib import Path
from typing import List

import pythoncom
import pymupdf
from PIL import Image
import pdfplumber
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches
import win32com.client


SUPPORTED_INPUT = {
    "pdf": "pdf",
    "png": "image", "jpg": "image", "jpeg": "image", "bmp": "image",
    "gif": "image", "tiff": "image", "webp": "image",
    "docx": "office", "xlsx": "office", "pptx": "office",
}

OUTPUT_FORMATS = ["png", "jpg", "pdf", "docx", "xlsx", "pptx"]


def _unique_path(directory: Path, filename: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    i = 1
    while True:
        new_candidate = directory / f"{stem}_{i}{suffix}"
        if not new_candidate.exists():
            return new_candidate
        i += 1


def _pdf_to_images(pdf_path: Path, output_dir: Path, image_format: str, dpi: int, quality: int) -> List[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    outputs: List[Path] = []
    zoom = dpi / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)
    try:
        for i, page in enumerate(doc, start=1):
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            if image_format == "png":
                out = output_dir / f"{pdf_path.stem}_page_{i}.png"
                pix.save(str(out))
            else:
                tmp = output_dir / f"{pdf_path.stem}_page_{i}_tmp.png"
                pix.save(str(tmp))
                img = Image.open(tmp)
                if img.mode != "RGB":
                    img = img.convert("RGB")
                out = output_dir / f"{pdf_path.stem}_page_{i}.jpg"
                img.save(out, "JPEG", quality=quality)
                img.close()
                tmp.unlink(missing_ok=True)
            outputs.append(out)
    finally:
        doc.close()
    return outputs


def _pdf_to_docx(pdf_path: Path, output_path: Path) -> Path:
    from pdf2docx import Converter
    cv = Converter(str(pdf_path))
    try:
        cv.convert(str(output_path))
    finally:
        cv.close()
    return output_path


def _pdf_to_xlsx(pdf_path: Path, output_path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    row_idx = 1
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables()
            if tables:
                for table in tables:
                    for row in table:
                        for col_idx, cell in enumerate(row, start=1):
                            ws.cell(row=row_idx, column=col_idx, value=cell)
                        row_idx += 1
                    row_idx += 1
            else:
                text = page.extract_text()
                if text:
                    for line in text.splitlines():
                        ws.cell(row=row_idx, column=1, value=line)
                        row_idx += 1
    wb.save(output_path)
    return output_path


def _pdf_to_pptx(pdf_path: Path, output_path: Path, dpi: int = 150) -> Path:
    doc = pymupdf.open(pdf_path)
    prs = Presentation()
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]
    try:
        for page in doc:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
            tmp = output_path.parent / f"{pdf_path.stem}_slide_{page.number + 1}.png"
            pix.save(str(tmp))
            slide = prs.slides.add_slide(blank_layout)
            slide.shapes.add_picture(str(tmp), 0, 0, prs.slide_width, prs.slide_height)
            tmp.unlink(missing_ok=True)
    finally:
        doc.close()
    prs.save(output_path)
    return output_path


def _image_to_pdf(image_path: Path, output_path: Path) -> Path:
    img = Image.open(image_path)
    try:
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.save(output_path, "PDF", resolution=100.0)
    finally:
        img.close()
    return output_path


def _image_convert(image_path: Path, output_path: Path, image_format: str) -> Path:
    img = Image.open(image_path)
    try:
        if image_format == "jpg" and img.mode in ("RGBA", "P", "LA"):
            img = img.convert("RGB")
        save_format = "JPEG" if image_format == "jpg" else "PNG"
        img.save(output_path, save_format)
    finally:
        img.close()
    return output_path


def _office_to_pdf(input_path: Path, output_path: Path) -> Path:
    pythoncom.CoInitialize()
    input_path = input_path.resolve()
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        ext = input_path.suffix.lower()
        if ext == ".docx":
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            try:
                doc = app.Documents.Open(str(input_path))
                try:
                    doc.SaveAs(str(output_path), FileFormat=17)
                finally:
                    doc.Close(False)
            finally:
                app.Quit()
        elif ext == ".xlsx":
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            try:
                wb = app.Workbooks.Open(str(input_path))
                try:
                    wb.ExportAsFixedFormat(0, str(output_path))
                finally:
                    wb.Close(False)
            finally:
                app.Quit()
        elif ext == ".pptx":
            app = win32com.client.DispatchEx("PowerPoint.Application")
            try:
                pres = app.Presentations.Open(str(input_path), WithWindow=False)
                try:
                    pres.SaveAs(str(output_path), FileFormat=32)
                finally:
                    pres.Close()
            finally:
                app.Quit()
        else:
            raise ValueError(f"Unsupported office format: {ext}")
    finally:
        pythoncom.CoUninitialize()
    return output_path


def _ensure_pdf(input_path: Path, temp_dir: Path) -> Path:
    ext = input_path.suffix.lower().lstrip(".")
    if ext == "pdf":
        return input_path
    kind = get_input_kind(input_path)
    if kind == "image":
        out = temp_dir / f"{input_path.stem}.pdf"
        _image_to_pdf(input_path, out)
        return out
    if kind == "office":
        out = temp_dir / f"{input_path.stem}.pdf"
        _office_to_pdf(input_path, out)
        return out
    raise ValueError(f"Cannot convert {input_path.name} to PDF")


def merge_to_pdf(input_paths: List[Path], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = output_path.parent / "_merge_temp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    merged = pymupdf.open()
    try:
        for path in input_paths:
            pdf_path = _ensure_pdf(path, temp_dir)
            src = pymupdf.open(pdf_path)
            try:
                merged.insert_pdf(src)
            finally:
                src.close()
        merged.save(output_path, garbage=4, deflate=True)
    finally:
        merged.close()
        for f in temp_dir.glob("*.pdf"):
            f.unlink(missing_ok=True)
        temp_dir.rmdir()
    return output_path


def split_pdf(pdf_path: Path, output_dir: Path) -> List[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    outputs: List[Path] = []
    try:
        for i in range(len(doc)):
            new_doc = pymupdf.open()
            new_doc.insert_pdf(doc, from_page=i, to_page=i)
            out = output_dir / f"{pdf_path.stem}_page_{i + 1}.pdf"
            new_doc.save(out, garbage=4, deflate=True)
            new_doc.close()
            outputs.append(out)
    finally:
        doc.close()
    return outputs


def compress_pdf(pdf_path: Path, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    try:
        doc.save(output_path, garbage=4, deflate=True)
    finally:
        doc.close()
    return output_path


def get_input_kind(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    return SUPPORTED_INPUT.get(ext, "unknown")


def compatible_outputs(input_path: Path) -> List[str]:
    kind = get_input_kind(input_path)
    if kind == "pdf":
        return ["png", "jpg", "docx", "xlsx", "pptx"]
    if kind == "image":
        return ["pdf", "png", "jpg"]
    if kind == "office":
        return ["pdf"]
    return []


def convert_file(input_path: Path, output_dir: Path, output_format: str, dpi: int = 300, quality: int = 95) -> List[Path]:
    ext = input_path.suffix.lower().lstrip(".")
    kind = get_input_kind(input_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    results: List[Path] = []

    if kind == "pdf":
        if output_format in ("png", "jpg"):
            results = _pdf_to_images(input_path, output_dir, output_format, dpi, quality)
        elif output_format == "docx":
            out = _unique_path(output_dir, f"{input_path.stem}.docx")
            _pdf_to_docx(input_path, out)
            results = [out]
        elif output_format == "xlsx":
            out = _unique_path(output_dir, f"{input_path.stem}.xlsx")
            _pdf_to_xlsx(input_path, out)
            results = [out]
        elif output_format == "pptx":
            out = _unique_path(output_dir, f"{input_path.stem}.pptx")
            _pdf_to_pptx(input_path, out, dpi=min(dpi, 200))
            results = [out]
    elif kind == "image":
        if output_format == "pdf":
            out = _unique_path(output_dir, f"{input_path.stem}.pdf")
            _image_to_pdf(input_path, out)
            results = [out]
        elif output_format in ("png", "jpg"):
            fmt = output_format
            if ext == "jpeg" and fmt == "jpg":
                out = _unique_path(output_dir, f"{input_path.stem}.jpg")
            else:
                out = _unique_path(output_dir, f"{input_path.stem}.{fmt}")
            _image_convert(input_path, out, fmt)
            results = [out]
    elif kind == "office" and output_format == "pdf":
        out = _unique_path(output_dir, f"{input_path.stem}.pdf")
        _office_to_pdf(input_path, out)
        results = [out]

    return results
