//! Nama file output: tidak pernah menimpa file yang sudah ada.

use std::path::{Path, PathBuf};

use crate::{Ctx, Result};

pub fn stem(p: &Path) -> String {
    p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_else(|| "output".into())
}

pub fn ensure_dir(dir: &Path, ctx: &Ctx) -> Result<()> {
    std::fs::create_dir_all(dir).map_err(|e| ctx.err("err_write", &[("err", format!("{}: {e}", dir.display()))]))
}

/// `dir/name`, atau `dir/stem_1.ext`, `dir/stem_2.ext`, ... kalau sudah ada.
pub fn unique_path(dir: &Path, name: &str) -> PathBuf {
    let cand = dir.join(name);
    if !cand.exists() {
        return cand;
    }
    let p = Path::new(name);
    let stem = p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let ext = p.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
    (1..)
        .map(|i| dir.join(format!("{stem}_{i}{ext}")))
        .find(|c| !c.exists())
        .expect("infinite iterator")
}

/// `stem_page_01.ext`; lebar angka mengikuti jumlah halaman (minimal 2 digit).
pub fn page_name(stem: &str, index: usize, total: usize, ext: &str) -> String {
    let width = total.to_string().len().max(2);
    format!("{stem}_page_{index:0width$}.{ext}")
}

/// Bandingkan path tanpa peduli huruf besar/kecil di Windows/macOS.
pub fn same_file_key(p: &Path) -> String {
    let abs = std::fs::canonicalize(p).unwrap_or_else(|_| p.to_path_buf());
    let s = abs.to_string_lossy().into_owned();
    if cfg!(any(windows, target_os = "macos")) {
        s.to_lowercase()
    } else {
        s
    }
}

/// Path sementara di folder yang sama (rename atomik setelah selesai).
pub fn tmp_sibling(p: &Path) -> PathBuf {
    let mut name = p.file_name().map(|n| n.to_os_string()).unwrap_or_default();
    name.push(".tmp");
    p.with_file_name(name)
}

/// MuPDF menerima path sebagai &str.
pub fn path_str<'a>(p: &'a Path, ctx: &Ctx) -> Result<&'a str> {
    p.to_str().ok_or_else(|| ctx.err("err_write", &[("err", format!("non-UTF-8 path: {}", p.display()))]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names() {
        assert_eq!(page_name("a", 1, 3, "png"), "a_page_01.png");
        assert_eq!(page_name("a", 7, 120, "jpg"), "a_page_007.jpg");
        let dir = tempfile::tempdir().unwrap();
        let p1 = unique_path(dir.path(), "x.pdf");
        assert_eq!(p1.file_name().unwrap(), "x.pdf");
        std::fs::write(&p1, b"1").unwrap();
        assert_eq!(unique_path(dir.path(), "x.pdf").file_name().unwrap(), "x_1.pdf");
    }
}
