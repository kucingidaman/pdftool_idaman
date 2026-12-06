// Kompres PDF memakai pdf_clean_file milik MuPDF: resampling + kompres ulang
// gambar, subset font, buang objek tak terpakai, object stream.
// Belum dibungkus crate `mupdf`, jadi dipanggil lewat shim ini.
// Setiap panggilan memakai fz_context sendiri: aman dari banyak thread, dan
// error MuPDF (longjmp) tertangkap di sini oleh fz_try, tidak pernah lewat Rust.
#include <stdio.h>
#include <string.h>
#include "mupdf/fitz.h"
#include "mupdf/pdf.h"

// Kembalikan 0 kalau sukses; selain itu pesan error ditulis ke `err`.
int pdftool_compress_pdf(const char *infile, const char *outfile,
                         int dpi_threshold, int dpi_target, int jpeg_quality,
                         char *err, size_t err_len)
{
    fz_context *ctx = fz_new_context(NULL, NULL, FZ_STORE_DEFAULT);
    int rc = 0;
    char quality[16];
    pdf_clean_options opts;

    if (!ctx) {
        snprintf(err, err_len, "cannot create MuPDF context");
        return 1;
    }
    memset(&opts, 0, sizeof(opts));
    opts.write = pdf_default_write_options;
    opts.write.do_garbage = 4;
    opts.write.do_compress = 1;
    opts.write.do_compress_images = 1;
    opts.write.do_compress_fonts = 1;
    opts.write.do_use_objstms = 1;
    opts.write.do_clean = 1;
    opts.subset_fonts = 1;
    opts.structure = PDF_CLEAN_STRUCTURE_KEEP;

    if (dpi_threshold > 0 && dpi_target > 0) {
        snprintf(quality, sizeof(quality), "%d", jpeg_quality);
        pdf_image_rewriter_options *im = &opts.image;
        im->color_lossless_image_subsample_method = FZ_SUBSAMPLE_BICUBIC;
        im->color_lossy_image_subsample_method = FZ_SUBSAMPLE_BICUBIC;
        im->color_lossless_image_subsample_threshold = dpi_threshold;
        im->color_lossless_image_subsample_to = dpi_target;
        im->color_lossy_image_subsample_threshold = dpi_threshold;
        im->color_lossy_image_subsample_to = dpi_target;
        im->color_lossless_image_recompress_method = FZ_RECOMPRESS_JPEG;
        im->color_lossy_image_recompress_method = FZ_RECOMPRESS_JPEG;
        im->color_lossy_image_recompress_quality = quality;
        im->color_lossless_image_recompress_quality = quality;
        im->gray_lossless_image_subsample_method = FZ_SUBSAMPLE_BICUBIC;
        im->gray_lossy_image_subsample_method = FZ_SUBSAMPLE_BICUBIC;
        im->gray_lossless_image_subsample_threshold = dpi_threshold;
        im->gray_lossless_image_subsample_to = dpi_target;
        im->gray_lossy_image_subsample_threshold = dpi_threshold;
        im->gray_lossy_image_subsample_to = dpi_target;
        im->gray_lossless_image_recompress_method = FZ_RECOMPRESS_JPEG;
        im->gray_lossy_image_recompress_method = FZ_RECOMPRESS_JPEG;
        im->gray_lossy_image_recompress_quality = quality;
        im->gray_lossless_image_recompress_quality = quality;
        im->recompress_when = FZ_RECOMPRESS_WHEN_SMALLER;
    }

    fz_try(ctx)
    {
        fz_register_document_handlers(ctx);
        pdf_clean_file(ctx, (char *)infile, (char *)outfile, NULL, &opts, 0, NULL);
    }
    fz_catch(ctx)
    {
        snprintf(err, err_len, "%s", fz_caught_message(ctx));
        rc = 1;
    }
    fz_drop_context(ctx);
    return rc;
}
