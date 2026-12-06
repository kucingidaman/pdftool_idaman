//! Teks dua bahasa dari `rust/i18n.json` (dipakai juga oleh tampilan).

use std::collections::HashMap;
use std::sync::OnceLock;

use serde::{Deserialize, Serialize};

pub const I18N_JSON: &str = include_str!("../../i18n.json");

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum Lang {
    Id,
    #[default]
    En,
}

impl Lang {
    /// Indonesia/Melayu -> Indonesia, selain itu English. Env PDFTOOL_LANG=id|en memaksa.
    pub fn detect(locale: Option<&str>) -> Lang {
        if let Ok(forced) = std::env::var("PDFTOOL_LANG") {
            match forced.to_ascii_lowercase().as_str() {
                "id" => return Lang::Id,
                "en" => return Lang::En,
                _ => {}
            }
        }
        let l = locale.unwrap_or("").to_ascii_lowercase();
        if l.starts_with("id") || l.starts_with("in") || l.starts_with("ms") {
            Lang::Id
        } else {
            Lang::En
        }
    }

    pub fn code(self) -> &'static str {
        match self {
            Lang::Id => "id",
            Lang::En => "en",
        }
    }
}

type Table = HashMap<String, HashMap<String, String>>;

fn table() -> &'static Table {
    static T: OnceLock<Table> = OnceLock::new();
    T.get_or_init(|| serde_json::from_str(I18N_JSON).expect("i18n.json valid"))
}

/// Semua teks untuk satu bahasa (dikirim ke tampilan).
pub fn strings(lang: Lang) -> HashMap<String, String> {
    table()
        .iter()
        .filter_map(|(k, v)| v.get(lang.code()).map(|s| (k.clone(), s.clone())))
        .collect()
}

/// Ambil teks dan isi `{nama}`. Kalau `n` = 1 dan ada kunci `<key>_1`, pakai bentuk tunggal.
pub fn tr(lang: Lang, key: &str, args: &[(&str, String)]) -> String {
    let t = table();
    let mut k = key.to_string();
    if args.iter().any(|(n, v)| *n == "n" && v == "1") && t.contains_key(&format!("{key}_1")) {
        k = format!("{key}_1");
    }
    let mut s = t
        .get(&k)
        .and_then(|v| v.get(lang.code()))
        .cloned()
        .unwrap_or_else(|| key.to_string());
    for (name, val) in args {
        s = s.replace(&format!("{{{name}}}"), val);
    }
    s
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn plural_and_args() {
        assert_eq!(tr(Lang::En, "res_split", &[("name", "a.pdf".into()), ("n", "1".into())]), "Split a.pdf -> 1 page");
        assert_eq!(tr(Lang::En, "res_split", &[("name", "a.pdf".into()), ("n", "3".into())]), "Split a.pdf -> 3 pages");
        assert_eq!(tr(Lang::Id, "err_password", &[]), "PDF terkunci password");
    }

    #[test]
    fn detect() {
        assert_eq!(Lang::detect(Some("id-ID")), Lang::Id);
        assert_eq!(Lang::detect(Some("ms_MY")), Lang::Id);
        assert_eq!(Lang::detect(Some("en-US")), Lang::En);
        assert_eq!(Lang::detect(None), Lang::En);
    }
}
