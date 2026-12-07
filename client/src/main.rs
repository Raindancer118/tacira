//! Windows and wiring. Everything testable lives in the library; this file connects it to Slint.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::PathBuf;
use std::rc::Rc;
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use chrono::{Local, TimeZone};
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use tacira_lib::audio;
use tacira_lib::controller::{Action, Controller, State, UiEvent};
use tacira_lib::engine::{self, EngineEvent, Outgoing};
use tacira_lib::history::History;
use tacira_lib::inject;
use tacira_lib::ipc::{self, Command};
use tacira_lib::settings::{self, Settings, Target, PROFILES, PUNCTUATION, SPEED, SPELLING};
use tacira_lib::view::View;
use tacira_lib::workspace::Workspace;
use tokio::sync::mpsc::{unbounded_channel, UnboundedSender};

slint::include_modules!();

const ENGINE_START_TIMEOUT: Duration = Duration::from_secs(240);
const VOCABULARY: &str = "vocabulary.txt";
const REPLACEMENTS: &str = "replacements.txt";
const SNIPPETS: &str = settings::SNIPPETS_FILE;

struct Shared {
    engine: Option<UnboundedSender<Outgoing>>,
    audio: Option<UnboundedSender<Vec<i16>>>,
    capture: Option<audio::Capture>,
    controller: Controller,
    view: View,
    workspace: Workspace,
    settings: Settings,
    selected: Option<String>,
    clipboard: Option<arboard::Clipboard>,
}

#[derive(Clone)]
struct App {
    shared: Arc<Mutex<Shared>>,
    main: slint::Weak<MainWindow>,
    overlay: slint::Weak<OverlayWindow>,
    config_dir: PathBuf,
}

fn now() -> i64 {
    Local::now().timestamp()
}

fn mode(state: State) -> Mode {
    match state {
        State::Connecting => Mode::Connecting,
        State::Idle => Mode::Idle,
        State::Listening => Mode::Listening,
        State::Speaking => Mode::Speaking,
        State::Finishing => Mode::Finishing,
        State::Offline => Mode::Offline,
        State::Error => Mode::Error,
    }
}

fn index_of(list: &[&str], value: &str) -> i32 {
    list.iter().position(|v| *v == value).unwrap_or(0) as i32
}

/// Everything the windows show, taken under the lock and applied on the UI thread.
struct Snapshot {
    view: View,
    rows: Vec<DictationRow>,
    selected: i32,
    selected_text: Option<String>,
    selected_meta: String,
    selected_live: bool,
    today: String,
    show_overlay: bool,
}

fn profile_label(p: &str) -> &'static str {
    if p == "allgemein" { "Allgemein" } else { "Medizin" }
}

impl App {
    fn snapshot(&self, refresh_text: bool) -> Snapshot {
        let s = self.shared.lock().unwrap();
        let live = s.workspace.live_id().map(str::to_string);
        let rows = s
            .workspace
            .items
            .iter()
            .map(|d| {
                let when = Local.timestamp_opt(d.started, 0).single().map(|t| t.format("%d.%m. %H:%M").to_string()).unwrap_or_default();
                DictationRow {
                    id: d.id.as_str().into(),
                    title: d.title().into(),
                    meta: format!("{when} · {} Wörter · {}", d.words(), profile_label(&d.profile)).into(),
                    live: live.as_deref() == Some(d.id.as_str()),
                }
            })
            .collect::<Vec<_>>();
        let sel = s.selected.as_deref().and_then(|id| s.workspace.index_of(id));
        let (words, minutes) = s.workspace.today(now());
        let today = if words == 0 {
            "Heute noch nichts diktiert".into()
        } else {
            format!("Heute {words} Wörter · etwa {:.0} min Tippen gespart", minutes.max(1.0))
        };
        let selected_live = sel.is_some() && live.is_some() && s.selected == live;
        Snapshot {
            view: s.view.clone(),
            selected: sel.map(|i| i as i32).unwrap_or(-1),
            selected_text: sel.filter(|_| refresh_text || selected_live).map(|i| s.workspace.items[i].text.clone()),
            selected_meta: sel.map(|i| rows[i].meta.to_string()).unwrap_or_default(),
            selected_live,
            rows,
            today,
            show_overlay: s.view.listening && s.settings.target == Target::Extern && s.settings.overlay,
        }
    }

    /// Pushes state to both windows; safe from any thread.
    fn render(&self, refresh_text: bool) {
        let snap = self.snapshot(refresh_text);
        let (main, overlay) = (self.main.clone(), self.overlay.clone());
        let _ = slint::invoke_from_event_loop(move || {
            let v = &snap.view;
            if let Some(m) = main.upgrade() {
                m.set_mode(mode(v.state));
                m.set_status(v.status.as_str().into());
                m.set_preview(v.preview_line().into());
                m.set_preview_partial(v.preview_partial);
                m.set_can_toggle(v.can_toggle);
                m.set_listening(v.listening);
                m.set_button_label(v.button_label().into());
                m.set_today(snap.today.into());
                m.set_dictations(ModelRc::new(Rc::new(VecModel::from(snap.rows))));
                m.set_selected(snap.selected);
                m.set_selected_meta(snap.selected_meta.into());
                m.set_selected_live(snap.selected_live);
                if let Some(t) = snap.selected_text {
                    m.set_selected_text(t.into());
                }
            }
            if let Some(o) = overlay.upgrade() {
                o.set_mode(mode(v.state));
                o.set_status(v.status.as_str().into());
                o.set_preview(v.preview_line().into());
                o.set_preview_partial(v.preview_partial);
                o.set_count(v.count_line().into());
                o.set_can_toggle(v.can_toggle);
                o.set_listening(v.listening);
                o.set_button_label(v.button_label().into());
                let visible = o.window().is_visible();
                if snap.show_overlay && !visible {
                    let _ = o.show();
                } else if !snap.show_overlay && visible {
                    let _ = o.hide();
                }
            }
        });
    }

    /// Applies controller output; safe from any thread.
    fn apply(&self, actions: Vec<Action>) {
        for a in actions {
            match a {
                Action::Ui(ev) => {
                    {
                        let mut s = self.shared.lock().unwrap();
                        match &ev {
                            UiEvent::Typed { text } => s.workspace.typed(text),
                            UiEvent::Provisional { text } => s.workspace.provisional(text),
                            UiEvent::Removed { chars } => s.workspace.removed(*chars),
                            _ => {}
                        }
                        s.view.apply(&ev);
                    }
                    self.render(false);
                }
                Action::StopMic => {
                    if let Err(e) = self.set_listening(false) {
                        log::warn!("{e}");
                    }
                }
            }
        }
    }

    fn error(&self, message: String) {
        self.apply(vec![Action::Ui(UiEvent::Status { state: State::Error, message })]);
    }

    fn set_listening(&self, on: bool) -> Result<(), String> {
        let action = {
            let mut guard = self.shared.lock().unwrap();
            let s = &mut *guard;
            if on == s.capture.is_some() {
                return Ok(());
            }
            let engine = s.engine.clone().ok_or("Engine ist noch nicht verbunden")?;
            if on {
                let audio = s.audio.clone().ok_or("Audio-Weg fehlt")?;
                let into_tacira = s.settings.target == Target::Tacira;
                // dictating into Tacira continues the dictation that is open in the editor
                let continue_id = if into_tacira { s.selected.clone() } else { None };
                let context = continue_id
                    .as_deref()
                    .and_then(|id| s.workspace.index_of(id))
                    .map(|i| s.workspace.items[i].text.clone())
                    .unwrap_or_default();
                engine
                    .send(Outgoing::Start {
                        context: context.chars().rev().take(200).collect::<Vec<_>>().into_iter().rev().collect(),
                        profile: s.settings.profile.clone(),
                        punctuation: s.settings.punctuation.clone(),
                        spelling: s.settings.spelling.clone(),
                        speed: s.settings.engine_speed().to_string(),
                    })
                    .map_err(|e| e.to_string())?;
                s.capture = Some(audio::Capture::start(audio).map_err(|e| format!("Mikrofon: {e}"))?);
                let id = s.workspace.start(now(), &s.settings.profile, continue_id.as_deref());
                s.selected = Some(id);
                s.controller.set_typing(!into_tacira);
            } else {
                s.capture = None;
                let _ = engine.send(Outgoing::Stop);
            }
            s.controller.set_listening(on)
        };
        self.apply(vec![action]);
        self.render(true);
        Ok(())
    }

    fn toggle(&self) {
        let on = self.shared.lock().unwrap().capture.is_some();
        if let Err(e) = self.set_listening(!on) {
            self.error(e);
        }
    }

    fn read_list(&self, name: &str) -> String {
        std::fs::read_to_string(self.config_dir.join(name)).unwrap_or_default()
    }

    fn save_lists(&self, vocabulary: &str, replacements: &str, snippets: &str) -> std::io::Result<()> {
        std::fs::create_dir_all(&self.config_dir)?;
        settings::write_atomic(&self.config_dir.join(VOCABULARY), vocabulary.as_bytes())?;
        settings::write_atomic(&self.config_dir.join(REPLACEMENTS), replacements.as_bytes())?;
        settings::write_atomic(&self.config_dir.join(SNIPPETS), snippets.as_bytes())?;
        if let Some(engine) = self.shared.lock().unwrap().engine.clone() {
            let _ = engine.send(Outgoing::Reload);
        }
        Ok(())
    }

    fn settings_from_ui(&self, m: &MainWindow) {
        let pick = |list: &[&str], i: i32| list.get(i as usize).copied().unwrap_or(list[0]).to_string();
        let mut s = self.shared.lock().unwrap();
        s.settings.profile = pick(&PROFILES, m.get_profile_index());
        s.settings.punctuation = pick(&PUNCTUATION, m.get_punctuation_index());
        s.settings.spelling = pick(&SPELLING, m.get_spelling_index());
        s.settings.speed = pick(&SPEED, m.get_speed_index());
        s.settings.target = if m.get_target_index() == 1 { Target::Tacira } else { Target::Extern };
        s.settings.overlay = m.get_overlay();
        s.settings.retention_days = m.get_retention_days().clamp(1, 3650) as u32;
        if s.settings.keep_history != m.get_keep_history() {
            s.settings.keep_history = m.get_keep_history();
            let history = s.settings.keep_history.then(|| History::open(&settings::data_dir().join("diktate")).ok()).flatten();
            s.workspace.set_history(history);
        }
        let days = s.settings.retention_days;
        s.workspace.prune(days, now());
        if let Err(e) = s.settings.save(&self.config_dir.join("client.toml")) {
            log::error!("saving settings: {e}");
        }
    }
}

/// Engine connection loop: connect (or start the engine), pump events, reconnect after drops.
async fn run_engine(app: App, smoke_test: bool, exit_code: Arc<AtomicI32>) {
    let (audio_tx, mut audio_rx) = unbounded_channel::<Vec<i16>>();
    app.shared.lock().unwrap().audio = Some(audio_tx);
    let forward = app.shared.clone();
    tokio::spawn(async move {
        while let Some(chunk) = audio_rx.recv().await {
            let engine = forward.lock().unwrap().engine.clone();
            if let Some(engine) = engine {
                let _ = engine.send(Outgoing::Audio(chunk));
            }
        }
    });

    let url = std::env::var("TACIRA_ENGINE_URL").unwrap_or_else(|_| engine::DEFAULT_URL.into());
    let quit = |code: i32| {
        exit_code.store(code, Ordering::SeqCst);
        let _ = slint::invoke_from_event_loop(|| {
            let _ = slint::quit_event_loop();
        });
    };
    loop {
        app.apply(vec![Action::Ui(UiEvent::Status { state: State::Connecting, message: "Starte Spracherkennung …".into() })]);
        // the child stays alive as long as this binding; dropping it (shutdown) stops the engine
        let (mut link, _child) = match engine::connect_or_start(&url, ENGINE_START_TIMEOUT).await {
            Ok(v) => v,
            Err(e) => {
                log::error!("engine: {e}");
                app.apply(vec![Action::Ui(UiEvent::Status { state: State::Offline, message: format!("Engine nicht erreichbar: {e}") })]);
                if smoke_test {
                    eprintln!("SMOKE FAIL: {e}");
                    quit(1);
                    return;
                }
                tokio::time::sleep(Duration::from_secs(5)).await;
                continue;
            }
        };
        app.shared.lock().unwrap().engine = Some(link.tx.clone());
        while let Some(ev) = link.rx.recv().await {
            if smoke_test {
                if let EngineEvent::Ready { version } = &ev {
                    println!("SMOKE OK engine {version}");
                    quit(0);
                }
            }
            let disconnected = ev == EngineEvent::Disconnected;
            let stopped = ev == EngineEvent::Stopped;
            let reloaded = ev == EngineEvent::Reloaded;
            let actions = app.shared.lock().unwrap().controller.on_event(ev);
            app.apply(actions);
            if stopped || disconnected {
                app.shared.lock().unwrap().workspace.finish();
                app.render(true);
            }
            if reloaded {
                let _ = app.main.upgrade_in_event_loop(|m| m.set_lists_status("Gespeichert, gilt ab sofort".into()));
            }
            if disconnected {
                break;
            }
        }
        app.shared.lock().unwrap().engine = None;
        tokio::time::sleep(Duration::from_secs(1)).await;
    }
}

/// Ctrl+Alt+D where the desktop allows global hotkeys (Windows, X11). Wayland refuses; `tacira --toggle` covers it.
fn register_hotkey() -> Option<global_hotkey::GlobalHotKeyManager> {
    use global_hotkey::hotkey::{Code, HotKey, Modifiers};
    if std::env::var_os("WAYLAND_DISPLAY").is_some() && cfg!(target_os = "linux") {
        log::info!("Wayland: no global hotkey, bind `tacira --toggle` in the compositor");
        return None;
    }
    let manager = global_hotkey::GlobalHotKeyManager::new().map_err(|e| log::warn!("hotkeys: {e}")).ok()?;
    match manager.register(HotKey::new(Some(Modifiers::CONTROL | Modifiers::ALT), Code::KeyD)) {
        Ok(()) => Some(manager),
        Err(e) => {
            log::warn!("Ctrl+Alt+D not available: {e}");
            None
        }
    }
}

fn drag(window: &slint::Window) {
    use slint::winit_030::WinitWindowAccessor;
    window.with_winit_window(|w| {
        let _ = w.drag_window();
    });
}

fn main() -> anyhow::Result<()> {
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info")).init();
    let args: Vec<String> = std::env::args().collect();
    let smoke_test = args.iter().any(|a| a == "--smoke-test");
    let wants_toggle = args.iter().any(|a| a == "--toggle");

    if !smoke_test {
        let cmd = if wants_toggle { Command::Toggle } else { Command::Show };
        if ipc::send(ipc::PORT, cmd)? {
            return Ok(()); // handed over to the running instance
        }
    }

    let config_dir = settings::config_dir();
    let settings = Settings::load(&config_dir.join("client.toml"));
    // before the engine starts, so it loads the same snippets the window shows
    if let Err(e) = settings::ensure_default_snippets(&config_dir) {
        log::warn!("snippets: {e}");
    }
    let history = settings.keep_history.then(|| History::open(&settings::data_dir().join("diktate")).ok()).flatten();
    let mut workspace = Workspace::new(history);
    workspace.prune(settings.retention_days, now());

    let runtime = tokio::runtime::Builder::new_multi_thread().enable_all().build()?;
    let main_win = MainWindow::new()?;
    let overlay = OverlayWindow::new()?;
    main_win.set_version(env!("CARGO_PKG_VERSION").into());

    let injector = inject::detect().map_err(|e| log::error!("{e}")).ok();
    if let Some(i) = &injector {
        log::info!("typing via {}", i.name());
    }
    let mut controller = Controller::new(injector);
    controller.set_typing(settings.target == Target::Extern);

    main_win.set_profile_index(index_of(&PROFILES, &settings.profile));
    main_win.set_punctuation_index(index_of(&PUNCTUATION, &settings.punctuation));
    main_win.set_spelling_index(index_of(&SPELLING, &settings.spelling));
    main_win.set_speed_index(index_of(&SPEED, &settings.speed));
    main_win.set_target_index(if settings.target == Target::Tacira { 1 } else { 0 });
    main_win.set_keep_history(settings.keep_history);
    main_win.set_retention_days(settings.retention_days as i32);
    main_win.set_overlay(settings.overlay);

    let app = App {
        shared: Arc::new(Mutex::new(Shared {
            engine: None,
            audio: None,
            capture: None,
            controller,
            view: View::default(),
            workspace,
            settings,
            selected: None,
            clipboard: arboard::Clipboard::new().map_err(|e| log::warn!("clipboard: {e}")).ok(),
        })),
        main: main_win.as_weak(),
        overlay: overlay.as_weak(),
        config_dir,
    };
    main_win.set_vocabulary(app.read_list(VOCABULARY).into());
    main_win.set_replacements(app.read_list(REPLACEMENTS).into());
    main_win.set_snippets(app.read_list(SNIPPETS).into());

    // main window callbacks
    let a = app.clone();
    main_win.on_toggle(move || a.toggle());
    let a = app.clone();
    main_win.on_select(move |i| {
        {
            let mut s = a.shared.lock().unwrap();
            s.selected = s.workspace.items.get(i as usize).map(|d| d.id.clone());
        }
        a.render(true);
    });
    let a = app.clone();
    main_win.on_text_edited(move |t| {
        let mut s = a.shared.lock().unwrap();
        if let Some(id) = s.selected.clone() {
            s.workspace.edit(&id, &t);
        }
    });
    let a = app.clone();
    main_win.on_copy_selected(move || {
        let mut s = a.shared.lock().unwrap();
        let text = s.selected.as_deref().and_then(|id| s.workspace.index_of(id)).map(|i| s.workspace.items[i].text.clone());
        if let (Some(text), Some(cb)) = (text, s.clipboard.as_mut()) {
            if let Err(e) = cb.set_text(text) {
                log::warn!("copy: {e}");
            }
        }
    });
    let a = app.clone();
    main_win.on_delete_selected(move || {
        {
            let mut s = a.shared.lock().unwrap();
            if let Some(id) = s.selected.take() {
                s.workspace.delete(&id);
            }
        }
        a.render(true);
    });
    let a = app.clone();
    main_win.on_delete_all(move || {
        {
            let mut s = a.shared.lock().unwrap();
            s.workspace.delete_all();
            s.selected = s.workspace.live_id().map(str::to_string);
        }
        a.render(true);
    });
    let a = app.clone();
    main_win.on_new_dictation(move || {
        a.shared.lock().unwrap().selected = None;
        a.render(true);
    });
    let a = app.clone();
    main_win.on_save_lists(move || {
        let Some(m) = a.main.upgrade() else { return };
        let status = match a.save_lists(&m.get_vocabulary(), &m.get_replacements(), &m.get_snippets()) {
            Ok(()) => "Gespeichert …",
            Err(e) => {
                log::error!("saving word lists: {e}");
                "Speichern fehlgeschlagen"
            }
        };
        m.set_lists_status(status.into());
    });
    let a = app.clone();
    main_win.on_settings_changed(move || {
        let Some(m) = a.main.upgrade() else { return };
        a.settings_from_ui(&m);
        a.render(true);
    });
    main_win.window().on_close_requested(|| {
        let _ = slint::quit_event_loop();
        slint::CloseRequestResponse::HideWindow
    });

    // overlay callbacks
    let a = app.clone();
    overlay.on_toggle(move || a.toggle());
    let weak = overlay.as_weak();
    overlay.on_drag(move || {
        if let Some(o) = weak.upgrade() {
            drag(o.window());
        }
    });
    let main_weak = main_win.as_weak();
    overlay.on_show_main(move || {
        if let Some(m) = main_weak.upgrade() {
            let _ = m.show();
        }
    });
    let a = app.clone();
    overlay.on_stop_and_hide(move || {
        if let Err(e) = a.set_listening(false) {
            log::warn!("{e}");
        }
    });

    if !smoke_test {
        let a = app.clone();
        ipc::listen(ipc::PORT, move |cmd| match cmd {
            Command::Toggle => a.toggle(),
            Command::Show => {
                let _ = a.main.upgrade_in_event_loop(|m| {
                    let _ = m.show();
                });
            }
        })?;
    }

    let hotkeys = register_hotkey();
    let shortcut: SharedString = if hotkeys.is_some() { "Strg Alt D".into() } else { "".into() };
    main_win.set_shortcut(shortcut.clone());
    overlay.set_shortcut(shortcut);
    let hotkey_timer = slint::Timer::default();
    if hotkeys.is_some() {
        let a = app.clone();
        hotkey_timer.start(slint::TimerMode::Repeated, Duration::from_millis(40), move || {
            while let Ok(ev) = global_hotkey::GlobalHotKeyEvent::receiver().try_recv() {
                if ev.state == global_hotkey::HotKeyState::Pressed {
                    a.toggle();
                }
            }
        });
    }

    let exit_code = Arc::new(AtomicI32::new(0));
    runtime.spawn(run_engine(app.clone(), smoke_test, exit_code.clone()));
    main_win.show()?;
    app.render(true);
    slint::run_event_loop()?;

    // stop the microphone, then drop all tasks so the engine child is killed with them
    app.shared.lock().unwrap().capture = None;
    runtime.shutdown_timeout(Duration::from_secs(2));
    drop(hotkeys);
    drop(overlay);
    drop(main_win);
    std::process::exit(exit_code.load(Ordering::SeqCst));
}
