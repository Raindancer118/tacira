//! Local dictation history: one JSON file per dictation. Nothing leaves the machine; old entries are
//! pruned after the retention period because medical dictations contain patient data.
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::settings::write_atomic;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Dictation {
    pub id: String,
    /// unix seconds
    pub started: i64,
    pub profile: String,
    pub text: String,
}

impl Dictation {
    pub fn new(started: i64, profile: &str) -> Self {
        // id from start time plus a counter-free suffix; two dictations in the same second get distinct ids
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.subsec_nanos()).unwrap_or(0);
        Self { id: format!("{started}-{nanos:09}"), started, profile: profile.into(), text: String::new() }
    }

    pub fn words(&self) -> usize {
        self.text.split_whitespace().filter(|w| w.chars().any(char::is_alphanumeric)).count()
    }

    pub fn title(&self) -> String {
        let flat = self.text.split_whitespace().collect::<Vec<_>>().join(" ");
        if flat.is_empty() {
            return "(leer)".into();
        }
        let chars: Vec<char> = flat.chars().collect();
        if chars.len() <= 60 { flat } else { format!("{}…", chars[..59].iter().collect::<String>().trim_end()) }
    }

    /// Mirrors what was typed: appended pieces and backspaces from "streich das".
    pub fn push(&mut self, piece: &str) {
        self.text.push_str(piece);
    }

    pub fn backspace(&mut self, chars: usize) {
        for _ in 0..chars {
            self.text.pop();
        }
    }
}

pub struct History {
    dir: PathBuf,
}

impl History {
    pub fn open(dir: &Path) -> std::io::Result<Self> {
        std::fs::create_dir_all(dir)?;
        Ok(Self { dir: dir.to_path_buf() })
    }

    fn file(&self, id: &str) -> PathBuf {
        // ids are generated here, but never trust a path component
        let safe: String = id.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-').collect();
        self.dir.join(format!("{safe}.json"))
    }

    pub fn save(&self, d: &Dictation) -> std::io::Result<()> {
        if d.text.trim().is_empty() {
            return self.delete(&d.id);
        }
        write_atomic(&self.file(&d.id), &serde_json::to_vec_pretty(d).map_err(std::io::Error::other)?)
    }

    pub fn list(&self) -> Vec<Dictation> {
        let mut out: Vec<Dictation> = std::fs::read_dir(&self.dir)
            .into_iter()
            .flatten()
            .flatten()
            .filter(|e| e.path().extension().is_some_and(|x| x == "json"))
            .filter_map(|e| serde_json::from_slice(&std::fs::read(e.path()).ok()?).ok())
            .collect();
        out.sort_by(|a, b| b.started.cmp(&a.started).then(b.id.cmp(&a.id)));
        out
    }

    pub fn delete(&self, id: &str) -> std::io::Result<()> {
        match std::fs::remove_file(self.file(id)) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            other => other,
        }
    }

    pub fn delete_all(&self) -> std::io::Result<usize> {
        let all = self.list();
        for d in &all {
            self.delete(&d.id)?;
        }
        Ok(all.len())
    }

    pub fn prune(&self, retention_days: u32, now: i64) -> std::io::Result<usize> {
        let cutoff = now - retention_days as i64 * 86_400;
        let mut n = 0;
        for d in self.list().into_iter().filter(|d| d.started < cutoff) {
            self.delete(&d.id)?;
            n += 1;
        }
        Ok(n)
    }
}

/// Typing at ~40 words per minute versus speaking at ~130: the time a dictation saved.
pub fn minutes_saved(words: usize) -> f64 {
    words as f64 / 40.0 - words as f64 / 130.0
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dict(started: i64, text: &str) -> Dictation {
        let mut d = Dictation::new(started, "medizin");
        d.push(text);
        d
    }

    #[test]
    fn save_list_delete() {
        let dir = tempfile::tempdir().unwrap();
        let h = History::open(dir.path()).unwrap();
        let a = dict(100, "Erstes Diktat.");
        let b = dict(200, "Zweites Diktat.");
        h.save(&a).unwrap();
        h.save(&b).unwrap();
        assert_eq!(h.list(), vec![b.clone(), a.clone()], "newest first");
        h.delete(&b.id).unwrap();
        assert_eq!(h.list(), vec![a]);
    }

    #[test]
    fn empty_dictation_is_not_stored() {
        let dir = tempfile::tempdir().unwrap();
        let h = History::open(dir.path()).unwrap();
        let mut d = dict(100, "Kurz");
        h.save(&d).unwrap();
        d.backspace(4);
        h.save(&d).unwrap();
        assert!(h.list().is_empty());
    }

    #[test]
    fn prune_removes_only_old_entries() {
        let dir = tempfile::tempdir().unwrap();
        let h = History::open(dir.path()).unwrap();
        let now = 10 * 86_400;
        h.save(&dict(now - 8 * 86_400, "alt")).unwrap();
        h.save(&dict(now - 86_400, "neu")).unwrap();
        assert_eq!(h.prune(7, now).unwrap(), 1);
        assert_eq!(h.list().len(), 1);
        assert_eq!(h.list()[0].text, "neu");
    }

    #[test]
    fn delete_all() {
        let dir = tempfile::tempdir().unwrap();
        let h = History::open(dir.path()).unwrap();
        h.save(&dict(1, "a")).unwrap();
        h.save(&dict(2, "b")).unwrap();
        assert_eq!(h.delete_all().unwrap(), 2);
        assert!(h.list().is_empty());
    }

    #[test]
    fn broken_files_are_skipped() {
        let dir = tempfile::tempdir().unwrap();
        let h = History::open(dir.path()).unwrap();
        std::fs::write(dir.path().join("kaputt.json"), "{").unwrap();
        h.save(&dict(1, "ok")).unwrap();
        assert_eq!(h.list().len(), 1);
    }

    #[test]
    fn path_traversal_in_id_is_neutralised() {
        let dir = tempfile::tempdir().unwrap();
        let h = History::open(dir.path()).unwrap();
        assert!(h.file("../../etc/passwd").starts_with(dir.path()));
    }

    #[test]
    fn undo_mirrors_typing_with_umlauts() {
        let mut d = dict(1, "Übelkeit.");
        d.push(" Schwindel.");
        d.backspace(" Schwindel.".chars().count());
        assert_eq!(d.text, "Übelkeit.");
    }

    #[test]
    fn title_and_words() {
        let d = dict(1, "Der Patient kommt.\n\nBefund: unauffällig");
        assert_eq!(d.words(), 5);
        assert_eq!(d.title(), "Der Patient kommt. Befund: unauffällig");
        let long = dict(1, &"Wort ".repeat(30));
        assert!(long.title().ends_with('…'));
        assert!(long.title().chars().count() <= 60);
    }

    #[test]
    fn saved_minutes_formula() {
        assert!((minutes_saved(400) - (10.0 - 400.0 / 130.0)).abs() < 1e-9);
    }
}
