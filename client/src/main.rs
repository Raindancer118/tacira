//! Windows and wiring. Everything testable lives in the library; this file connects it to Slint.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::PathBuf;
use std::rc::Rc;
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use chrono::Local;
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use tacira_lib::audio::{self, Meter};
use tacira_lib::controller::{Action, Controller, State, UiEvent};
use tacira_lib::engine::{self, EngineEvent, Outgoing};
use tacira_lib::history::History;
use tacira_lib::inject;
use tacira_lib::ipc::{self, Command};
use tacira_lib::listing;
use tacira_lib::settings::{self, Settings, Target, PILLS, PROFILES, PUNCTUATION, SPEED, SPELLING, THEMES};
use tacira_lib::view::View;
use tacira_lib::workspace::Workspace;
use tokio::sync::mpsc::{unbounded_channel, UnboundedSender};

slint::include_modules!();

const ENGINE_START_TIMEOUT: Duration = Duration::from_secs(240);
const VOCABULARY: &str = "vocabulary.txt";
const REPLACEMENTS: &str = "replacements.txt";
const SNIPPETS: &str = settings::SNIPPETS_FILE;
/// bars of the big wave in the pill; the compact pill and the footer show the newest of them
const BARS: usize = 72;
const COMPACT_BARS: usize = 22;
/// level slices per 100 ms audio chunk: the wave moves in 25 ms steps
const LEVELS_PER_CHUNK: usize = 4;
/// about two lines of the "Mit Text" pill
const PILL_CHARS: usize = 110;

struct Shared {
    engine: Option<UnboundedSender<Outgoing>>,
    audio: Option<UnboundedSender<Vec<i16>>>,
    capture: Option<audio::Capture>,
    controller: Controller,
    view: View,
    workspace: Workspace,
    settings: Settings,
    selected: Option<String>,
    query: String,
    clipboard: Option<arboard::Clipboard>,
    meter: Meter,
    /// "Ausprobieren": the pill runs with the microphone, but nothing is typed or saved
    trial: bool,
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
    rows: Vec<ListRow>,
    has_dictations: bool,
    selected_id: String,
    selected_text: Option<String>,
    selected_heading: String,
    selected_words: String,
    selected_live: bool,
    mode_label: String,
    trial: bool,
    show_overlay: bool,
    text_style: bool,
    pill: (String, String),
}

fn mode_label(s: &Settings) -> String {
    let profile = if s.profile == "allgemein" { "Allgemein" } else { "Medizin" };
    let speed = if s.engine_speed() == "schnell" { "Schnell" } else { "Genau" };
    format!("{profile} · {speed}")
}

fn slint_rows(rows: Vec<listing::ListRow>) -> Vec<ListRow> {
    rows.into_iter()
        .map(|r| ListRow {
            id: r.id.into(),
            time: r.time.into(),
            text: r.text.into(),
            tag: r.tag.into(),
            live: r.live,
            header: r.header.into(),
            note: r.header_note.into(),
        })
        .collect()
}

fn keys(list: &[&str]) -> ModelRc<SharedString> {
    ModelRc::new(VecModel::from(list.iter().map(|k| SharedString::from(*k)).collect::<Vec<_>>()))
}

fn floats(v: Vec<f32>) -> ModelRc<f32> {
    ModelRc::new(VecModel::from(v))
}

impl App {
    fn snapshot(&self, refresh_text: bool) -> Snapshot {
        let s = self.shared.lock().unwrap();
        let live = s.workspace.live_id().map(str::to_string);
        let rows = listing::rows(&s.workspace.items, live.as_deref(), &s.query, now());
        let sel = s.selected.as_deref().and_then(|id| s.workspace.index_of(id));
        let selected_live = sel.is_some() && live.is_some() && s.selected == live;
        let dictation = sel.map(|i| &s.workspace.items[i]);
        Snapshot {
            view: s.view.clone(),
            has_dictations: !s.workspace.items.is_empty(),
            selected_id: dictation.map(|d| d.id.clone()).unwrap_or_default(),
            selected_text: dictation.filter(|_| refresh_text || selected_live).map(|d| d.text.clone()),
            selected_heading: dictation.map(|d| listing::heading(d, now())).unwrap_or_default(),
            selected_words: dictation.map(|d| listing::words_label(d.words())).unwrap_or_default(),
            selected_live,
            rows: slint_rows(rows),
            mode_label: mode_label(&s.settings),
            trial: s.trial,
            show_overlay: s.view.listening && (s.trial || (s.settings.target == Target::Extern && s.settings.overlay)),
            text_style: s.settings.pill == "text",
            pill: s.view.pill_text(PILL_CHARS),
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
                m.set_problem(matches!(v.state, State::Error | State::Offline));
                m.set_mode_label(snap.mode_label.as_str().into());
                m.set_can_toggle(v.can_toggle);
                m.set_listening(v.listening);
                m.set_trial(snap.trial);
                m.set_rows(ModelRc::new(Rc::new(VecModel::from(snap.rows))));
                m.set_has_dictations(snap.has_dictations);
                m.set_selected_id(snap.selected_id.into());
                m.set_selected_heading(snap.selected_heading.into());
                m.set_selected_words(snap.selected_words.into());
                m.set_selected_live(snap.selected_live);
                if let Some(t) = snap.selected_text {
                    m.set_selected_text(t.into());
                }
            }
            if let Some(o) = overlay.upgrade() {
                o.set_mode(mode(v.state));
                o.set_text_style(snap.text_style);
                o.set_label(snap.mode_label.into());
                o.set_fin(snap.pill.0.into());
                o.set_all(snap.pill.1.into());
                let visible = o.window().is_visible();
                if snap.show_overlay && !visible {
                    let _ = o.show();
                    place_overlay(o.window());
                } else if !snap.show_overlay && visible {
                    let _ = o.hide();
                }
            }
        });
    }

    /// New microphone levels for the pill's wave.
    fn levels(&self, chunk: &[i16]) {
        let bars = {
            let mut s = self.shared.lock().unwrap();
            s.meter.push(&audio::levels(chunk, LEVELS_PER_CHUNK));
            s.meter.bars()
        };
        let overlay = self.overlay.clone();
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(o) = overlay.upgrade() {
                let compact = bars[bars.len() - COMPACT_BARS..].to_vec();
                let tail = bars[bars.len() - 6..].to_vec();
                o.set_levels(floats(if o.get_text_style() { bars } else { compact }));
                o.set_tail(floats(tail));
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
        self.listen(on, false)
    }

    fn listen(&self, on: bool, trial: bool) -> Result<(), String> {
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
                s.meter.clear();
                s.trial = trial;
                if trial {
                    s.controller.set_typing(false);
                } else {
                    let id = s.workspace.start(now(), &s.settings.profile, continue_id.as_deref());
                    s.selected = Some(id);
                    s.controller.set_typing(!into_tacira);
                }
            } else {
                s.capture = None;
                s.trial = false;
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

    /// Stops and takes back everything this dictation wrote.
    fn cancel(&self) {
        let actions = {
            let mut s = self.shared.lock().unwrap();
            if s.capture.is_none() {
                return;
            }
            s.capture = None;
            s.trial = false;
            if let Some(engine) = s.engine.clone() {
                let _ = engine.send(Outgoing::Stop);
            }
            s.controller.cancel()
        };
        self.apply(actions);
        self.render(true);
    }

    fn try_pill(&self) {
        let (running, trial) = {
            let s = self.shared.lock().unwrap();
            (s.capture.is_some(), s.trial)
        };
        let result = if running && trial { self.listen(false, false) } else if running { Ok(()) } else { self.listen(true, true) };
        if let Err(e) = result {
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
        s.settings.pill = pick(&PILLS, m.get_pill_index());
        s.settings.theme = pick(&THEMES, m.get_theme_index());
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
    let forward = app.clone();
    tokio::spawn(async move {
        while let Some(chunk) = audio_rx.recv().await {
            forward.levels(&chunk);
            let engine = forward.shared.lock().unwrap().engine.clone();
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

/// Bottom centre of the screen, where the eye goes anyway. Wayland compositors place windows themselves.
fn place_overlay(window: &slint::Window) {
    use slint::winit_030::WinitWindowAccessor;
    window.with_winit_window(|w| {
        let Some(monitor) = w.current_monitor().or_else(|| w.primary_monitor()) else { return };
        let (m, size, pos) = (monitor.size(), w.outer_size(), monitor.position());
        let margin = (64.0 * monitor.scale_factor()) as i32;
        let x = pos.x + (m.width as i32 - size.width as i32) / 2;
        let y = pos.y + m.height as i32 - size.height as i32 - margin;
        w.set_outer_position(slint::winit_030::winit::dpi::PhysicalPosition::new(x, y));
    });
}

fn save_png(window: &slint::Window, path: &std::path::Path) -> anyhow::Result<()> {
    let shot = window.take_snapshot()?;
    let file = std::io::BufWriter::new(std::fs::File::create(path)?);
    let mut enc = png::Encoder::new(file, shot.width(), shot.height());
    enc.set_color(png::ColorType::Rgba);
    enc.set_depth(png::BitDepth::Eight);
    enc.write_header()?.write_image_data(shot.as_bytes())?;
    Ok(())
}

/// `--screenshots <dir>`: walks every page in both themes and both pills with demo state, saves PNGs, quits.
/// Runs without the engine, so it works anywhere a window can open.
fn screenshots(app: &App, main: &MainWindow, overlay: &OverlayWindow, dir: PathBuf) -> slint::Timer {
    std::fs::create_dir_all(&dir).ok();
    app.apply(vec![Action::Ui(UiEvent::Status { state: State::Idle, message: "Bereit".into() })]);
    {
        let mut s = app.shared.lock().unwrap();
        s.selected = s.workspace.items.first().map(|d| d.id.clone());
    }
    app.render(true);
    let levels: Vec<f32> = (0..BARS)
        .map(|i| {
            let x = i as f32 / (BARS - 1) as f32;
            (std::f32::consts::PI * x).sin().powf(1.5) * (0.35 + 0.65 * (x * 9.5).sin().abs()) * (0.6 + 0.4 * ((i * 7 % 5) as f32 / 4.0))
        })
        .collect();
    type Step = Box<dyn Fn(&MainWindow, &OverlayWindow, &std::path::Path)>;
    let page = |p: i32, h: f32| -> Step {
        Box::new(move |m: &MainWindow, _: &OverlayWindow, _: &std::path::Path| {
            m.set_page(p);
            m.window().set_size(slint::LogicalSize::new(1000.0, h));
        })
    };
    let shot_main = |name: &'static str| -> Step {
        Box::new(move |m: &MainWindow, _: &OverlayWindow, d: &std::path::Path| {
            if let Err(e) = save_png(m.window(), &d.join(name)) {
                eprintln!("{name}: {e}");
            }
        })
    };
    let pill = move |text: bool, fin: &'static str, all: &'static str, lv: Vec<f32>| -> Step {
        Box::new(move |_: &MainWindow, o: &OverlayWindow, _: &std::path::Path| {
            o.set_text_style(text);
            o.set_mode(Mode::Speaking);
            o.set_label("Medizin · Genau".into());
            o.set_fin(fin.into());
            o.set_all(all.into());
            let bars = if text { lv.clone() } else { lv[lv.len() - COMPACT_BARS..].to_vec() };
            o.set_levels(floats(bars));
            o.set_tail(floats(lv[lv.len() - 6..].to_vec()));
            let _ = o.show();
        })
    };
    let shot_overlay = |name: &'static str| -> Step {
        Box::new(move |_: &MainWindow, o: &OverlayWindow, d: &std::path::Path| {
            if let Err(e) = save_png(o.window(), &d.join(name)) {
                eprintln!("{name}: {e}");
            }
            let _ = o.hide();
        })
    };
    let mut steps: Vec<Step> = Vec::new();
    for (theme, suffix) in [(2, "dunkel"), (1, "hell")] {
        let t: Step = Box::new(move |m: &MainWindow, _: &OverlayWindow, _: &std::path::Path| m.set_theme_index(theme));
        steps.push(t);
        let names: [(i32, f32, &'static str); 5] = if suffix == "dunkel" {
            [(0, 680.0, "1-diktate-dunkel.png"), (3, 1240.0, "2-einstellungen-dunkel.png"), (1, 680.0, "3-wortschatz-dunkel.png"), (2, 680.0, "4-bausteine-dunkel.png"), (4, 680.0, "5-ueber-dunkel.png")]
        } else {
            [(0, 680.0, "1-diktate-hell.png"), (3, 1240.0, "2-einstellungen-hell.png"), (1, 680.0, "3-wortschatz-hell.png"), (2, 680.0, "4-bausteine-hell.png"), (4, 680.0, "5-ueber-hell.png")]
        };
        for (p, h, name) in names {
            steps.push(page(p, h));
            steps.push(shot_main(name));
        }
        steps.push(pill(false, "", "", levels.clone()));
        steps.push(shot_overlay(if suffix == "dunkel" { "6-pille-kompakt-dunkel.png" } else { "6-pille-kompakt-hell.png" }));
        steps.push(pill(true, "", "", levels.clone()));
        steps.push(shot_overlay(if suffix == "dunkel" { "7-pille-zuhoeren-dunkel.png" } else { "7-pille-zuhoeren-hell.png" }));
        steps.push(pill(true, "Befund: Im EKG Sinusrhythmus, keine ST-Hebungen.", "Befund: Im EKG Sinusrhythmus, keine ST-Hebungen. Troponin negativ, Kontrolle", levels.clone()));
        steps.push(shot_overlay(if suffix == "dunkel" { "8-pille-text-dunkel.png" } else { "8-pille-text-hell.png" }));
    }
    let (main, overlay) = (main.as_weak(), overlay.as_weak());
    let i = std::cell::Cell::new(0);
    let timer = slint::Timer::default();
    timer.start(slint::TimerMode::Repeated, Duration::from_millis(350), move || {
        let (Some(m), Some(o)) = (main.upgrade(), overlay.upgrade()) else { return };
        match steps.get(i.get()) {
            Some(step) => step(&m, &o, &dir),
            None => {
                println!("screenshots in {}", dir.display());
                let _ = slint::quit_event_loop();
            }
        }
        i.set(i.get() + 1);
    });
    timer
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
    let shots_dir = args.iter().position(|a| a == "--screenshots").and_then(|i| args.get(i + 1)).map(PathBuf::from);
    let wants_toggle = args.iter().any(|a| a == "--toggle");

    if !smoke_test && shots_dir.is_none() {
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
    main_win.set_pill_index(index_of(&PILLS, &settings.pill));
    main_win.set_theme_index(index_of(&THEMES, &settings.theme));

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
            query: String::new(),
            meter: Meter::new(BARS),
            trial: false,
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
    main_win.on_select(move |id| {
        a.shared.lock().unwrap().selected = Some(id.to_string());
        a.render(true);
    });
    let a = app.clone();
    main_win.on_search(move |q| {
        a.shared.lock().unwrap().query = q.to_string();
        a.render(false);
    });
    let a = app.clone();
    main_win.on_try_pill(move || a.try_pill());
    let overlay_weak = overlay.as_weak();
    main_win.on_dark_changed(move |dark| {
        if let Some(o) = overlay_weak.upgrade() {
            o.global::<Theme>().set_dark(dark);
        }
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
    main_win.on_import_dragon(move || {
        let Some(m) = a.main.upgrade() else { return };
        let Some(path) = rfd::FileDialog::new()
            .set_title("Dragon-Wortliste übernehmen")
            .add_filter("Dragon-Wortliste", &["txt"])
            .pick_file()
        else {
            return;
        };
        let status = match std::fs::read(&path) {
            Ok(bytes) => {
                let list = tacira_lib::dragon::parse(&tacira_lib::dragon::decode(&bytes));
                let (vocab, repl, added) =
                    tacira_lib::dragon::merge(&m.get_vocabulary(), &m.get_replacements(), &list);
                log::info!("dragon import: {} entries, {added} new", list.words.len());
                m.set_vocabulary(vocab.into());
                m.set_replacements(repl.into());
                if added == 0 { "Nichts Neues in der Liste" } else { "Nicht gespeichert" }
            }
            Err(e) => {
                log::error!("dragon import {}: {e}", path.display());
                "Datei nicht lesbar"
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
    overlay.on_stop(move || {
        if let Err(e) = a.listen(false, false) {
            log::warn!("{e}");
        }
    });
    let a = app.clone();
    overlay.on_cancel(move || a.cancel());
    let weak = overlay.as_weak();
    overlay.on_drag(move || {
        if let Some(o) = weak.upgrade() {
            drag(o.window());
        }
    });

    if !smoke_test && shots_dir.is_none() {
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

    let hotkeys = register_hotkey().map(Rc::new);
    let stop_keys: &[&str] = if hotkeys.is_some() { &["Strg", "Alt", "D"] } else { &[] };
    main_win.set_shortcut_keys(keys(stop_keys));
    overlay.set_stop_keys(keys(stop_keys));
    overlay.set_esc_keys(hotkeys.is_some());
    let hotkey_timer = slint::Timer::default();
    if let Some(manager) = hotkeys.as_ref() {
        let a = app.clone();
        let manager = manager.clone();
        let esc = global_hotkey::hotkey::HotKey::new(None, global_hotkey::hotkey::Code::Escape);
        let mut esc_on = false;
        hotkey_timer.start(slint::TimerMode::Repeated, Duration::from_millis(40), move || {
            // Esc belongs to the other programs except while a dictation runs
            let listening = a.shared.lock().unwrap().capture.is_some();
            if listening != esc_on {
                let r = if listening { manager.register(esc) } else { manager.unregister(esc) };
                match r {
                    Ok(()) => esc_on = listening,
                    Err(e) => log::warn!("Esc: {e}"),
                }
            }
            while let Ok(ev) = global_hotkey::GlobalHotKeyEvent::receiver().try_recv() {
                if ev.state != global_hotkey::HotKeyState::Pressed {
                    continue;
                }
                if ev.id == esc.id() { a.cancel() } else { a.toggle() }
            }
        });
    }

    let exit_code = Arc::new(AtomicI32::new(0));
    let _shots = match shots_dir {
        Some(dir) => {
            main_win.show()?;
            Some(screenshots(&app, &main_win, &overlay, dir))
        }
        None => {
            runtime.spawn(run_engine(app.clone(), smoke_test, exit_code.clone()));
            main_win.show()?;
            None
        }
    };
    app.render(true);
    slint::run_event_loop()?;

    // stop the microphone, then drop all tasks so the engine child is killed with them
    app.shared.lock().unwrap().capture = None;
    runtime.shutdown_timeout(Duration::from_secs(2));
    drop(hotkeys);
    drop(overlay);
    drop(main_win);
    let code = exit_code.load(Ordering::SeqCst);
    // exit() runs the GL driver's atexit teardown while Slint's Wayland clipboard thread still reads
    // the display: SIGSEGV in wl_display_read_events in about every second run. Everything of ours is
    // already shut down, so leave without the atexit handlers.
    #[cfg(unix)]
    {
        use std::io::Write;
        let _ = std::io::stdout().flush();
        unsafe { libc::_exit(code) }
    }
    #[cfg(not(unix))]
    std::process::exit(code);
}
