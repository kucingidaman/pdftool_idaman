"""Uji cepat tanpa jendela: `PDFOfficeConverter --selftest`.

Dipakai CI untuk memastikan hasil build (exe/app) lengkap: semua modul ikut
terbungkus dan proses worker paralel bisa jalan. Exit code 0 = lolos.
"""
import multiprocessing
import sys
import tempfile
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path


def _make_samples(folder: Path):
    import pymupdf
    from PIL import Image

    pdf = folder / "sample.pdf"
    doc = pymupdf.open()
    for i in range(2):
        page = doc.new_page()
        page.insert_text((72, 72), f"Self test page {i + 1}", fontsize=18)
        for r in range(3):
            for c in range(3):
                rect = pymupdf.Rect(72 + c * 100, 100 + r * 20, 172 + c * 100, 120 + r * 20)
                page.draw_rect(rect)
                page.insert_textbox(rect + (3, 3, 0, 0), f"{r}{c}", fontsize=9)
    doc.save(pdf)
    doc.close()
    png = folder / "sample.png"
    Image.new("RGBA", (120, 80), (0, 0, 255, 128)).save(png)
    return pdf, png


def run() -> int:
    from .converters import run_job

    with tempfile.TemporaryDirectory(prefix="pdftool_selftest_") as tmp:
        tmp = Path(tmp)
        pdf, png = _make_samples(tmp)
        out = tmp / "out"
        base = {"output_dir": out, "dpi": 72, "quality": 85, "lang": "en"}
        jobs = [dict(base, type="convert", input=pdf, format=f) for f in ("png", "jpg", "docx", "xlsx", "pptx")]
        jobs += [dict(base, type="convert", input=png, format=f) for f in ("pdf", "jpg")]
        jobs.append({"type": "merge", "inputs": [pdf, png], "output_path": out / "merged.pdf", "lang": "en"})
        jobs.append({"type": "split", "input": pdf, "output_dir": out, "lang": "en"})
        jobs.append({"type": "compress", "input": pdf, "output_path": out / "small.pdf", "lang": "en"})
        failed = 0
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=2, mp_context=ctx) as ex:
            for job, fut in [(j, ex.submit(run_job, j)) for j in jobs]:
                try:
                    print("OK  ", fut.result(timeout=300), flush=True)
                except Exception:
                    failed += 1
                    print("FAIL", job["type"], job.get("format", ""), flush=True)
                    traceback.print_exc()
        print(f"selftest: {len(jobs) - failed}/{len(jobs)} passed", flush=True)
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
