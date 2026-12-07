//! The dictations the window shows: the running one plus the saved history.
use chrono::{Local, TimeZone};

use crate::history::{minutes_saved, Dictation, History};

pub struct Workspace {
    history: Option<History>,
    pub items: Vec<Dictation>,
    live: Option<String>,
    /// characters at the end of the live dictation that are only provisional
    provisional: usize,
}

impl Workspace {
    /// history None: nothing is written to disk, dictations live only until the app closes.
    pub fn new(history: Option<History>) -> Self {
        let items = history.as_ref().map(History::list).unwrap_or_default();
        Self { history, items, live: None, provisional: 0 }
    }

    pub fn set_history(&mut self, history: Option<History>) {
        if let Some(h) = &history {
            for d in &self.items {
                let _ = h.save(d);
            }
        }
        self.history = history;
    }

    pub fn live_id(&self) -> Option<&str> {
        self.live.as_deref()
    }

    pub fn index_of(&self, id: &str) -> Option<usize> {
        self.items.iter().position(|d| d.id == id)
    }

    /// Starts a new dictation, or continues `continue_id` (dictating into Tacira's editor).
    pub fn start(&mut self, now: i64, profile: &str, continue_id: Option<&str>) -> String {
        if let Some(id) = continue_id.filter(|id| self.index_of(id).is_some()) {
            self.live = Some(id.to_string());
            return id.to_string();
        }
        let d = Dictation::new(now, profile);
        let id = d.id.clone();
        self.items.insert(0, d);
        self.live = Some(id.clone());
        id
    }

    pub fn typed(&mut self, piece: &str) {
        let pending = std::mem::take(&mut self.provisional);
        self.with_live(|d| {
            d.backspace(pending);
            d.push(piece);
        });
    }

    /// Quick text shown until the accurate one arrives; "" takes it back.
    pub fn provisional(&mut self, text: &str) {
        let pending = std::mem::take(&mut self.provisional);
        self.provisional = text.chars().count();
        self.with_live(|d| {
            d.backspace(pending);
            d.push(text);
        });
    }

    pub fn removed(&mut self, chars: usize) {
        let pending = std::mem::take(&mut self.provisional);
        self.with_live(|d| d.backspace(pending + chars));
    }

    /// Ends the running dictation; an empty one disappears.
    pub fn finish(&mut self) {
        let pending = std::mem::take(&mut self.provisional);
        self.with_live(|d| d.backspace(pending));
        if let Some(id) = self.live.take() {
            if let Some(i) = self.index_of(&id) {
                if self.items[i].text.trim().is_empty() {
                    let d = self.items.remove(i);
                    self.forget(&d.id);
                }
            }
        }
    }

    pub fn edit(&mut self, id: &str, text: &str) {
        if let Some(i) = self.index_of(id) {
            self.items[i].text = text.to_string();
            self.persist(i);
        }
    }

    pub fn delete(&mut self, id: &str) {
        if let Some(i) = self.index_of(id) {
            self.items.remove(i);
            self.forget(id);
            if self.live.as_deref() == Some(id) {
                self.live = None;
            }
        }
    }

    pub fn delete_all(&mut self) {
        let keep_live = self.live.clone();
        for d in std::mem::take(&mut self.items) {
            if Some(&d.id) == keep_live.as_ref() {
                self.items.push(Dictation { text: String::new(), ..d });
            } else {
                self.forget(&d.id);
            }
        }
    }

    pub fn prune(&mut self, retention_days: u32, now: i64) {
        let cutoff = now - retention_days as i64 * 86_400;
        let old: Vec<String> = self
            .items
            .iter()
            .filter(|d| d.started < cutoff && Some(&d.id) != self.live.as_ref())
            .map(|d| d.id.clone())
            .collect();
        for id in old {
            self.delete(&id);
        }
    }

    /// Words dictated today (local time) and the typing time that saved, in minutes.
    pub fn today(&self, now: i64) -> (usize, f64) {
        let day = |t: i64| Local.timestamp_opt(t, 0).single().map(|d| d.date_naive());
        let today = day(now);
        let words = self.items.iter().filter(|d| day(d.started) == today).map(Dictation::words).sum();
        (words, minutes_saved(words))
    }

    fn with_live(&mut self, f: impl FnOnce(&mut Dictation)) {
        let Some(i) = self.live.as_deref().and_then(|id| self.index_of(id)) else { return };
        f(&mut self.items[i]);
        self.persist(i);
    }

    fn persist(&self, i: usize) {
        if let Some(h) = &self.history {
            if let Err(e) = h.save(&self.items[i]) {
                log::error!("saving dictation: {e}");
            }
        }
    }

    fn forget(&self, id: &str) {
        if let Some(h) = &self.history {
            let _ = h.delete(id);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ws() -> (tempfile::TempDir, Workspace) {
        let dir = tempfile::tempdir().unwrap();
        let h = History::open(dir.path()).unwrap();
        (dir, Workspace::new(Some(h)))
    }

    const NOW: i64 = 1_795_000_000;

    #[test]
    fn live_dictation_is_saved_as_it_grows() {
        let (dir, mut w) = ws();
        let id = w.start(NOW, "medizin", None);
        w.typed("Der Patient kommt.");
        w.typed(" Er hat Fieber.");
        w.removed(" Er hat Fieber.".chars().count());
        w.finish();
        let reopened = Workspace::new(Some(History::open(dir.path()).unwrap()));
        assert_eq!(reopened.items.len(), 1);
        assert_eq!(reopened.items[0].id, id);
        assert_eq!(reopened.items[0].text, "Der Patient kommt.");
    }

    #[test]
    fn provisional_text_is_replaced_by_the_final_one() {
        let (_d, mut w) = ws();
        w.start(NOW, "allgemein", None);
        w.typed("Erster Satz.");
        w.provisional(" Zweiter Sats");
        assert_eq!(w.items[0].text, "Erster Satz. Zweiter Sats");
        w.provisional(" Zweiter Satz vorläufig");
        assert_eq!(w.items[0].text, "Erster Satz. Zweiter Satz vorläufig");
        w.typed(" Zweiter Satz.");
        assert_eq!(w.items[0].text, "Erster Satz. Zweiter Satz.");
    }

    #[test]
    fn empty_provisional_takes_it_back_and_finish_drops_leftovers() {
        let (dir, mut w) = ws();
        w.start(NOW, "allgemein", None);
        w.typed("Bleibt.");
        w.provisional(" Weg");
        w.provisional("");
        assert_eq!(w.items[0].text, "Bleibt.");
        w.provisional(" Auch weg");
        w.finish();
        assert_eq!(History::open(dir.path()).unwrap().list()[0].text, "Bleibt.");
    }

    #[test]
    fn empty_dictation_vanishes() {
        let (_d, mut w) = ws();
        w.start(NOW, "medizin", None);
        w.finish();
        assert!(w.items.is_empty());
    }

    #[test]
    fn newest_first_and_continue_existing() {
        let (_d, mut w) = ws();
        let a = w.start(NOW, "allgemein", None);
        w.typed("Kapitel eins.");
        w.finish();
        let b = w.start(NOW + 10, "allgemein", None);
        w.typed("Anderes.");
        w.finish();
        assert_eq!(w.items[0].id, b);
        assert_eq!(w.start(NOW + 20, "allgemein", Some(&a)), a);
        w.typed(" Weiter.");
        w.finish();
        assert_eq!(w.items[w.index_of(&a).unwrap()].text, "Kapitel eins. Weiter.");
    }

    #[test]
    fn edit_and_delete() {
        let (dir, mut w) = ws();
        let id = w.start(NOW, "medizin", None);
        w.typed("Tippfeler");
        w.finish();
        w.edit(&id, "Tippfehler");
        assert_eq!(History::open(dir.path()).unwrap().list()[0].text, "Tippfehler");
        w.delete(&id);
        assert!(History::open(dir.path()).unwrap().list().is_empty());
    }

    #[test]
    fn without_history_nothing_touches_disk() {
        let mut w = Workspace::new(None);
        w.start(NOW, "medizin", None);
        w.typed("Nur im Speicher.");
        w.finish();
        assert_eq!(w.items.len(), 1);
    }

    #[test]
    fn prune_spares_running_dictation() {
        let (_d, mut w) = ws();
        let old = w.start(NOW - 10 * 86_400, "medizin", None);
        w.typed("alt");
        w.finish();
        let live = w.start(NOW - 9 * 86_400, "medizin", None);
        w.typed("läuft noch");
        w.prune(7, NOW);
        assert!(w.index_of(&old).is_none());
        assert!(w.index_of(&live).is_some());
    }

    #[test]
    fn today_counts_only_today() {
        let (_d, mut w) = ws();
        w.start(NOW - 3 * 86_400, "medizin", None);
        w.typed("gestern war viel los");
        w.finish();
        w.start(NOW, "medizin", None);
        w.typed("heute zwei");
        w.finish();
        assert_eq!(w.today(NOW).0, 2);
    }

    #[test]
    fn delete_all_keeps_running_dictation_slot() {
        let (_d, mut w) = ws();
        w.start(NOW, "medizin", None);
        w.typed("a");
        w.finish();
        let live = w.start(NOW + 1, "medizin", None);
        w.typed("b");
        w.delete_all();
        assert_eq!(w.items.len(), 1);
        assert_eq!(w.items[0].id, live);
        w.typed("c");
        assert_eq!(w.items[0].text, "c");
    }
}
