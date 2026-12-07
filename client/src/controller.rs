//! Turns engine events into keystrokes and UI updates. No Tauri in here, so it can be tested directly.
use serde::Serialize;

use crate::engine::EngineEvent;
use crate::inject::Injector;

#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "kind", rename_all = "lowercase")]
pub enum UiEvent {
    Status { state: State, message: String },
    Partial { text: String },
    /// quick text in Tacira's own editor, replaced by the next Typed ("" = take it back)
    Provisional { text: String },
    Typed { text: String },
    Removed { chars: usize },
}

#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum State {
    Connecting,
    Idle,
    Listening,
    Speaking,
    Finishing,
    Offline,
    Error,
}

#[derive(Debug, PartialEq)]
pub enum Action {
    Ui(UiEvent),
    StopMic,
}

fn status(state: State, message: impl Into<String>) -> Action {
    Action::Ui(UiEvent::Status { state, message: message.into() })
}

pub struct Controller {
    injector: Option<Box<dyn Injector>>,
    listening: bool,
    engine_version: Option<String>,
    /// false: the text goes into Tacira's own editor, nothing is typed into other programs
    typing: bool,
}

impl Controller {
    pub fn new(injector: Option<Box<dyn Injector>>) -> Self {
        Self { injector, listening: false, typing: true, engine_version: None }
    }

    pub fn set_typing(&mut self, typing: bool) {
        self.typing = typing;
    }

    pub fn set_listening(&mut self, on: bool) -> Action {
        self.listening = on;
        if on { status(State::Listening, "Ich höre zu") } else { status(State::Finishing, "Letzte Worte …") }
    }

    pub fn on_event(&mut self, ev: EngineEvent) -> Vec<Action> {
        match ev {
            EngineEvent::Ready { version } => {
                self.engine_version = Some(version);
                vec![status(State::Idle, self.idle_text())]
            }
            EngineEvent::Speech => vec![status(State::Speaking, "Spricht …")],
            EngineEvent::Partial { text } => vec![Action::Ui(UiEvent::Partial { text })],
            // typing it into another program would need backspacing later: only Tacira's editor shows it
            EngineEvent::Provisional { text } if self.typing => {
                if text.is_empty() { vec![] } else { vec![Action::Ui(UiEvent::Partial { text })] }
            }
            EngineEvent::Provisional { text } => vec![Action::Ui(UiEvent::Provisional { text })],
            EngineEvent::Final { text, .. } => self.type_text(text),
            EngineEvent::Undo { chars } if !self.typing => {
                vec![Action::Ui(UiEvent::Removed { chars }), self.back_to_listening()]
            }
            EngineEvent::Undo { chars } => match self.injector.as_mut().map(|i| i.backspace(chars)) {
                Some(Err(e)) => vec![status(State::Error, format!("Löschen fehlgeschlagen: {e}"))],
                _ => vec![Action::Ui(UiEvent::Removed { chars }), self.back_to_listening()],
            },
            EngineEvent::Command { name } if name == "mic_off" => vec![Action::StopMic],
            EngineEvent::Command { .. } | EngineEvent::Pong | EngineEvent::Discard | EngineEvent::Reloaded => {
                if self.listening { vec![self.back_to_listening()] } else { vec![] }
            }
            EngineEvent::Stopped => {
                self.listening = false;
                vec![status(State::Idle, self.idle_text())]
            }
            // e.g. an unknown snippet: report it, but a running dictation goes on
            EngineEvent::Error { message } if self.listening => vec![status(State::Listening, message)],
            EngineEvent::Error { message } => vec![status(State::Error, message)],
            EngineEvent::Disconnected => {
                self.listening = false;
                vec![Action::StopMic, status(State::Offline, "Verbindung zur Engine verloren")]
            }
        }
    }

    fn idle_text(&self) -> String {
        match &self.engine_version {
            Some(v) => format!("Bereit · Engine {v}"),
            None => "Bereit".into(),
        }
    }

    fn back_to_listening(&self) -> Action {
        if self.listening { status(State::Listening, "Ich höre zu") } else { status(State::Finishing, "Letzte Worte …") }
    }

    fn type_text(&mut self, text: String) -> Vec<Action> {
        if !self.typing {
            return vec![Action::Ui(UiEvent::Typed { text }), self.back_to_listening()];
        }
        let Some(injector) = self.injector.as_mut() else {
            return vec![status(State::Error, "Kein Weg gefunden, Text einzugeben")];
        };
        match injector.type_text(&text) {
            Ok(()) => vec![Action::Ui(UiEvent::Typed { text }), self.back_to_listening()],
            Err(e) => vec![status(State::Error, format!("Eingabe fehlgeschlagen: {e}"))],
        }
    }
}

#[cfg(test)]
mod tests {
    use std::sync::{Arc, Mutex};

    use anyhow::Result;

    use super::*;

    #[derive(Clone, Default)]
    struct Recorder(Arc<Mutex<String>>);

    impl Injector for Recorder {
        fn type_text(&mut self, text: &str) -> Result<()> {
            self.0.lock().unwrap().push_str(text);
            Ok(())
        }
        fn backspace(&mut self, count: usize) -> Result<()> {
            let mut s = self.0.lock().unwrap();
            for _ in 0..count {
                s.pop();
            }
            Ok(())
        }
        fn name(&self) -> &'static str {
            "test"
        }
    }

    fn fin(t: &str) -> EngineEvent {
        EngineEvent::Final { text: t.into(), raw: String::new() }
    }

    #[test]
    fn finals_are_typed_and_undo_removes() {
        let rec = Recorder::default();
        let mut c = Controller::new(Some(Box::new(rec.clone())));
        c.set_listening(true);
        c.on_event(fin("Erster Satz."));
        c.on_event(fin(" Zweiter."));
        c.on_event(EngineEvent::Undo { chars: 9 });
        assert_eq!(*rec.0.lock().unwrap(), "Erster Satz.");
    }

    #[test]
    fn umlauts_count_as_characters_for_undo() {
        let rec = Recorder::default();
        let mut c = Controller::new(Some(Box::new(rec.clone())));
        c.on_event(fin("Übelkeit."));
        c.on_event(EngineEvent::Undo { chars: "Übelkeit.".chars().count() });
        assert_eq!(*rec.0.lock().unwrap(), "");
    }

    #[test]
    fn idle_status_keeps_engine_version_after_dictation() {
        let mut c = Controller::new(None);
        c.on_event(EngineEvent::Ready { version: "0.1.0".into() });
        c.set_listening(true);
        let acts = c.on_event(EngineEvent::Stopped);
        assert_eq!(acts, vec![status(State::Idle, "Bereit · Engine 0.1.0")]);
    }

    #[test]
    fn provisional_goes_into_tacira_editor_or_only_into_preview() {
        let rec = Recorder::default();
        let mut c = Controller::new(Some(Box::new(rec.clone())));
        c.set_listening(true);
        let prov = || EngineEvent::Provisional { text: " Vorläufig".into() };
        // typing into another program: never typed, only previewed
        assert_eq!(c.on_event(prov())[0], Action::Ui(UiEvent::Partial { text: " Vorläufig".into() }));
        assert_eq!(*rec.0.lock().unwrap(), "");
        c.set_typing(false);
        assert_eq!(c.on_event(prov())[0], Action::Ui(UiEvent::Provisional { text: " Vorläufig".into() }));
        assert_eq!(c.on_event(EngineEvent::Provisional { text: String::new() })[0],
                   Action::Ui(UiEvent::Provisional { text: String::new() }));
    }

    #[test]
    fn mic_off_command_stops_mic() {
        let mut c = Controller::new(None);
        assert_eq!(c.on_event(EngineEvent::Command { name: "mic_off".into() }), vec![Action::StopMic]);
    }

    #[test]
    fn disconnect_stops_mic_and_reports_offline() {
        let mut c = Controller::new(None);
        c.set_listening(true);
        let acts = c.on_event(EngineEvent::Disconnected);
        assert_eq!(acts[0], Action::StopMic);
        assert!(matches!(acts[1], Action::Ui(UiEvent::Status { state: State::Offline, .. })));
    }

    #[test]
    fn missing_injector_is_reported_not_panicking() {
        let mut c = Controller::new(None);
        assert!(matches!(c.on_event(fin("x"))[0], Action::Ui(UiEvent::Status { state: State::Error, .. })));
    }

    #[test]
    fn tacira_target_types_nothing_but_reports_text() {
        let rec = Recorder::default();
        let mut c = Controller::new(Some(Box::new(rec.clone())));
        c.set_typing(false);
        c.set_listening(true);
        let acts = c.on_event(fin("Für die Bachelorarbeit."));
        assert_eq!(acts[0], Action::Ui(UiEvent::Typed { text: "Für die Bachelorarbeit.".into() }));
        c.on_event(EngineEvent::Undo { chars: 3 });
        assert_eq!(*rec.0.lock().unwrap(), "");
    }

    #[test]
    fn engine_error_while_listening_keeps_dictation_alive() {
        let mut c = Controller::new(None);
        c.set_listening(true);
        let acts = c.on_event(EngineEvent::Error { message: "Textbaustein „Leber“ nicht gefunden".into() });
        assert!(matches!(&acts[0], Action::Ui(UiEvent::Status { state: State::Listening, message }) if message.contains("Leber")));
    }

    #[test]
    fn partial_goes_to_ui_only() {
        let rec = Recorder::default();
        let mut c = Controller::new(Some(Box::new(rec.clone())));
        assert_eq!(c.on_event(EngineEvent::Partial { text: "Der Pat".into() }),
                   vec![Action::Ui(UiEvent::Partial { text: "Der Pat".into() })]);
        assert_eq!(*rec.0.lock().unwrap(), "");
    }
}
