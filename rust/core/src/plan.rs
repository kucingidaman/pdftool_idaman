//! Dari daftar input + pilihan di tampilan menjadi daftar job.
//! Pengganti `_scan_folder`, `_build_jobs`, dan `_base_output` di `src/gui.py`.

use std::collections::HashSet;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::{compatible_outputs, input_kind, paths, CompressLevel, Job, Kind, IMAGE_EXTS, OFFICE_EXTS};

/// Satu file di daftar input.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Entry {
    pub path: PathBuf,
    /// Path relatif yang ditampilkan; subfoldernya dipakai lagi di output.
    pub rel: PathBuf,
    /// Folder default untuk output kalau entri ini yang pertama ditambahkan.
    pub base: PathBuf,
    pub kind: Kind,
}

fn supported(p: &Path) -> bool {
    let ext = p.extension().and_then(|e| e.to_str()).map(|e| e.to_ascii_lowercase()).unwrap_or_default();
    ext == "pdf" || IMAGE_EXTS.contains(&ext.as_str()) || OFFICE_EXTS.contains(&ext.as_str())
}

/// File tersembunyi, file kunci Office (`~$a.docx`), dan `._` dari macOS dilewati.
fn hidden(p: &Path) -> bool {
    p.file_name().and_then(|n| n.to_str()).is_some_and(|n| n.starts_with('.') || n.starts_with("~$"))
}

/// Ubah path yang diseret/dipilih jadi entri. Folder dipindai rekursif, urut nama.
pub fn scan(paths_in: &[PathBuf]) -> Vec<Entry> {
    let mut out = Vec::new();
    for p in paths_in {
        if p.is_dir() {
            let base = p.parent().map(Path::to_path_buf).unwrap_or_else(|| p.clone());
            let walker = walkdir::WalkDir::new(p).sort_by_file_name().into_iter();
            for e in walker.filter_entry(|e| e.depth() == 0 || !hidden(e.path())).flatten() {
                let path = e.path();
                if e.file_type().is_file() && supported(path) {
                    let rel = path.strip_prefix(p).unwrap_or(path).to_path_buf();
                    out.push(Entry { path: path.to_path_buf(), rel, base: base.clone(), kind: input_kind(path) });
                }
            }
        } else if p.is_file() && supported(p) && !hidden(p) {
            let base = p.parent().map(Path::to_path_buf).unwrap_or_default();
            let rel = PathBuf::from(p.file_name().unwrap_or_default());
            out.push(Entry { path: p.clone(), rel, base, kind: input_kind(p) });
        }
    }
    out
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    #[default]
    Convert,
    Merge,
    Split,
    Compress,
}

/// Pilihan dari tampilan.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Request {
    pub entries: Vec<Entry>,
    pub mode: Mode,
    pub formats: Vec<String>,
    pub dpi: u32,
    pub quality: u8,
    pub level: CompressLevel,
    pub folder_name: String,
    /// None = di sebelah file/folder input pertama.
    pub output_parent: Option<PathBuf>,
}

pub fn valid_folder_name(name: &str) -> bool {
    let n = name.trim();
    !n.is_empty() && n != "." && n != ".." && !n.chars().any(|c| "<>:\"/\\|?*".contains(c) || c.is_control())
}

/// Folder output utama: `<induk>/<nama folder>`.
pub fn base_output(req: &Request) -> Option<PathBuf> {
    let parent = req.output_parent.clone().or_else(|| req.entries.first().map(|e| e.base.clone()))?;
    Some(parent.join(req.folder_name.trim()))
}

/// Apakah ada file Office yang perlu diubah ke PDF dengan pilihan ini.
pub fn needs_office(req: &Request) -> bool {
    req.entries.iter().any(|e| e.kind == Kind::Office)
        && (req.mode == Mode::Merge || (req.mode == Mode::Convert && req.formats.iter().any(|f| f == "pdf")))
}

pub fn build_jobs(req: &Request, office_ok: bool) -> Vec<Job> {
    let Some(base) = base_output(req) else { return vec![] };
    let out_dir_for = |rel: &Path| match rel.parent() {
        Some(p) if !p.as_os_str().is_empty() => base.join(p),
        _ => base.clone(),
    };
    let usable = |e: &&Entry| e.kind != Kind::Office || office_ok;
    let mut jobs = Vec::new();
    match req.mode {
        Mode::Convert => {
            for e in req.entries.iter().filter(usable) {
                let compat = compatible_outputs(&e.path);
                for fmt in req.formats.iter().filter(|f| compat.contains(&f.as_str())) {
                    jobs.push(Job::Convert {
                        input: e.path.clone(),
                        output_dir: out_dir_for(&e.rel),
                        format: fmt.clone(),
                        dpi: req.dpi.clamp(36, 1200),
                        quality: req.quality.clamp(1, 100),
                    });
                }
            }
        }
        Mode::Merge => {
            let inputs: Vec<PathBuf> = req.entries.iter().filter(usable).filter(|e| e.kind != Kind::Unknown).map(|e| e.path.clone()).collect();
            if !inputs.is_empty() {
                jobs.push(Job::Merge { inputs, output_path: base.join("merged.pdf") });
            }
        }
        Mode::Split => {
            for e in req.entries.iter().filter(|e| e.kind == Kind::Pdf) {
                jobs.push(Job::Split { input: e.path.clone(), output_dir: out_dir_for(&e.rel) });
            }
        }
        Mode::Compress => {
            for e in req.entries.iter().filter(|e| e.kind == Kind::Pdf) {
                let name = e.path.file_name().unwrap_or_default();
                jobs.push(Job::Compress { input: e.path.clone(), output_path: out_dir_for(&e.rel).join(name), level: req.level });
            }
        }
    }

    // Jangan pernah menimpa file sumber atau file yang sudah ada; dua job juga tidak boleh menulis ke file yang sama.
    let sources: HashSet<String> = req.entries.iter().map(|e| paths::same_file_key(&e.path)).collect();
    let mut taken: HashSet<String> = HashSet::new();
    for job in &mut jobs {
        if let Job::Merge { output_path, .. } | Job::Compress { output_path, .. } = job {
            let busy = |p: &Path, taken: &HashSet<String>| {
                let k = paths::same_file_key(p);
                p.exists() || sources.contains(&k) || taken.contains(&k)
            };
            if busy(output_path, &taken) {
                let stem = paths::stem(output_path);
                let ext = output_path.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
                let dir = output_path.parent().map(Path::to_path_buf).unwrap_or_default();
                *output_path = (1..).map(|i| dir.join(format!("{stem}_{i}{ext}"))).find(|c| !busy(c, &taken)).expect("infinite");
            }
            taken.insert(paths::same_file_key(output_path));
        }
    }
    // Job berat (Office) duluan agar total waktu lebih pendek.
    jobs.sort_by_key(Job::weight);
    jobs
}

#[cfg(test)]
mod tests {
    use super::*;

    fn req(entries: Vec<Entry>, mode: Mode, formats: &[&str]) -> Request {
        Request {
            entries,
            mode,
            formats: formats.iter().map(|s| s.to_string()).collect(),
            dpi: 200,
            quality: 90,
            level: CompressLevel::Medium,
            folder_name: "out".into(),
            output_parent: None,
        }
    }

    #[test]
    fn scan_keeps_structure_and_skips_hidden() {
        let d = tempfile::tempdir().unwrap();
        let root = d.path().join("docs");
        std::fs::create_dir_all(root.join("sub")).unwrap();
        std::fs::create_dir_all(root.join(".git")).unwrap();
        for f in ["b.pdf", "a.png", "sub/c.docx", "~$c.docx", ".hidden.pdf", "x.txt", ".git/z.pdf"] {
            std::fs::write(root.join(f), b"x").unwrap();
        }
        let e = scan(&[root.clone()]);
        let rels: Vec<_> = e.iter().map(|e| e.rel.to_string_lossy().replace('\\', "/")).collect();
        assert_eq!(rels, ["a.png", "b.pdf", "sub/c.docx"]);
        assert!(e.iter().all(|e| e.base == d.path()));
        assert_eq!(e[2].kind, Kind::Office);
    }

    #[test]
    fn jobs_follow_modes() {
        let d = tempfile::tempdir().unwrap();
        let root = d.path().join("in");
        std::fs::create_dir_all(root.join("sub")).unwrap();
        for f in ["a.pdf", "sub/b.png", "c.docx"] {
            std::fs::write(root.join(f), b"x").unwrap();
        }
        let entries = scan(&[root.clone()]);
        let base = d.path().join("out");

        let jobs = build_jobs(&req(entries.clone(), Mode::Convert, &["png", "pdf"]), false);
        // a.pdf -> png; sub/b.png -> png + pdf; c.docx dilewati (tanpa Office).
        assert_eq!(jobs.len(), 3);
        assert!(jobs.iter().any(|j| matches!(j, Job::Convert { output_dir, format, .. } if *output_dir == base.join("sub") && format == "pdf")));
        assert_eq!(build_jobs(&req(entries.clone(), Mode::Convert, &["png", "pdf"]), true).len(), 4);

        let jobs = build_jobs(&req(entries.clone(), Mode::Merge, &[]), true);
        match &jobs[..] {
            [Job::Merge { inputs, output_path }] => {
                assert_eq!(inputs.len(), 3);
                assert_eq!(*output_path, base.join("merged.pdf"));
            }
            _ => panic!("{jobs:?}"),
        }
        assert_eq!(build_jobs(&req(entries.clone(), Mode::Split, &[]), true).len(), 1);

        // Kompres ke folder sumber dengan nama yang sama: tidak boleh menimpa.
        let mut r = req(entries, Mode::Compress, &[]);
        r.output_parent = Some(d.path().to_path_buf());
        r.folder_name = "in".into();
        match &build_jobs(&r, true)[..] {
            [Job::Compress { output_path, .. }] => assert_eq!(*output_path, root.join("a_1.pdf")),
            j => panic!("{j:?}"),
        }
    }

    #[test]
    fn folder_names() {
        assert!(valid_folder_name("Hasil Konversi"));
        assert!(!valid_folder_name(" "));
        assert!(!valid_folder_name("a/b"));
        assert!(!valid_folder_name(".."));
    }
}
