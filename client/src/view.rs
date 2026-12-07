//! What the window shows, derived from controller events. Pure, so the UI glue stays thin.
use crate::controller::{State, UiEvent};

/// The preview line is short; long dictation shows its newest words.
pub const PREVIEW_CHARS: usize = 52;

#[derive(Debug, Clone, PartialEq)]
pub struct View {
    pub state: State,
    pub status: String,
    pub preview: String,
    pub preview_partial: bool,
    pub words: usize,
    pub listening: bool,
    pub can_toggle: bool,
}

impl Default for View {
    fn default() -> Self {
        Self {
            state: State::Connecting,
            status: "Starte Spracherkennung …".into(),
            preview: String::new(),
            preview_partial: false,
            words: 0,
            listening: false,
            can_toggle: false,
        }
    }
}

fn count_words(s: &str) -> usize {
    s.split_whitespace().filter(|w| w.chars().any(char::is_alphanumeric)).count()
}

impl View {
    pub fn apply(&mut self, ev: &UiEvent) {
        match ev {
            UiEvent::Status { state, message } => {
                self.state = *state;
                self.status = message.clone();
                self.listening = matches!(state, State::Listening | State::Speaking | State::Finishing);
                self.can_toggle = !matches!(state, State::Connecting | State::Offline);
                // a preview nobody confirmed is stale once the dictation is over
                if *state == State::Idle && self.preview_partial {
                    self.preview.clear();
                    self.preview_partial = false;
                }
            }
            UiEvent::Partial { text } | UiEvent::Provisional { text } => {
                if !text.is_empty() {
                    self.preview = text.trim().to_string();
                    self.preview_partial = true;
                }
            }
            UiEvent::Typed { text } => {
                self.words += count_words(text);
                self.preview = text.trim().to_string();
                self.preview_partial = false;
            }
            UiEvent::Removed { .. } => {
                self.preview = "Letzte Eingabe gelöscht".into();
                self.preview_partial = false;
            }
        }
    }

    pub fn preview_line(&self) -> String {
        let flat = self.preview.replace('\n', " ");
        let chars: Vec<char> = flat.chars().collect();
        if chars.len() <= PREVIEW_CHARS {
            return flat;
        }
        let tail: String = chars[chars.len() - (PREVIEW_CHARS - 1)..].iter().collect();
        format!("…{}", tail.trim_start())
    }

    pub fn count_line(&self) -> String {
        match self.words {
            0 => String::new(),
            1 => "1 Wort diktiert".into(),
            n => format!("{n} Wörter diktiert"),
        }
    }

    pub fn button_label(&self) -> &'static str {
        if self.listening { "Diktat beenden" } else { "Diktat starten" }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn status(state: State) -> UiEvent {
        UiEvent::Status { state, message: String::new() }
    }

    #[test]
    fn button_enabled_once_engine_ready() {
        let mut v = View::default();
        assert!(!v.can_toggle);
        v.apply(&status(State::Idle));
        assert!(v.can_toggle && !v.listening);
    }

    #[test]
    fn stays_disabled_while_offline() {
        let mut v = View::default();
        v.apply(&status(State::Offline));
        assert!(!v.can_toggle);
    }

    #[test]
    fn listening_states() {
        for s in [State::Listening, State::Speaking, State::Finishing] {
            let mut v = View::default();
            v.apply(&status(s));
            assert!(v.listening);
            assert_eq!(v.button_label(), "Diktat beenden");
        }
    }

    #[test]
    fn partial_then_typed_counts_words() {
        let mut v = View::default();
        v.apply(&UiEvent::Partial { text: "Der Pat".into() });
        assert!(v.preview_partial);
        v.apply(&UiEvent::Typed { text: " Der Patient kommt.".into() });
        assert_eq!(v.preview, "Der Patient kommt.");
        assert!(!v.preview_partial);
        assert_eq!(v.count_line(), "3 Wörter diktiert");
    }

    #[test]
    fn punctuation_is_not_a_word() {
        let mut v = View::default();
        v.apply(&UiEvent::Typed { text: ".".into() });
        assert_eq!(v.count_line(), "");
    }

    #[test]
    fn stale_partial_dropped_when_idle() {
        let mut v = View::default();
        v.apply(&UiEvent::Partial { text: "halb".into() });
        v.apply(&status(State::Idle));
        assert_eq!(v.preview, "");
    }

    #[test]
    fn long_preview_keeps_newest_words() {
        let mut v = View::default();
        v.apply(&UiEvent::Typed { text: "Der Patient stellt sich mit seit drei Tagen bestehenden thorakalen Schmerzen vor.".into() });
        let line = v.preview_line();
        assert!(line.starts_with('…'));
        assert!(line.ends_with("Schmerzen vor."));
        assert!(line.chars().count() <= PREVIEW_CHARS);
    }

    #[test]
    fn newlines_flattened_in_preview() {
        let mut v = View::default();
        v.apply(&UiEvent::Typed { text: "Befund:\n\nunauffällig".into() });
        assert_eq!(v.preview_line(), "Befund:  unauffällig");
    }
}
